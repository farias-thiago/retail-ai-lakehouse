"""Prove the pipeline recovers from a crash in the middle of a build, and measure a rebuild on two warehouse sizes.

Everything runs on a zero-copy clone of the database, so production is never touched:

1. ``dbt build --full-refresh --select core`` starts on the clone and is killed with SIGKILL once a few models
   have finished: some CORE tables are rebuilt, others are not, as after a crash or a cancelled deployment.
2. The same command runs again, as an operator would rerun it.
3. CORE in the clone is compared with production: EXCEPT both ways plus row counts (the watermark columns record
   when a row was built and are left out). Any difference means a crash can leave the history wrong.
4. The same full rebuild runs on an X-Small and a Small warehouse: elapsed time and the credits Snowflake bills.

    python -m retail_lakehouse.verify_recovery run      # steps 1-4, writes docs/results/recovery.json
    python -m retail_lakehouse.verify_recovery finish   # hours later: billed credits from ACCOUNT_USAGE, then drops
                                                        # the clone and the bench warehouses
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from retail_lakehouse.sf import connect
from retail_lakehouse.verify_rebuild import TABLES

ROOT = Path(__file__).resolve().parents[2]
CLONE = "RETAIL_RECOVERY"
OUT = ROOT / "docs" / "results" / "recovery.json"
SIZES = {"XSMALL": 1, "SMALL": 2}  # credits per hour (Snowflake standard rates)
KILL_AFTER = 2  # models finished before the SIGKILL


def dbt_on_clone(warehouse: str, kill_after: int | None = None) -> dict:
    """Run the CORE full rebuild against the clone; optionally SIGKILL dbt after `kill_after` finished models."""
    env = os.environ | {"RETAIL_SF_DATABASE": CLONE, "RETAIL_SF_WAREHOUSE": warehouse}
    cmd = [str(ROOT / "scripts" / "dbt.sh"), "build", "--full-refresh", "--select", "core", "--exclude",
           "test_type:unit"]  # fmt: skip
    started, done, killed = time.time(), [], False
    p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         start_new_session=True)  # fmt: skip
    for line in p.stdout:
        if " OK created " in line:
            done.append(line.split(" OK created ")[1].split()[-1] if " OK created " in line else line.strip())
            if kill_after is not None and len(done) >= kill_after:
                os.killpg(p.pid, signal.SIGKILL)  # the whole process group: dbt and its threads die at once
                killed = True
                break
    rc = p.wait()
    return {"warehouse": warehouse, "seconds": round(time.time() - started, 1), "models_finished": len(done),
            "killed": killed, "exit_code": rc}  # fmt: skip


def compare(cur) -> dict:
    """CORE in the clone vs production: rows only on one side, and row counts."""
    out = {}
    for t, watermark in TABLES.items():
        cols = cur.execute(
            "select listagg(column_name, ', ') within group (order by ordinal_position) "
            "from RETAIL.information_schema.columns where table_schema = 'CORE' and table_name = %s "
            "and column_name <> %s",
            (t, watermark.upper()),
        ).fetchone()[0]
        prod, clone = f"RETAIL.CORE.{t}", f"{CLONE}.CORE.{t}"
        only_prod = cur.execute(f"select count(*) from (select {cols} from {prod} except select {cols} from {clone})")
        only_prod = only_prod.fetchone()[0]
        only_clone = cur.execute(f"select count(*) from (select {cols} from {clone} except select {cols} from {prod})")
        only_clone = only_clone.fetchone()[0]
        rows = [cur.execute(f"select count(*) from {x}").fetchone()[0] for x in (prod, clone)]
        out[t] = {"rows_production": rows[0], "rows_clone": rows[1], "only_in_production": only_prod,
                  "only_in_clone": only_clone}  # fmt: skip
    return out


def run() -> None:
    result: dict = {"started_at": datetime.now(UTC).isoformat(timespec="seconds")}
    with connect(role="ACCOUNTADMIN") as conn:
        cur = conn.cursor()
        cur.execute(f"create or replace database {CLONE} clone RETAIL")
        cur.execute(f"grant ownership on database {CLONE} to role RETAIL_TRANSFORMER copy current grants")
        cur.execute(
            f"grant ownership on all schemas in database {CLONE} to role RETAIL_TRANSFORMER copy current grants"
        )
        schemas = [r[1] for r in cur.execute(f"show schemas in database {CLONE}").fetchall()
                   if r[1] != "INFORMATION_SCHEMA"]  # fmt: skip
        for schema in schemas:
            for kind in ("tables", "views"):
                cur.execute(f"grant ownership on all {kind} in schema {CLONE}.{schema} to role RETAIL_TRANSFORMER "
                            "copy current grants")  # fmt: skip
        for size in SIZES:
            cur.execute(f"create or replace warehouse RETAIL_BENCH_{size} warehouse_size = {size} auto_suspend = 60 "
                        "auto_resume = true initially_suspended = true")  # fmt: skip
            cur.execute(f"alter warehouse RETAIL_BENCH_{size} set resource_monitor = RETAIL_MONITOR")
            cur.execute(f"grant usage, operate on warehouse RETAIL_BENCH_{size} to role RETAIL_TRANSFORMER")

    # 1-3: crash, rerun, compare
    result["crash"] = dbt_on_clone("RETAIL_BENCH_XSMALL", kill_after=KILL_AFTER)
    with connect(role="RETAIL_TRANSFORMER", warehouse="RETAIL_WH") as conn:
        result["after_crash"] = compare(conn.cursor())
    result["rerun"] = dbt_on_clone("RETAIL_BENCH_XSMALL")
    with connect(role="RETAIL_TRANSFORMER", warehouse="RETAIL_WH") as conn:
        result["after_rerun"] = compare(conn.cursor())

    # 4: the same full rebuild on a Small warehouse (the rerun above is the X-Small measurement)
    result["small"] = dbt_on_clone("RETAIL_BENCH_SMALL")
    result["bench"] = {
        size: {"seconds": r["seconds"], "credits_estimate": round(SIZES[size] * max(r["seconds"], 60) / 3600, 4)}
        for size, r in (("XSMALL", result["rerun"]), ("SMALL", result["small"]))
    }
    result["finished_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


def finish() -> None:
    """Billed credits per bench warehouse (ACCOUNT_USAGE lags up to 3 hours), then drop the clone and warehouses."""
    result = json.loads(OUT.read_text())
    with connect(role="ACCOUNTADMIN") as conn:
        cur = conn.cursor()
        billed = dict(cur.execute(
            "select warehouse_name, sum(credits_used_compute) from snowflake.account_usage.warehouse_metering_history "
            "where warehouse_name like 'RETAIL_BENCH_%%' and start_time >= dateadd(hour, -1, %s::timestamp_tz) "
            "group by 1", (result["started_at"],)).fetchall())  # fmt: skip
        result["billed_credits"] = {k: float(v) for k, v in billed.items()}
        cur.execute(f"drop database if exists {CLONE}")
        for size in SIZES:
            cur.execute(f"drop warehouse if exists RETAIL_BENCH_{size}")
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["billed_credits"], indent=2))


if __name__ == "__main__":
    import sys

    {"run": run, "finish": finish}[sys.argv[1] if len(sys.argv) > 1 else "run"]()
