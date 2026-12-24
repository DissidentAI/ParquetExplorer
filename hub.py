"""Public Hugging Face dataset discovery and seekable, range-only Parquet reads."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from dataclasses import dataclass
from datetime import datetime, timezone
from io import BufferedIOBase
from threading import RLock
import re
from urllib.parse import quote, unquote, urlsplit

from fsspec import AbstractFileSystem
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

HOST = "https://huggingface.co"


def session():
    client = requests.Session()
    retry = Retry(total=2, backoff_factor=0.4, status_forcelist=(429, 502, 503, 504),
                  respect_retry_after_header=False)
    client.mount("https://", HTTPAdapter(max_retries=retry))
    client.headers.update({"User-Agent": "ParquetExplorer/1.0", "Accept-Encoding": "identity"})
    return client


@dataclass(frozen=True)
class Source:
    path: str
    size: int
    url: str = ""


def list_dataset(value, cancel):
    """Return one immutable snapshot. The user chooses which files to query."""
    value = value.strip().rstrip("/")
    prefix = ""
    ref = "main"
    if value.startswith(("https://", "hf://")):
        parsed = urlsplit(value)
        if parsed.netloc == "huggingface.co" and parsed.path.startswith("/datasets/"):
            parts = parsed.path[len("/datasets/"):].split("/")
            if len(parts) >= 4 and parts[2] in ("tree", "resolve", "blob"):
                ref = quote(unquote(parts[3]), safe="")
                prefix = unquote("/".join(parts[4:]))
            value = "/".join(parts[:2])
        elif parsed.netloc == "datasets" and parsed.scheme == "hf":
            parts = parsed.path.strip("/").split("/")
            value = "/".join(parts[:2])
            prefix = unquote("/".join(parts[2:]))
    if not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)?", value) or ".." in value:
        raise ValueError("Enter a public dataset ID (owner/name) or a Hugging Face dataset URL.")
    with session() as client:
        url = f"{HOST}/api/datasets/{value}/revision/{ref}"
        reply = client.get(url, params={"expand": "sha"}, timeout=(8, 25))
        if reply.status_code in (401, 403, 404):
            raise ValueError("Dataset unavailable. Check the ID, revision and public access.")
        reply.raise_for_status()
        sha = reply.json()["sha"]
        files = []
        url = f"{HOST}/api/datasets/{value}/tree/{sha}?recursive=true"
        while url:
            if cancel.is_set():
                raise InterruptedError()
            page = client.get(url, timeout=(8, 30))
            page.raise_for_status()
            for item in page.json():
                path = item["path"]
                if item["type"] != "file" or not path.lower().endswith((".parquet", ".pq")):
                    continue
                if prefix and path != prefix and not path.startswith(prefix + "/"):
                    continue
                remote = f"{HOST}/datasets/{value}/resolve/{sha}/{quote(path)}"
                files.append(Source(path, item["size"], remote))
            url = page.links.get("next", {}).get("url")
    if not files:
        raise ValueError("No Parquet files found in this dataset or directory.")
    return value, sorted(files, key=lambda source: source.path)


class RangeReader(BufferedIOBase):
    def __init__(self, fs, name):
        self.fs = fs
        self.name = name
        self.size = fs.sources[name].size
        self.position = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        pos = (0, self.position, self.size)[whence] + offset
        if pos < 0:
            raise OSError("Negative seek")
        self.position = pos
        return pos

    def read(self, size=-1):
        end = self.size if size < 0 else min(self.position + size, self.size)
        if end <= self.position:
            return b""
        data = self.fs.fetch(self.name, self.position, end)
        self.position += len(data)
        return data


class HubFiles(AbstractFileSystem):
    """One bounded cache per open selection. Never follow a server into a full-file fallback."""
    protocol = "pehub"
    cachable = False
    budget = 64 * 1024 * 1024

    def __init__(self, sources, cancel, storage=None):
        super().__init__()
        self.sources = {f"{i}.parquet": item for i, item in enumerate(sources)}
        self.client = session()
        self.redirects = {}
        self.cache = OrderedDict()
        self.cached = 0
        self.transferred = 0
        self.lock = RLock()
        self.cancel = cancel
        self.storage = storage
        self.tails = {}

    def prepare(self, progress):
        """Read file trailers concurrently. Keep them on disk across repeated view binds."""
        if not self.storage or len(self.sources) < 4:
            return
        names = iter(self.sources)
        stop = object()
        def batch(client):
            for name in iter(lambda: next(names, stop), stop):
                if self.cancel.is_set():
                    raise InterruptedError()
                item = self.sources[name]
                start = max(0, item.size - 262144)
                data, link = self._range(name, start, item.size, client)
                path = Path(self.storage)/name
                path.write_bytes(data)
                with self.lock:
                    self.tails[name] = (start, path)
                    self.redirects[name] = link
                    self.transferred += len(data)
                    progress(len(self.tails), len(self.sources), self.transferred)

        if len(self.sources) > 2048:
            return  # Keep the optional trailer cache below 512 MiB.
        def prefetch():
            with session() as client:
                batch(client)
        with ThreadPoolExecutor(max_workers=4) as pool:
            tasks = [pool.submit(prefetch) for _ in range(4)]
            for task in as_completed(tasks):
                task.result()

    def info(self, path, **kwargs):
        name = self._strip_protocol(path).lstrip("/")
        if name not in self.sources:
            raise FileNotFoundError(name)
        return {"name": name, "size": self.sources[name].size, "type": "file"}

    def modified(self, path):
        # The filesystem is scoped to an immutable Hub commit.
        return datetime(2000, 1, 1, tzinfo=timezone.utc)

    def _open(self, path, mode="rb", **kwargs):
        if mode != "rb":
            raise ValueError("The Hub source is read-only.")
        return RangeReader(self, self.info(path)["name"])

    def fetch(self, name, start, end):
        with self.lock:
            if self.cancel.is_set():
                raise InterruptedError()
            item = self.sources[name]
            if name in self.tails:
                base, path = self.tails[name]
                if start >= base:
                    with path.open("rb") as f:
                        f.seek(start-base)
                        return f.read(end-start)
            for key in reversed(self.cache):
                file, left, right = key
                if file == name and left <= start and right >= end:
                    self.cache.move_to_end(key)
                    return self.cache[key][start-left:end-left]
            left = start
            right = min(item.size, max(end, left + 262144))
            if right == item.size:
                left = min(left, max(0, right - 262144))
            data, self.redirects[name] = self._range(name, left, right, self.client)
            self.transferred += len(data)
            if len(data) <= self.budget:
                while self.cached + len(data) > self.budget:
                    self.cached -= len(self.cache.popitem(last=False)[1])
                self.cache[name, left, right] = data
                self.cached += len(data)
            return data[start-left:end-left]

    def _range(self, name, left, right, client):
        item = self.sources[name]
        headers = {"Range": f"bytes={left}-{right-1}"}
        url = self.redirects.get(name, item.url)
        for attempt in range(2):
            try:
                with client.get(url, headers=headers, stream=True, timeout=(8, 25)) as r:
                    expected = f"bytes {left}-{right-1}/{item.size}"
                    if r.status_code == 206 and r.headers.get("Content-Range") == expected:
                        data = r.content
                        if len(data) == right-left:
                            return data, r.url
                    reason = f"HTTP {r.status_code}"
            except requests.RequestException:
                reason = "connection error"
            url = item.url
            if self.cancel.is_set():
                raise InterruptedError()
        raise OSError(f"Cannot read {item.path} ({reason}). Please retry.")
