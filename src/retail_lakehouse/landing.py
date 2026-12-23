"""Split the Contoso V2 files into a seed load and daily replay batches.

The source covers orders from 2015-01-01 to 2024-04-20. Everything up to ``CUTOFF`` becomes the initial (seed)
load; every later day becomes one batch, as if the source system dropped a file per day. Column names are converted
to snake_case once, here, so every downstream layer uses the same names.

Output layout (under ``data/landing``):
    seed/<table>/<table>.parquet
    batches/<yyyy-mm-dd>/<table>.parquet
    manifest.json   one entry per file with its row count, used to reconcile what Snowflake loaded
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import duckdb

SOURCE_DIR = Path("data/raw/contoso")
LANDING_DIR = Path("data/landing")
CUTOFF = date(2023, 12, 31)

# Reference tables are loaded once with the seed. Orders and their rows are split by order date.
REFERENCE_TABLES = ["customer", "product", "store", "currencyexchange", "date"]
TABLE_NAMES = {"currencyexchange": "currency_exchange", "orderrows": "order_rows"}


def snake(name: str) -> str:
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", s)
    return s.lower()


@dataclass(frozen=True)
class ManifestEntry:
    path: str
    table: str
    kind: str  # seed | batch
    batch_date: str | None
    rows: int


def _select_snake(con: duckdb.DuckDBPyConnection, source: Path) -> str:
    cols = [r[0] for r in con.execute(f"describe select * from '{source}'").fetchall()]
    return ", ".join(f'"{c}" as {snake(c)}' for c in cols)


def _write(con: duckdb.DuckDBPyConnection, sql: str, out: Path) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"copy ({sql}) to '{out}' (format parquet, compression zstd)")
    return con.execute(f"select count(*) from '{out}'").fetchone()[0]


def build_landing(
    source_dir: Path = SOURCE_DIR, landing_dir: Path = LANDING_DIR, cutoff: date = CUTOFF
) -> list[ManifestEntry]:
    con = duckdb.connect()
    entries: list[ManifestEntry] = []

    for src in REFERENCE_TABLES:
        table = TABLE_NAMES.get(src, src)
        out = landing_dir / "seed" / table / f"{table}.parquet"
        path = source_dir / f"{src}.parquet"
        rows = _write(con, f"select {_select_snake(con, path)} from '{path}'", out)
        entries.append(ManifestEntry(str(out.relative_to(landing_dir)), table, "seed", None, rows))

    orders = source_dir / "orders.parquet"
    order_rows = source_dir / "orderrows.parquet"
    con.execute(f"create view orders as select {_select_snake(con, orders)} from '{orders}'")
    con.execute(f"create view order_rows as select {_select_snake(con, order_rows)} from '{order_rows}'")
    # order_rows has no date of its own: it takes the date of its order.
    con.execute(
        "create view order_rows_dated as"
        " select r.*, o.dt::date as order_date from order_rows r join orders o using (order_key)"
    )

    seed_filter = f"dt::date <= date '{cutoff}'"
    for table, sql in {
        "orders": f"select * from orders where {seed_filter}",
        "order_rows": f"select * exclude (order_date) from order_rows_dated where order_date <= date '{cutoff}'",
    }.items():
        out = landing_dir / "seed" / table / f"{table}.parquet"
        entries.append(ManifestEntry(str(out.relative_to(landing_dir)), table, "seed", None, _write(con, sql, out)))

    day_sql = f"select distinct dt::date from orders where dt::date > date '{cutoff}' order by 1"
    days = [r[0] for r in con.execute(day_sql).fetchall()]
    for day in days:
        for table, sql in {
            "orders": f"select * from orders where dt::date = date '{day}'",
            "order_rows": f"select * exclude (order_date) from order_rows_dated where order_date = date '{day}'",
        }.items():
            out = landing_dir / "batches" / day.isoformat() / f"{table}.parquet"
            rows = _write(con, sql, out)
            entries.append(ManifestEntry(str(out.relative_to(landing_dir)), table, "batch", day.isoformat(), rows))

    (landing_dir / "manifest.json").write_text(json.dumps([asdict(e) for e in entries], indent=1))
    return entries


if __name__ == "__main__":
    result = build_landing()
    seed = sum(e.rows for e in result if e.kind == "seed" and e.table == "orders")
    batch = sum(e.rows for e in result if e.kind == "batch" and e.table == "orders")
    n_days = len({e.batch_date for e in result if e.kind == "batch"})
    print(f"{len(result)} files; orders seed={seed:,} replay={batch:,} over {n_days} days")
