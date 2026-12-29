"""Schema drift and schema evolution, end to end, on a zero-copy clone (production is never touched).

A day of reviews arrives with a column nobody has seen: ``helpful_votes``.

1. Drift: the default load refuses the file (COPY would silently drop the column): 0 rows land.
2. Evolution: the same load with --allow-new-columns adds the column with the file's type, records it in
   OPS.SCHEMA_CHANGES and loads the rows; earlier rows read NULL, nothing is rewritten.
3. Isolation: staging selects its columns explicitly, so the new RAW column changes nothing downstream until a model
   chooses to use it (stg_reviews builds, without the column).
4. Breaking changes stop at the contract: on a copy of the project, a published model that changes a column's type,
   or drops a column, fails its build before anything is written, so the Fabric mirror never sees it.

    python -m retail_lakehouse.verify_schema_evolution    # writes docs/results/schema_evolution.json
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLONE = "RETAIL_EVOLVE"
os.environ["RETAIL_SF_DATABASE"] = CLONE  # before load is imported: every statement then targets the clone

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

from retail_lakehouse import load  # noqa: E402
from retail_lakehouse.landing import LANDING_DIR  # noqa: E402
from retail_lakehouse.sf import connect  # noqa: E402

OUT = ROOT / "docs" / "results" / "schema_evolution.json"
DAY = "2024-04-21"  # the day after the replay ends


def make_clone() -> None:
    with connect(role="ACCOUNTADMIN") as conn:
        cur = conn.cursor()
        cur.execute(f"create or replace database {CLONE} clone RETAIL")
        # a database clone does not carry internal stages: the landing stage is created empty in the clone
        cur.execute(f"create stage if not exists {CLONE}.RAW.LANDING file_format = {CLONE}.RAW.PARQUET_FMT")
        cur.execute(f"grant ownership on database {CLONE} to role RETAIL_TRANSFORMER copy current grants")
        cur.execute(
            f"grant ownership on all schemas in database {CLONE} to role RETAIL_TRANSFORMER copy current grants"
        )
        for (schema,) in [(r[1],) for r in cur.execute(f"show schemas in database {CLONE}").fetchall()]:
            if schema == "INFORMATION_SCHEMA":
                continue
            for kind in ("tables", "views", "stages", "file formats"):
                cur.execute(f"grant ownership on all {kind} in schema {CLONE}.{schema} to role RETAIL_TRANSFORMER "
                            "copy current grants")  # fmt: skip


def new_batch(tmp: Path) -> dict:
    """Last replay day's reviews, re-dated, with a new column."""
    src = LANDING_DIR / "batches" / "2024-04-20" / "reviews.parquet"
    table = pq.read_table(src)
    votes = pa.array([(i * 7) % 23 for i in range(table.num_rows)], type=pa.int64())
    out = tmp / "batches" / DAY / "reviews.parquet"
    out.parent.mkdir(parents=True)
    pq.write_table(table.append_column("helpful_votes", votes), out)
    return {"path": f"batches/{DAY}/reviews.parquet", "table": "reviews", "kind": "batch", "batch_date": DAY,
            "rows": table.num_rows}  # fmt: skip


def dbt(*args: str, project: Path | None = None) -> tuple[int, str]:
    cmd = [str(ROOT / "scripts" / "dbt.sh"), *args]
    if project:
        cmd += ["--project-dir", str(project)]
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env=os.environ | {"RETAIL_SF_DATABASE": CLONE})
    return p.returncode, p.stdout + p.stderr


def broken_project(tmp: Path, change: str) -> Path:
    """A copy of the dbt project where fct_reviews changes shape without its contract being updated."""
    proj = tmp / f"dbt_{change}"
    shutil.copytree(ROOT / "dbt", proj, ignore=shutil.ignore_patterns("target", "logs", "dbt_packages"))
    model = proj / "models" / "marts" / "fct_reviews.sql"
    sql = model.read_text()
    if change == "retype":  # review_id becomes a number in the published table
        sql = sql.replace("    i.review_id,", "    try_to_number(i.review_id) as review_id,", 1)
    else:  # a published column disappears
        sql = sql.replace("    i.review_id,", "", 1)
    assert sql != model.read_text(), "the model text changed shape, the test would prove nothing"
    model.write_text(sql)
    return proj


def contract_error(log: str) -> str:
    """The lines of dbt's contract error (column name, type and why), without terminal colors."""
    plain = re.sub(r"\x1b\[[0-9;]*m", "", log)
    lines = plain.splitlines()
    start = next((k for k, line in enumerate(lines) if "enforced contract that failed" in line), None)
    if start is None:
        return ""
    table = [x.strip() for x in lines[start : start + 12] if x.strip().startswith("|") and "---" not in x]
    return " ".join([lines[start].strip(), *table])


def main() -> None:
    result: dict = {"started_at": datetime.now(UTC).isoformat(timespec="seconds"), "clone": CLONE}
    make_clone()
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        entry = new_batch(tmp)
        with connect(role="RETAIL_TRANSFORMER", warehouse="RETAIL_WH", database=CLONE) as conn:
            cur = conn.cursor()
            cur.execute(load.SCHEMA_CHANGES_DDL)
            # 1. drift: refused, nothing lands
            try:
                load.load_files(cur, [entry], landing_dir=tmp)
                result["drift"] = {"refused": False}
            except load.SchemaDriftError as e:
                result["drift"] = {"refused": True, "error": str(e)}
            rows = cur.execute(f"select count(*) from {CLONE}.RAW.REVIEWS where _source_file like %s",
                               (f"%{DAY}%",)).fetchone()[0]  # fmt: skip
            result["drift"]["rows_loaded"] = rows
            # 2. evolution: declared, recorded, loaded
            load.load_files(cur, [entry], landing_dir=tmp, allow_new_columns=True)
            new, old = cur.execute(
                f"select count_if(_source_file like '%{DAY}%' and helpful_votes is not null), "
                f"count_if(_source_file not like '%{DAY}%' and helpful_votes is not null) from {CLONE}.RAW.REVIEWS"
            ).fetchone()
            changes = cur.execute(
                f"select table_name, column_name, data_type, source_file from {CLONE}.OPS.SCHEMA_CHANGES"
            )
            result["evolution"] = {"rows_loaded_with_new_column": new, "older_rows_with_a_value": old,
                                   "schema_changes": [list(r) for r in changes.fetchall()],
                                   "expected_rows": entry["rows"]}  # fmt: skip
        # 3. isolation: staging builds and keeps its own columns
        rc, log = dbt("build", "--select", "stg_reviews")
        with connect(role="RETAIL_TRANSFORMER", warehouse="RETAIL_WH", database=CLONE) as conn:
            cols = [r[0] for r in conn.cursor().execute(
                f"select column_name from {CLONE}.information_schema.columns where table_schema = 'STAGING' "
                "and table_name = 'STG_REVIEWS' order by ordinal_position").fetchall()]  # fmt: skip
        result["isolation"] = {"stg_reviews_build_ok": rc == 0, "stg_reviews_columns": cols,
                               "new_column_reached_staging": "HELPFUL_VOTES" in cols}  # fmt: skip
        # 4. breaking changes stop at the contract
        result["breaking"] = {}
        for change in ("retype", "drop"):
            rc, log = dbt("build", "--select", "fct_reviews", "--exclude", "test_type:unit",
                          project=broken_project(tmp, change))  # fmt: skip
            msg = contract_error(log)
            result["breaking"][change] = {"build_failed": rc != 0, "failed_on_contract": bool(msg), "message": msg}
    with connect(role="ACCOUNTADMIN") as conn:
        conn.cursor().execute(f"drop database if exists {CLONE}")
    result["finished_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
