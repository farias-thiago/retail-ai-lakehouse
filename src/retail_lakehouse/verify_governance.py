"""Prove the governance rules by querying as each role.

    1. Classification: the PII tags on CORE.DIM_CUSTOMER are exactly the columns declared with meta.pii.
    2. Masking: as RETAIL_ANALYST every PII value in SECURE.DIM_CUSTOMER equals the expected masked form of the raw
       value (recomputed here in Python); as RETAIL_PII_READER it equals the raw value.
    3. Rows: each analyst role sees, in SECURE.FACT_SALES, exactly the order lines of the store countries mapped to
       it, with the same counts as CORE.
    4. Access: readers cannot query RAW, STAGING, CORE or AI; the Fabric mirror role cannot query CORE.DIM_CUSTOMER
       or SECURE, and none of its tables has a PII column.

Sessions run with USE SECONDARY ROLES NONE: by default a session also activates every other role granted to the
user, and this user holds all of them, which would make every check pass for the wrong reason.

    python -m retail_lakehouse.verify_governance
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import yaml

from retail_lakehouse.prompts import ROOT
from retail_lakehouse.sf import connect

SAMPLE = 3000
REGIONS = {"RETAIL_ANALYST_EU": {"DE", "FR", "GB", "IT", "NL"}, "RETAIL_ANALYST_NA": {"US", "CA"}}
MIRROR_TABLES = [
    "CORE.FACT_SALES",
    "CORE.DIM_PRODUCT",
    "CORE.DIM_STORE",
    "MARTS.DIM_CUSTOMER_PUBLIC",
    "MARTS.FCT_REVIEWS",
    "MARTS.FCT_REVIEW_ASPECTS",
]


def declared_pii() -> dict[str, str]:
    doc = yaml.safe_load((ROOT / "dbt/models/core/_core.yml").read_text())
    model = next(m for m in doc["models"] if m["name"] == "dim_customer")
    return {
        c["name"].upper(): c["config"]["meta"]["pii"]
        for c in model["columns"]
        if c.get("config", {}).get("meta", {}).get("pii")
    }


def mask(value, kind: str):
    """Python twin of the dbt macro `masked`."""
    if value is None:
        return None
    if kind == "name":
        return value[:1] + "***"
    if kind == "email":
        return value[:1] + "***@" + value.split("@", 1)[1]
    if kind == "birth_date":
        return date(value.year, 1, 1)
    if kind == "geo":
        return round(Decimal(value), 1)
    return "***"


def _session(cur, role: str) -> None:
    cur.execute(f"use role {role}")
    cur.execute("use secondary roles none")
    cur.execute("use warehouse RETAIL_WH")


def _denied(cur, sql: str) -> bool:
    try:
        cur.execute(sql)
    except Exception:  # noqa: BLE001 (any refusal counts; the message differs by object type)
        return True
    return False


def _same(a, b) -> bool:
    if isinstance(a, Decimal | float) or isinstance(b, Decimal | float):
        return a is not None and b is not None and Decimal(str(a)) == Decimal(str(b))
    return a == b


def main() -> None:
    pii = declared_pii()
    failures: list[str] = []
    with connect(database="RETAIL") as conn:
        cur = conn.cursor()

        # 1. Classification
        _session(cur, "RETAIL_TRANSFORMER")
        tagged = dict(
            cur.execute(
                "select upper(column_name), tag_value from table(information_schema.tag_references_all_columns("
                "'RETAIL.CORE.DIM_CUSTOMER', 'table')) where tag_name = 'PII'"
            ).fetchall()
        )
        print(f"PII tags on CORE.DIM_CUSTOMER: {len(tagged)} columns; declared in YAML: {len(pii)}")
        if tagged != pii:
            failures.append(f"tags {tagged} differ from declared {pii}")

        # 2. Masking
        cols = sorted(pii)
        raw = {
            r[0]: r[1:]
            for r in cur.execute(
                f"select version_sk, {', '.join(cols)} from CORE.DIM_CUSTOMER sample ({SAMPLE} rows)"
            ).fetchall()
        }
        keys = list(raw)
        for role, expect_raw in [("RETAIL_ANALYST", False), ("RETAIL_PII_READER", True)]:
            _session(cur, role)
            seen = cur.execute(
                f"select version_sk, {', '.join(cols)} from SECURE.DIM_CUSTOMER "
                "where version_sk in (select value from table(flatten(parse_json(%s))))",
                (str(keys).replace("'", '"'),),
            ).fetchall()
            wrong = 0
            for row in seen:
                for i, c in enumerate(cols):
                    want = raw[row[0]][i] if expect_raw else mask(raw[row[0]][i], pii[c])
                    wrong += not (_same(row[i + 1], want) or (row[i + 1] is None and want is None))
            print(
                f"{role:<20} {len(seen):,} customer versions x {len(cols)} PII columns: {wrong} values not as expected"
            )
            if wrong or len(seen) != len(keys):
                failures.append(f"{role}: {wrong} unexpected values, {len(seen)} of {len(keys)} rows visible")

        # 3. Rows
        _session(cur, "RETAIL_TRANSFORMER")
        truth = dict(
            cur.execute(
                "select s.country_code, count(*) from CORE.FACT_SALES f "
                "join CORE.DIM_STORE s on s.store_key = f.store_key and s.is_current group by 1"
            ).fetchall()
        )
        for role, countries in [("RETAIL_ANALYST", set(truth)), *REGIONS.items()]:
            _session(cur, role)
            seen = dict(
                cur.execute(
                    "select s.country_code, count(*) from SECURE.FACT_SALES f "
                    "join SECURE.DIM_STORE s on s.store_key = f.store_key and s.is_current group by 1"
                ).fetchall()
            )
            expected = {c: n for c, n in truth.items() if c in countries}
            ok = seen == expected
            print(
                f"{role:<20} sees {sum(seen.values()):>9,} order lines in {sorted(seen)}: "
                + ("as mapped" if ok else f"EXPECTED {expected}")
            )
            if not ok:
                failures.append(f"{role}: rows {seen} != {expected}")

        # 4. Access
        for role in ["RETAIL_ANALYST", *REGIONS]:
            _session(cur, role)
            for obj in ["RAW.CUSTOMER", "STAGING.STG_CUSTOMER_SNAPSHOT", "CORE.DIM_CUSTOMER", "AI.AI_IDENTITY_RECORDS"]:
                if not _denied(cur, f"select 1 from {obj} limit 1"):
                    failures.append(f"{role} can read {obj}")
            if not _denied(cur, "select get_ddl('view', 'SECURE.FACT_SALES')"):
                failures.append(f"{role} can read the definition of a secure view")
        _session(cur, "RETAIL_FABRIC_MIRROR")
        for obj in ["CORE.DIM_CUSTOMER", "SECURE.DIM_CUSTOMER", "AI.AI_IDENTITY_RECORDS"]:
            if not _denied(cur, f"select 1 from {obj} limit 1"):
                failures.append(f"RETAIL_FABRIC_MIRROR can read {obj}")
        for t in MIRROR_TABLES:
            if _denied(cur, f"select 1 from {t} limit 1"):
                failures.append(f"RETAIL_FABRIC_MIRROR cannot read {t}")
            columns = {r[0] for r in cur.execute(f"select * from {t} limit 0").description}
            leaked = columns & set(pii)
            if leaked:
                failures.append(f"{t} exposes PII columns {sorted(leaked)} to the mirror")
        print(f"access: readers denied RAW/STAGING/CORE/AI; mirror limited to {len(MIRROR_TABLES)} tables without PII")

    print("\ngovernance: " + ("PASS" if not failures else "FAIL"))
    for f in failures:
        print("  " + f)
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
