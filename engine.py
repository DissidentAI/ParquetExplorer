"""Data operations. Only the worker thread executes SQL."""
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path
import os
import sqlite3
import tempfile
import shutil

import duckdb

from hub import HubFiles

BASE_SQL = "SELECT * FROM data"
OPS = ("=", "!=", ">", ">=", "<", "<=", "contains", "starts with", "is null", "is not null")


def ident(value):
    return '"' + value.replace('"', '""') + '"'


def literal(value):
    return "'" + value.replace("'", "''") + "'"


def build_sql(columns, filters):
    clauses = []
    for field, op, value in filters:
        name = ident(field)
        if op in ("is null", "is not null"):
            clauses.append(f"{name} {op.upper()}")
        elif op in ("contains", "starts with"):
            func = "contains" if op == "contains" else "starts_with"
            clauses.append(f"{func}(lower(CAST({name} AS VARCHAR)), lower({literal(value)}))")
        elif op in OPS:
            clauses.append(f"{name} {op} {literal(value)}")
        else:
            raise ValueError("Unknown operator")
    select = ", ".join(map(ident, columns)) if columns else "*"
    where = "\nWHERE " + "\n  AND ".join(clauses) if clauses else ""
    return f"SELECT {select} FROM data{where}"


@dataclass
class Page:
    names: list
    types: list
    rows: list
    more: bool
    offset: int
    sql: str
    order: tuple | None
    truncated: bool = False


class Dataset:
    def __init__(self, sources, name, cancel, storage=None, progress=None):
        self.sources = sources
        self.name = name
        self.cancel = cancel
        self.fs = None
        self.storage = storage
        self.progress = progress
        self.db = duckdb.connect(config={"threads": 2, "autoload_known_extensions": False,
                                         "autoinstall_known_extensions": False})
        try:
            # Use a fraction of DuckDB's detected budget, including container limits.
            memory = self.db.execute("SELECT current_setting('memory_limit')").fetchone()[0]
            amount, unit = memory.split()
            detected = float(amount)*{"KiB":.001024, "MiB":1.048576, "GiB":1073.74, "TiB":1099511}.get(unit,1)
            self.db.execute(f"SET memory_limit='{max(64,min(1024,int(detected/4)))}MB'")
            if storage:
                self.db.execute("SET temp_directory="+literal(str(Path(storage)/"spill")))
                disk = min(8192, shutil.disk_usage(storage).free//4000000)
                self.db.execute(f"SET max_temp_directory_size='{disk}MB'")
            self.db.execute("SET parquet_metadata_cache=true")
            self.db.execute("SET enable_progress_bar=false")
            self.db.execute("SET TimeZone='UTC'")
            if sources:
                self._open()
            else:
                self._sample()
            self.schema = [(r[0], r[1]) for r in self.db.execute("DESCRIBE data").fetchall()]
            self.count = self.db.execute("SELECT count(*) FROM data").fetchone()[0]
        except BaseException:
            self.close()
            raise

    def _open(self):
        if self.sources[0].url:
            self.fs = HubFiles(self.sources, self.cancel, self.storage)
            if self.progress:
                self.fs.prepare(self.progress)
            self.db.register_filesystem(self.fs)
            paths = [f"pehub://{name}" for name in self.fs.sources]
        else:
            paths = [item.path for item in self.sources]
        files = ", ".join(map(literal, paths))
        self.db.execute(
            f"CREATE VIEW data AS SELECT * FROM read_parquet([{files}], "
            "union_by_name=true, hive_partitioning=false)"
        )

    def _sample(self):
        # A small deterministic intraday fixture, available offline on first launch.
        self.db.execute("""
            CREATE TABLE data AS
            WITH prices AS (
                SELECT i, ['NVDA','AAPL','MSFT','AMZN','META','TSLA','GOOG','AMD'][i%8+1] AS ticker,
                       [137.40,228.18,432.54,198.42,591.28,287.77,173.21,151.38][i%8+1]::DOUBLE
                           + sin(i/31.0)*1.3 AS base,
                       sin(i*1.7+0.7)*0.43 AS move
                FROM range(12480) t(i)
            )
            SELECT ticker,
                   TIMESTAMP '2026-03-02 14:30:00' + (i//3120)*INTERVAL 1 DAY
                       + ((i//8)%390)*INTERVAL 1 MINUTE AS timestamp,
                   round(base,2)::DECIMAL(10,2) AS open,
                   round(base+greatest(move,0)+0.12,2)::DECIMAL(10,2) AS high,
                   round(base+least(move,0)-0.07,2)::DECIMAL(10,2) AS low,
                   round(base+move,2)::DECIMAL(10,2) AS close,
                   (14518 + (i*31787)%321880)::INTEGER AS volume
            FROM prices ORDER BY i
        """)

    def close(self):
        self.db.close()
        if self.fs:
            self.fs.client.close()
            self.fs.cache.clear()

    def query(self, sql, order=None):
        statements = self.db.extract_statements(sql.strip())
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            raise ValueError("Enter one SELECT query using the table data.")
        inner = sql.strip().removesuffix(";")
        result = f"SELECT * FROM (\n{inner}\n) AS result"
        if order:
            column, descending = order
            result += f" ORDER BY {int(column)+1} {'DESC' if descending else 'ASC'} NULLS LAST"
        return result

    def page(self, sql=BASE_SQL, offset=0, limit=100, order=None, preview=False):
        query = self.query(sql, order)
        if preview:
            # Truncate variable-width values inside DuckDB, before converting to Python.
            rel = self.db.sql(query)
            names, types = rel.columns, list(map(str, rel.types))
            cap = max(64, min(8192, 65536//max(1,len(names))))
            expressions = []
            clipped = set()
            for idx, (name, dtype) in enumerate(zip(names,types)):
                col = ident(name)
                if dtype in ("VARCHAR","BLOB","JSON","BIT","VARINT") or "[" in dtype or dtype.startswith(("STRUCT","MAP","UNION")):
                    col = f"left(CAST({col} AS VARCHAR), {cap+1}) AS {col}"
                    clipped.add(idx)
                expressions.append(col)
            if clipped:
                query = f"SELECT {', '.join(expressions)} FROM ({query}) limited"
        cursor = self.db.execute(f"{query} LIMIT {limit+1} OFFSET {offset}")
        if not preview:
            names = [col[0] for col in cursor.description]
            types = [str(col[1]) for col in cursor.description]
        rows = cursor.fetchall()
        truncated = False
        if preview and clipped:
            for i, record in enumerate(rows):
                cells = list(record)
                for j in clipped:
                    if cells[j] is not None and len(cells[j])>cap:
                        cells[j] = cells[j][:cap]+"…"
                        truncated = True
                rows[i] = tuple(cells)
        return Page(names, types, rows[:limit], len(rows)>limit, offset, sql, order, truncated)

    def export(self, page, destination, kind):
        target = Path(destination).resolve()
        if any(not f.url and Path(f.path).resolve() == target for f in self.sources):
            raise ValueError("Choose a destination different from the source file.")
        query = self.query(page.sql, page.order)
        options = {"csv": "FORMAT CSV, HEADER", "json": "FORMAT JSON, ARRAY true",
                   "parquet": "FORMAT PARQUET, COMPRESSION ZSTD"}
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".pe-") as directory:
            tmp = Path(directory) / ("result." + kind)
            if kind == "sqlite":
                self._sqlite(query, tmp)
            else:
                self.db.execute(f"COPY ({query}) TO {literal(str(tmp))} ({options[kind]})")
            if self.cancel.is_set():
                raise InterruptedError()
            os.replace(tmp, target)
        return str(target)

    def _sqlite(self, query, path):
        cursor = self.db.execute(query)
        columns = ", ".join(ident(col[0]) for col in cursor.description)
        placeholders = ", ".join("?" for _ in cursor.description)
        output = sqlite3.connect(path)
        try:
            output.execute(f"CREATE TABLE data ({columns})")
            while rows := cursor.fetchmany(4096):
                if self.cancel.is_set():
                    raise InterruptedError()
                output.executemany(f"INSERT INTO data VALUES ({placeholders})",
                                   (tuple(sqlite_value(v) for v in row) for row in rows))
            output.commit()
        finally:
            output.close()


def sqlite_value(value):
    if isinstance(value, int) and not -(2**63) <= value < 2**63:
        return str(value)
    if value is None or isinstance(value, (str, bytes, int, float)):
        return value
    if isinstance(value, (date, time)):
        return value.isoformat()
    return str(value)
