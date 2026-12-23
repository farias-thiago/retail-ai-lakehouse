"""Load landing files into RAW and reconcile them against the manifest.

Each RAW table is created from the Parquet schema (INFER_SCHEMA) plus three load columns: the source file, the
row number inside it and the load time. COPY INTO skips files it has already loaded, so running a load twice is a
no-op; the reconciliation then proves that every row of every file in the manifest is in RAW exactly once.

Usage:
    python -m retail_lakehouse.load seed              # reference tables + orders up to the cutoff
    python -m retail_lakehouse.load batch 2024-01-01  # one replay day
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from retail_lakehouse.landing import LANDING_DIR
from retail_lakehouse.sf import connect

STAGE = "RETAIL.RAW.LANDING"
FILE_FORMAT = "RETAIL.RAW.PARQUET_FMT"
LOAD_COLUMNS = "_source_file varchar, _source_row number, _loaded_at timestamp_ltz"

MANIFEST_DDL = """
create table if not exists RETAIL.OPS.LOAD_MANIFEST (
    path varchar primary key, table_name varchar, kind varchar, batch_date date, expected_rows number,
    registered_at timestamp_ltz default current_timestamp()
)"""

RECONCILIATION_VIEW = """
create or replace view RETAIL.OPS.LOAD_RECONCILIATION as
with loaded as (
    {unions}
)
select m.table_name, m.kind, m.batch_date, m.path, m.expected_rows,
       coalesce(l.loaded_rows, 0) as loaded_rows,
       coalesce(l.loaded_rows, 0) - m.expected_rows as difference,
       iff(coalesce(l.loaded_rows, 0) = m.expected_rows, 'OK', 'MISMATCH') as status
from RETAIL.OPS.LOAD_MANIFEST m
left join loaded l on l.table_name = m.table_name and l.source_file = m.path
"""


def manifest(landing_dir: Path = LANDING_DIR) -> list[dict]:
    return json.loads((landing_dir / "manifest.json").read_text())


def _table_exists(cur, table: str) -> bool:
    cur.execute(f"show tables like '{table.upper()}' in schema RETAIL.RAW")
    return bool(cur.fetchall())


def ensure_raw_table(cur, table: str, stage_path: str) -> None:
    if _table_exists(cur, table):
        return
    cur.execute(
        f"""create table RETAIL.RAW.{table} using template (
              select array_agg(object_construct('COLUMN_NAME', upper(column_name), 'TYPE', type,
                                                'NULLABLE', nullable, 'ORDER_ID', order_id))
                     within group (order by order_id)
              from table(infer_schema(location => '@{STAGE}/{stage_path}', file_format => '{FILE_FORMAT}')))"""
    )
    cur.execute(f"alter table RETAIL.RAW.{table} add column {LOAD_COLUMNS}")


def load_files(cur, entries: list[dict], landing_dir: Path = LANDING_DIR) -> list[tuple]:
    results = []
    for e in entries:
        local = (landing_dir / e["path"]).resolve()
        stage_dir = str(Path(e["path"]).parent)
        cur.execute(f"put 'file://{local}' @{STAGE}/{stage_dir} auto_compress=false overwrite=false")
        ensure_raw_table(cur, e["table"], e["path"])
        cur.execute(
            f"""copy into RETAIL.RAW.{e["table"]} from @{STAGE}/{stage_dir}
                file_format = (format_name = '{FILE_FORMAT}')
                match_by_column_name = case_insensitive
                include_metadata = (_source_file = metadata$filename, _source_row = metadata$file_row_number,
                                    _loaded_at = metadata$start_scan_time)
                pattern = '.*{Path(e["path"]).name}'"""
        )
        results.extend(cur.fetchall())
        cur.execute(
            """merge into RETAIL.OPS.LOAD_MANIFEST t
               using (select %s path, %s table_name, %s kind, %s::date batch_date, %s expected_rows) s
               on t.path = s.path
               when not matched then insert (path, table_name, kind, batch_date, expected_rows)
                    values (s.path, s.table_name, s.kind, s.batch_date, s.expected_rows)""",
            (e["path"], e["table"], e["kind"], e["batch_date"], e["rows"]),
        )
    return results


def refresh_reconciliation(cur) -> None:
    cur.execute("select distinct table_name from RETAIL.OPS.LOAD_MANIFEST order by 1")
    tables = [r[0] for r in cur.fetchall()]
    unions = "\n    union all\n    ".join(
        f"select '{t}' as table_name, _source_file as source_file, count(*) as loaded_rows "
        f"from RETAIL.RAW.{t} group by _source_file"
        for t in tables
    )
    cur.execute(RECONCILIATION_VIEW.format(unions=unions))


def main(argv: list[str]) -> None:
    kind = argv[0] if argv else "seed"
    entries = [e for e in manifest() if e["kind"] == kind]
    if kind == "batch":
        entries = [e for e in entries if e["batch_date"] == argv[1]]
    if not entries:
        raise SystemExit(f"nothing to load for {argv}")
    with connect(role="RETAIL_TRANSFORMER", warehouse="RETAIL_WH", database="RETAIL") as conn:
        cur = conn.cursor()
        cur.execute(MANIFEST_DDL)
        load_files(cur, entries)
        refresh_reconciliation(cur)
        cur.execute(
            "select table_name, count(*) files, sum(expected_rows), sum(loaded_rows), "
            "count_if(status <> 'OK') from RETAIL.OPS.LOAD_RECONCILIATION group by 1 order by 1"
        )
        print(f"{'table':<20}{'files':>7}{'expected':>12}{'loaded':>12}{'mismatch':>10}")
        for t, f, exp, got, bad in cur.fetchall():
            print(f"{t:<20}{f:>7}{exp:>12,}{got:>12,}{bad:>10}")


if __name__ == "__main__":
    main(sys.argv[1:])
