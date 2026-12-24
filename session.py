"""Supervise a private DuckDB process from the background executor, never from Qt."""
import multiprocessing as mp
import os
from pathlib import Path
import tempfile
import threading

from engine import Dataset


def serve(pipe, sources, name, storage):
    ds = None
    try:
        cancel = threading.Event()
        if len(sources) >= 4 and sources[0].url:
            first = Dataset(sources[:1], name, cancel, storage)
            try:
                head = first.page(preview=True)
                initial = first.fs.transferred
                pipe.send(("preview", head))
            finally:
                first.close()
        else:
            initial = 0

        def progress(index, total, bytes_read):
            pipe.send(("progress", (index, total, bytes_read + initial)))

        ds = Dataset(sources, name, cancel, storage, progress)

        def transferred():
            return initial + (ds.fs.transferred if ds.fs else 0)

        pipe.send(("ready", (ds.schema, ds.count, transferred())))
        while True:
            op, args, kwargs = pipe.recv()
            if op == "close":
                break
            try:
                if op == "page":
                    result = ds.page(*args, **kwargs, preview=True)
                elif op == "export":
                    result = ds.export(*args)
                else:
                    raise ValueError("Invalid request")
                pipe.send(("result", (result, transferred())))
            except Exception as exc:
                pipe.send(("error", str(exc)[:1600]))
    except (BrokenPipeError, EOFError):
        pass
    except Exception as exc:
        pipe.send(("error", str(exc)[:1600]))
    finally:
        if ds:
            ds.close()
        pipe.close()


class Session:
    def __init__(self, sources, name, cancel, repo=None):
        self.sources, self.name, self.cancel = sources, name, cancel
        self.repo = repo
        self.remote = bool(sources and sources[0].url)
        self.process = None
        self.progress = self.preview = None
        self.transferred = 0

    def _receive(self):
        while True:
            if self.cancel.is_set():
                self.close(force=True)
                raise InterruptedError()
            try:
                if not self.pipe.poll(.05):
                    if not self.process.is_alive():
                        raise EOFError()
                    continue
                tag, payload = self.pipe.recv()
            except (OSError, EOFError) as exc:
                self.close(force=True)
                raise RuntimeError("The data worker stopped. Try fewer files or columns. "
                                   "The last preview is still available.") from exc
            if tag == "error":
                raise RuntimeError(payload)
            if tag == "preview":
                self.preview = payload
            elif tag == "progress":
                self.progress = payload
            else:
                return payload

    def _start(self):
        if self.cancel.is_set():
            raise InterruptedError()
        ctx = mp.get_context("spawn")
        self.storage = tempfile.TemporaryDirectory(prefix="parquetexplorer-", ignore_cleanup_errors=True)
        self.pipe, child = ctx.Pipe()
        self.process = ctx.Process(target=serve, daemon=True,
                                   args=(child, self.sources, self.name, self.storage.name))
        try:
            self.process.start()
            child.close()
            self.schema, self.count, self.transferred = self._receive()
        except BaseException:
            child.close()
            self.close(force=True)
            raise

    def _call(self, op, *args, **kwargs):
        if self.process is not None and not self.process.is_alive():
            # Do not write to a dead pipe. Keep the current preview on screen.
            self.close(force=True)
            raise RuntimeError("The data worker stopped. Retry to reopen the selection.")
        if not self.process:
            self._start()
        try:
            self.pipe.send((op, args, kwargs))
        except (OSError, EOFError) as exc:
            self.close(force=True)
            raise RuntimeError("Worker unavailable. Please retry.") from exc
        result, self.transferred = self._receive()
        return result

    def page(self, *args, **kwargs):
        return self._call("page", *args, **kwargs)

    def export(self, page, destination, kind):
        target = Path(destination).resolve()
        if any(not f.url and Path(f.path).resolve()==target for f in self.sources):
            raise ValueError("Choose a destination different from the source file.")
        # Parent owns the staging directory even when a cancelled worker is terminated.
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".pe-") as directory:
            path = Path(directory) / ("result." + kind)
            self._call("export", page, path, kind)
            if self.cancel.is_set():
                raise InterruptedError()
            os.replace(path, target)
        return str(target)

    def close(self, force=False):
        proc, self.process = self.process, None
        if proc is None:
            return
        try:
            if proc.pid is not None:
                if not force and proc.is_alive():
                    try:
                        self.pipe.send(("close", (), {}))
                    except OSError:
                        pass
                    proc.join(.5)
                if proc.is_alive():
                    proc.terminate()
                    proc.join(1)
                if proc.is_alive():
                    proc.kill()
                proc.join()
                proc.close()
        finally:
            self.pipe.close()
            self.storage.cleanup()
