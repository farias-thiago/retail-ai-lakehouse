"""Generate the synthetic feeds for the replay window and write them into the daily landing batches.

    python -m retail_lakehouse.generate

Writes, per delivery day, ``customer_changes``, ``product_changes``, ``store_changes``, ``loyalty_signups`` and
``reviews`` next to the Contoso order files, and the ground truth into ``data/truth``. Deterministic: the same seeds
always produce the same files. The pipeline never reads ``data/truth``; only the evaluation does.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import duckdb
import pandas as pd

from retail_lakehouse.generate import cdc, reviews, signups
from retail_lakehouse.landing import CUTOFF, LANDING_DIR
from retail_lakehouse.manifest import write_manifest

TRUTH_DIR = Path("data/truth")
LAST_DAY = date(2024, 4, 20)
GENERATED = ["customer_changes", "product_changes", "store_changes", "loyalty_signups", "reviews"]


def replay_days() -> list[date]:
    return [CUTOFF + timedelta(days=i) for i in range(1, (LAST_DAY - CUTOFF).days + 1)]


def _read(sql: str) -> pd.DataFrame:
    return duckdb.connect().execute(sql).df()


def conform(frame: pd.DataFrame, like: Path | None) -> duckdb.DuckDBPyRelation:
    """Give change rows the exact column types of the table they change (pandas turns nullable ints into floats)."""
    con = duckdb.connect()
    con.register("frame", frame)
    types = {} if like is None else {r[0]: r[1] for r in con.execute(f"describe select * from '{like}'").fetchall()}
    cols = [f'try_cast("{c}" as {types[c]}) as "{c}"' if c in types else f'"{c}"' for c in frame.columns]
    return con.sql(f"select {', '.join(cols)} from frame")


def write_by_day(frame: pd.DataFrame, table: str, day_column: str, like: Path | None = None) -> None:
    days = pd.to_datetime(frame[day_column]).dt.date.to_numpy()
    for day in sorted(set(days)):
        part = frame[days == day].drop(columns=[c for c in ["delivered_on"] if c in frame])
        out = LANDING_DIR / "batches" / day.isoformat() / f"{table}.parquet"
        conform(part, like).write_parquet(str(out), compression="zstd")


def main() -> None:
    seed = LANDING_DIR / "seed"
    customers = _read(f"select * from '{seed}/customer/customer.parquet'")
    products = _read(f"select * from '{seed}/product/product.parquet'")
    stores = _read(f"select * from '{seed}/store/store.parquet'")
    orders = _read(f"select * from '{LANDING_DIR}/batches/*/orders.parquet'")
    order_rows = _read(f"select * from '{LANDING_DIR}/batches/*/order_rows.parquet'")
    days = replay_days()

    for f in LANDING_DIR.glob("batches/*/*.parquet"):
        if f.stem in GENERATED:
            f.unlink()
    TRUTH_DIR.mkdir(parents=True, exist_ok=True)

    events = cdc.customer_events(customers, days) + cdc.product_events(products, days) + cdc.store_events(stores, days)
    delivered, truth_events = cdc.finalize(events, days[-1])
    for entity, key, table in [
        ("customer", "customer_key", "customer_changes"),
        ("product", "product_key", "product_changes"),
        ("store", "store_key", "store_changes"),
    ]:
        like = LANDING_DIR / "seed" / entity / f"{entity}.parquet"
        write_by_day(cdc.to_frame(delivered, entity, key), table, "delivered_on", like)
        truth = cdc.to_frame(truth_events, entity, key)
        truth["changed_fields"] = [",".join(e.changed_fields) for e in truth_events if e.entity == entity]
        truth["change_type"] = [e.change_type for e in truth_events if e.entity == entity]
        truth.to_parquet(TRUTH_DIR / f"{table}.parquet", index=False)

    buyers = set(orders["customer_key"])
    s_source, s_truth = signups.to_frames(signups.generate(customers, buyers, days))
    write_by_day(s_source, "loyalty_signups", "signup_ts")
    s_truth.to_parquet(TRUTH_DIR / "loyalty_signups.parquet", index=False)

    r_source, r_truth = reviews.to_frames(reviews.generate(orders, order_rows, products, customers, days))
    write_by_day(r_source, "reviews", "review_ts")
    r_truth.to_parquet(TRUTH_DIR / "reviews.parquet", index=False)

    entries = write_manifest(LANDING_DIR)
    totals: dict[str, int] = {}
    for e in entries:
        if e.kind == "batch":
            totals[e.table] = totals.get(e.table, 0) + e.rows
    for table, rows in sorted(totals.items()):
        print(f"{table:<18}{rows:>9,}")
    print(f"truth events: {len(truth_events):,}; delivered events: {len(delivered):,}")


if __name__ == "__main__":
    main()
