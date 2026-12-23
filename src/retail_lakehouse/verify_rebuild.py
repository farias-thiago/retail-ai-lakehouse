"""Prove that the incremental build equals a rebuild from scratch.

1. Zero-copy clone the incremental CORE tables into OPS (no storage cost, instant).
2. Rebuild CORE with ``dbt build --full-refresh``.
3. Compare both ways with EXCEPT; every difference is a bug in the incremental logic.

    python -m retail_lakehouse.verify_rebuild
"""

from __future__ import annotations

from retail_lakehouse.replay import dbt
from retail_lakehouse.sf import connect

TABLES = {
    "DIM_CUSTOMER": "_source_loaded_at",
    "DIM_PRODUCT": "_source_loaded_at",
    "DIM_STORE": "_source_loaded_at",
    "FACT_SALES": "_resolved_through",
}


def main() -> None:
    with connect(role="RETAIL_TRANSFORMER", warehouse="RETAIL_WH", database="RETAIL") as conn:
        cur = conn.cursor()
        for t in TABLES:
            # dbt built these as transient before transient: false was set; a transient table only clones to transient.
            cur.execute(f"create or replace transient table OPS.{t}_INCREMENTAL clone CORE.{t}")
    dbt("build", "--full-refresh", "--select", "core", "--exclude", "test_type:unit")
    with connect(role="RETAIL_TRANSFORMER", warehouse="RETAIL_WH", database="RETAIL") as conn:
        cur = conn.cursor()
        for t, watermark in TABLES.items():
            # The watermark columns record when a row was built, so they legitimately differ; everything else must not.
            cols = cur.execute(
                "select listagg(column_name, ', ') within group (order by ordinal_position) "
                "from information_schema.columns where table_schema = 'CORE' and table_name = %s "
                "and column_name <> %s",
                (t, watermark.upper()),
            ).fetchone()[0]
            only_inc = cur.execute(
                f"select count(*) from (select {cols} from OPS.{t}_INCREMENTAL except select {cols} from CORE.{t})"
            ).fetchone()[0]
            only_full = cur.execute(
                f"select count(*) from (select {cols} from CORE.{t} except select {cols} from OPS.{t}_INCREMENTAL)"
            ).fetchone()[0]
            # EXCEPT is a set operation and hides duplicates, so the row counts are compared too.
            rows = cur.execute(f"select count(*) from CORE.{t}").fetchone()[0]
            rows_inc = cur.execute(f"select count(*) from OPS.{t}_INCREMENTAL").fetchone()[0]
            print(
                f"{t:<14} rows rebuild {rows:>10,} incremental {rows_inc:>10,}  "
                f"only in incremental {only_inc:>4}  only in rebuild {only_full:>4}"
            )


if __name__ == "__main__":
    main()
