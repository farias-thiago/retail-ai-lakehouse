"""Prove that entity resolution decides the same in a daily incremental run as in one big run.

1. Zero-copy clone the current candidates, resolution and dim_customer as the reference.
2. Forget the sign-ups of the last load (2024-04-15..20 arrived as one batch; the cut-off must be a load boundary,
   because the candidate step resumes from the newest load it has seen), as if the
   pipeline had stopped the day before.
3. Run the normal incremental build. The judge answers come from the cache, so no LLM call is made (checked).
4. Compare with the reference both ways (columns that record build time are left out).

    python -m retail_lakehouse.verify_er_incremental [--from 2024-04-15]
"""

from __future__ import annotations

import argparse

from retail_lakehouse.replay import dbt
from retail_lakehouse.sf import connect

TABLES = {
    "AI.AI_ER_CANDIDATES": [],
    "AI.AI_SIGNUP_RESOLUTION": ["RESOLVED_AT"],
    "CORE.DIM_CUSTOMER": ["_SOURCE_LOADED_AT"],
}


def _ref(table: str) -> str:
    return "OPS." + table.split(".")[1] + "_REFERENCE"


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--from", dest="cut", default="2024-04-15")
    cut = p.parse_args(argv).cut
    with connect(role="RETAIL_TRANSFORMER", warehouse="RETAIL_WH", database="RETAIL") as conn:
        cur = conn.cursor()
        for t in TABLES:
            cur.execute(f"create or replace table {_ref(t)} clone {t}")
        calls_before = cur.execute("select count(*) from AI.AI_ER_JUDGEMENTS").fetchone()[0]
        forgotten = cur.execute(
            "select count(*) from AI.AI_SIGNUP_RESOLUTION where signup_ts >= %s", (cut,)
        ).fetchone()[0]
        cur.execute("delete from AI.AI_ER_CANDIDATES where signup_ts >= %s", (cut,))
        cur.execute("delete from AI.AI_SIGNUP_RESOLUTION where signup_ts >= %s", (cut,))
    print(f"forgot {forgotten} sign-ups from {cut}; running the incremental build")
    dbt("build", "--select", "ai_er_candidates+", "--exclude", "test_type:unit")
    with connect(role="RETAIL_TRANSFORMER", warehouse="RETAIL_WH", database="RETAIL") as conn:
        cur = conn.cursor()
        calls_after = cur.execute("select count(*) from AI.AI_ER_JUDGEMENTS").fetchone()[0]
        print(f"new LLM calls during the incremental run: {calls_after - calls_before}")
        for t, skip in TABLES.items():
            schema, name = t.split(".")
            cols = cur.execute(
                "select listagg(column_name, ', ') within group (order by ordinal_position) "
                "from information_schema.columns where table_schema = %s and table_name = %s "
                "and column_name not in (select value from table(flatten(parse_json(%s))))",
                (schema, name, str(skip).replace("'", '"')),
            ).fetchone()[0]
            only_inc = cur.execute(f"select count(*) from (select {cols} from {t} except select {cols} from {_ref(t)})")
            only_inc = only_inc.fetchone()[0]
            only_ref = cur.execute(f"select count(*) from (select {cols} from {_ref(t)} except select {cols} from {t})")
            only_ref = only_ref.fetchone()[0]
            rows = cur.execute(f"select count(*) from {t}").fetchone()[0]
            rows_ref = cur.execute(f"select count(*) from {_ref(t)}").fetchone()[0]
            print(
                f"{t:<24} rows incremental {rows:>9,} one run {rows_ref:>9,}  "
                f"only in incremental {only_inc:>3}  only in one run {only_ref:>3}"
            )
            cur.execute(f"drop table {_ref(t)}")


if __name__ == "__main__":
    main()
