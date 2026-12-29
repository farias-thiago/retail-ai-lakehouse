"""Collect the numbers behind the report's Pipeline health page, from Snowflake itself.

- loads: the load reconciliation (expected rows from the manifest vs rows in RAW), per daily batch
- credits: what Snowflake billed per day and service (METERING_DAILY_HISTORY), split into warehouse compute,
  cloud services and AI functions
- mirror: the cloud services spent by the Fabric mirroring user on days with no warehouse running
- ai: AI credits per function and model (OPS.AI_CREDITS_DAILY)
- dbt: queries tagged retail_lakehouse_dbt per day and warehouse, with failures

The crash-recovery, right-sizing and schema-evolution results come from docs/results (written by verify_recovery
and verify_schema_evolution) and are read by the report builder directly.

    python -m retail_lakehouse.pipeline_health     # writes docs/results/pipeline_health.json
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from retail_lakehouse.sf import connect

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "results" / "pipeline_health.json"
MIRROR_USER = "FABRIC_MIRROR_SVC"
DBT_TAG = "retail_lakehouse_dbt"


def plain(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


def rows(cur, sql: str, params: tuple = ()) -> list[dict]:
    cur.execute(sql, params)
    names = [d[0].lower() for d in cur.description]
    return [{k: plain(v) for k, v in zip(names, r, strict=True)} for r in cur.fetchall()]


def credits_by_service(metering: list[dict]) -> list[dict]:
    """One row per day: warehouse compute, cloud services as billed (after the daily 10% adjustment) and AI."""
    days: dict[str, dict] = {}
    for r in metering:
        d = days.setdefault(r["day"], {"day": r["day"], "compute": 0.0, "cloud_services": 0.0, "ai": 0.0})
        if r["service"] == "AI_FUNCTIONS":
            d["ai"] += r["billed"]
        else:
            d["compute"] += r["compute"]
            d["cloud_services"] += r["cloud"] + r["adjustment"]
    return [{k: round(v, 4) if isinstance(v, float) else v for k, v in d.items()} for _, d in sorted(days.items())]


def collect() -> dict:
    with connect(role="ACCOUNTADMIN") as conn:
        cur = conn.cursor()
        loads = rows(cur, """
            select coalesce(batch_date::string, 'seed') as batch, count(*) as files, sum(expected_rows) as expected,
                   sum(loaded_rows) as loaded, sum(abs(difference)) as differences,
                   count_if(status <> 'OK') as not_ok
            from RETAIL.OPS.LOAD_RECONCILIATION group by 1 order by 1""")  # fmt: skip
        metering = rows(cur, """
            select usage_date::string as day, service_type as service, credits_used_compute as compute,
                   credits_used_cloud_services as cloud, credits_adjustment_cloud_services as adjustment,
                   credits_billed as billed
            from snowflake.account_usage.metering_daily_history where credits_billed > 0 order by 1, 2""")  # fmt: skip
        mirror = rows(cur, """
            select to_date(start_time)::string as day, count(*) as queries,
                   sum(credits_used_cloud_services) as cloud_services
            from snowflake.account_usage.query_history where user_name = %s group by 1 order by 1""",
                      (MIRROR_USER,))  # fmt: skip
        ai = rows(cur, """
            select function_name as function, coalesce(model_name, '') as model, sum(tokens) as tokens,
                   sum(credits) as credits
            from RETAIL.OPS.AI_CREDITS_DAILY group by 1, 2 having sum(credits) > 0.0005 order by 4 desc""")  # fmt: skip
        dbt = rows(cur, """
            select to_date(start_time)::string as day, warehouse_name as warehouse, count(*) as queries,
                   count_if(execution_status <> 'SUCCESS') as failed, sum(total_elapsed_time) / 1000 as seconds
            from snowflake.account_usage.query_history where query_tag = %s group by 1, 2 order by 1, 2""",
                   (DBT_TAG,))  # fmt: skip
    credits = credits_by_service(metering)
    idle = [c for c in credits if c["compute"] == 0 and c["ai"] == 0 and c["cloud_services"] > 0.01]
    mirror_by_day = {m["day"]: m for m in mirror}
    return {
        "collected_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "loads": loads,
        "credits": credits,
        "idle_days": [
            c
            | {
                "mirror_queries": mirror_by_day.get(c["day"], {}).get("queries", 0),
                "mirror_cloud_services": round(mirror_by_day.get(c["day"], {}).get("cloud_services", 0), 4),
            }
            for c in idle
        ],  # fmt: skip
        "ai": ai,
        "dbt": dbt,
    }


def main() -> None:
    result = collect()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    files = sum(r["files"] for r in result["loads"])
    diffs = sum(r["differences"] for r in result["loads"])
    print(f"wrote {OUT}: {files} files, {diffs} row differences, {len(result['idle_days'])} idle days")


if __name__ == "__main__":
    main()
