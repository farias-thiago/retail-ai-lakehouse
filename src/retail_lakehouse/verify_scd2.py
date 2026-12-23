"""Check the SCD2 dimensions and the point-in-time fact against the ground truth, independently of the pipeline.

The expected history of each key is rebuilt here in Python from the seed snapshot and the truth events (deduplicated,
in event-time order), without any of the pipeline SQL, and compared version by version with CORE.DIM_*. The fact is
checked the same way: for every order line of a changed customer, the attributes it resolves to must be the ones
valid on the order date according to the truth.

    python -m retail_lakehouse.verify_scd2
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd

from retail_lakehouse.sf import connect

SEED = Path("data/landing/seed")
TRUTH = Path("data/truth")
EPOCH = datetime(1900, 1, 1)


@dataclass(frozen=True)
class Entity:
    name: str
    key: str
    checked: tuple[str, ...]  # attributes compared version by version
    pii: tuple[str, ...] = ()


ENTITIES = [
    Entity(
        "customer",
        "customer_key",
        ("surname", "street_address", "city", "zip_code", "occupation", "company"),
        ("surname", "street_address", "occupation", "company"),
    ),
    Entity("product", "product_key", ("price", "cost", "sub_category_name")),
    Entity("store", "store_key", ("status", "square_meters", "close_date")),
]


def _norm(v):
    if v is None or (isinstance(v, float) and math.isnan(v)) or v is pd.NaT:
        return None
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime().replace(microsecond=0)
    if isinstance(v, datetime):
        return v.replace(microsecond=0)
    if isinstance(v, str):
        return v.strip() or None
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return v


def expected_history(e: Entity) -> dict[int, list[tuple]]:
    con = duckdb.connect()
    seed = con.execute(f"select * from '{SEED / e.name / e.name}.parquet'").df().set_index(e.key)
    truth = con.execute(f"select * from '{TRUTH / e.name}_changes.parquet' order by event_ts, event_id").df()
    out: dict[int, list[tuple]] = {}
    for key, rows in truth.groupby(e.key, sort=False):
        state = {c: seed.loc[key, c] for c in e.checked}
        versions = [(EPOCH, False, tuple(_norm(state[c]) for c in e.checked))]
        for r in rows.to_dict("records"):
            if r["op"] == "D":
                state = {c: (None if c in e.pii else state[c]) for c in e.checked}
                versions.append((_norm(r["event_ts"]), True, tuple(_norm(state[c]) for c in e.checked)))
            else:
                state = {c: r[c] for c in e.checked}
                versions.append((_norm(r["event_ts"]), False, tuple(_norm(state[c]) for c in e.checked)))
        out[int(key)] = versions
    return out


def actual_history(cur, e: Entity, keys: list[int]) -> dict[int, list[tuple]]:
    cur.execute(
        f"select {e.key}, valid_from, is_deleted, {', '.join(e.checked)} from RETAIL.CORE.DIM_{e.name.upper()} "
        f"where {e.key} in (select value from table(flatten(parse_json(%s)))) order by {e.key}, valid_from",
        (str(keys),),
    )
    out: dict[int, list[tuple]] = {}
    for row in cur.fetchall():
        version = (_norm(row[1]), bool(row[2]), tuple(_norm(v) for v in row[3:]))
        history = out.setdefault(int(row[0]), [])
        # Versions opened by another feed (loyalty enrollment) leave the checked attributes as they were: the CDC
        # truth has no such step, so a version equal to the one before it on what is checked is folded into it.
        if history and history[-1][1:] == version[1:]:
            continue
        history.append(version)
    return out


def check_entity(cur, e: Entity) -> tuple[int, int, list]:
    expected = expected_history(e)
    actual = actual_history(cur, e, sorted(expected))
    mismatches = [(k, expected[k], actual.get(k)) for k in expected if expected[k] != actual.get(k)]
    return len(expected), sum(len(v) for v in expected.values()), mismatches


def check_fact_point_in_time(cur) -> tuple[int, int]:
    """For every order line of a changed customer, the city it resolves to must be the city valid on the order date."""
    history = expected_history(Entity("customer", "customer_key", ("city",)))
    cur.execute(
        "select f.customer_key, f.order_date, c.city from RETAIL.CORE.FACT_SALES f "
        "join RETAIL.CORE.DIM_CUSTOMER c on c.version_sk = f.customer_version_sk "
        "where f.customer_key in (select value from table(flatten(parse_json(%s))))",
        (str(sorted(history)),),
    )
    checked = wrong = 0
    for key, order_date, city in cur.fetchall():
        valid = [v for v in history[int(key)] if v[0] <= datetime.combine(order_date, datetime.min.time())]
        checked += 1
        wrong += valid[-1][2][0] != _norm(city)
    return checked, wrong


def main() -> None:
    with connect(role="RETAIL_TRANSFORMER", warehouse="RETAIL_WH") as conn:
        cur = conn.cursor()
        for e in ENTITIES:
            keys, versions, mismatches = check_entity(cur, e)
            print(
                f"dim_{e.name:<9} keys with changes {keys:>6,}  expected versions {versions:>6,}  "
                f"mismatched keys {len(mismatches)}"
            )
            for k, exp, act in mismatches[:3]:
                print(f"   key {k}\n     expected {exp}\n     actual   {act}")
        checked, wrong = check_fact_point_in_time(cur)
        print(f"fact_sales lines of changed customers {checked:,}; resolved to the wrong city {wrong}")


if __name__ == "__main__":
    main()
