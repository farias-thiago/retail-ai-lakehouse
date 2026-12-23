"""Change feeds for customers, products and stores during the replay window.

Each event carries the full after-image of the row (or only the key for a delete), an ``event_id``, the time the
change happened (``event_ts``) and the time it was delivered. Delivery is deliberately imperfect, as in real CDC
feeds: some events arrive one to three days late (so they show up in a later daily batch than their ``event_ts``),
some arrive twice, and some keys change twice in a few days so a late event can arrive after a newer one.

The ground truth is the list of events actually applied, deduplicated and in ``event_ts`` order. The SCD2 tests
rebuild the expected history from it and compare it with what the pipeline produced.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import pandas as pd

CUSTOMER_CHANGES_PER_DAY = 12
PRODUCT_CHANGES_PER_DAY = 1.5
STORE_EVENTS = 6
DELETE_SHARE = 0.03
LATE_SHARE = 0.10
DUPLICATE_SHARE = 0.05
REPEAT_SHARE = 0.20  # changes followed by a second change to the same key within a few days
FOLLOW_UP_DAYS = (0, 2)  # how many days later the follow-up change happens

CUSTOMER_FIELDS_BY_CHANGE = {
    "move": ["street_address", "city", "state", "state_full", "zip_code", "latitude", "longitude", "geo_area_key"],
    "surname": ["surname"],
    "job": ["occupation", "company"],
}


@dataclass
class Event:
    entity: str
    key: int
    op: str  # U | D
    change_type: str
    event_ts: datetime
    delivered_on: date
    after: dict
    changed_fields: list[str]
    event_id: str = ""


def _random_ts(rng: random.Random, day: date) -> datetime:
    return datetime.combine(day, datetime.min.time()) + timedelta(seconds=rng.randrange(6 * 3600, 22 * 3600))


def _delivery_day(rng: random.Random, ts: datetime, last_day: date) -> date:
    day = ts.date()
    if rng.random() < LATE_SHARE:
        day += timedelta(days=rng.randint(1, 3))
    return min(day, last_day)


def new_street(rng: random.Random, donor_street: str) -> str:
    """A different house number on a real street of the same country ("96 Watson Street", "Messedamm 2")."""
    parts = donor_street.split(" ")
    if parts[0].isdigit():
        parts[0] = str(rng.randint(1, 999))
    elif parts[-1].isdigit():
        parts[-1] = str(rng.randint(1, 199))
    return " ".join(parts)


def _customer_change(rng: random.Random, row: dict, donors: dict[str, list[dict]], change: str) -> tuple[dict, list]:
    after = dict(row)
    if change == "move":
        donor = rng.choice(donors[row["country"]])
        for f in CUSTOMER_FIELDS_BY_CHANGE["move"]:
            after[f] = donor[f]
        after["street_address"] = new_street(rng, donor["street_address"])
    elif change == "surname":
        after["surname"] = rng.choice(donors[row["country"]])["surname"]
    else:
        donor = rng.choice(donors[row["country"]])
        after["occupation"], after["company"] = donor["occupation"], donor["company"]
    changed = [f for f in CUSTOMER_FIELDS_BY_CHANGE[change] if after[f] != row[f]]
    return after, changed


def customer_events(customers: pd.DataFrame, days: list[date], seed: int = 11) -> list[Event]:
    rng = random.Random(seed)
    rows = {r["customer_key"]: r for r in customers.to_dict("records")}
    donors: dict[str, list[dict]] = {}
    for r in rows.values():
        donors.setdefault(r["country"], []).append(r)
    keys = sorted(rows)
    current = {k: dict(v) for k, v in rows.items()}
    deleted: set[int] = set()
    events: list[Event] = []
    last_day = days[-1]

    # Planned changes are applied on their own day, in event_ts order, so every after-image is built on the state
    # that really existed at that moment (a follow-up change planned days ahead must not skip a change in between).
    pending: dict[date, list[tuple[datetime, int, str]]] = {}
    for day in days:
        todays = list(pending.pop(day, []))
        for _ in range(rng.randint(CUSTOMER_CHANGES_PER_DAY - 4, CUSTOMER_CHANGES_PER_DAY + 4)):
            ts = _random_ts(rng, day)
            kind = (
                "erasure" if rng.random() < DELETE_SHARE else rng.choices(["move", "surname", "job"], [60, 15, 25])[0]
            )
            key = rng.choice(keys)
            todays.append((ts, key, kind))
            if kind != "erasure" and rng.random() < REPEAT_SHARE:
                later = ts + timedelta(days=rng.randint(*FOLLOW_UP_DAYS), hours=rng.randint(1, 8))
                if later.date() == day:
                    todays.append((later, key, "job"))
                elif later.date() <= last_day:
                    pending.setdefault(later.date(), []).append((later, key, "job"))
        for ts, key, kind in sorted(todays):
            if key in deleted:
                continue
            if kind == "erasure":
                deleted.add(key)
                events.append(Event("customer", key, "D", "erasure", ts, _delivery_day(rng, ts, last_day), {}, []))
                continue
            after, changed = _customer_change(rng, current[key], donors, kind)
            if not changed:
                continue
            current[key] = after
            events.append(Event("customer", key, "U", kind, ts, _delivery_day(rng, ts, last_day), after, changed))
    return events


def product_events(products: pd.DataFrame, days: list[date], seed: int = 12) -> list[Event]:
    rng = random.Random(seed)
    current = {r["product_key"]: r for r in products.to_dict("records")}
    keys = sorted(current)
    subcats = sorted({(r["category_name"], r["sub_category_name"]) for r in current.values()})
    events: list[Event] = []
    for day in days:
        n = int(PRODUCT_CHANGES_PER_DAY) + (rng.random() < PRODUCT_CHANGES_PER_DAY % 1)
        for _ in range(n):
            key = rng.choice(keys)
            after = dict(current[key])
            ts = _random_ts(rng, day)
            if rng.random() < 0.85:
                factor = rng.choice([0.8, 0.85, 0.9, 0.95, 1.05, 1.1, 1.15])
                after["price"] = round(float(after["price"]) * factor, 2)
                after["cost"] = round(float(after["cost"]) * (1 + (factor - 1) / 2), 2)
                change, changed = "reprice", ["price", "cost"]
            else:
                same_cat = [s for c, s in subcats if c == after["category_name"] and s != after["sub_category_name"]]
                if not same_cat:
                    continue
                after["sub_category_name"] = rng.choice(same_cat)
                change, changed = "recategorize", ["sub_category_name"]
            current[key] = after
            events.append(Event("product", key, "U", change, ts, _delivery_day(rng, ts, days[-1]), after, changed))
    return events


def store_events(stores: pd.DataFrame, days: list[date], seed: int = 13) -> list[Event]:
    rng = random.Random(seed)
    open_stores = [r for r in stores.to_dict("records") if r["close_date"] is None or pd.isna(r["close_date"])]
    picks = rng.sample(open_stores, STORE_EVENTS)
    events: list[Event] = []
    for i, row in enumerate(picks):
        day = days[rng.randrange(len(days))]
        ts = _random_ts(rng, day)
        after = dict(row)
        if i < 2:
            after["status"], after["close_date"] = "Closed", datetime.combine(day, datetime.min.time())
            change, changed = "close", ["status", "close_date"]
        else:
            after["square_meters"] = int(row["square_meters"] * rng.choice([1.2, 1.5, 0.8]))
            change, changed = "resize", ["square_meters"]
        events.append(
            Event("store", row["store_key"], "U", change, ts, _delivery_day(rng, ts, days[-1]), after, changed)
        )
    return events


def finalize(events: list[Event], last_day: date, seed: int = 14) -> tuple[list[Event], list[Event]]:
    """Assign ids and add duplicate deliveries. Returns (delivered, truth)."""
    rng = random.Random(seed)
    events = sorted(events, key=lambda e: (e.event_ts, e.entity, e.key))
    for i, e in enumerate(events, 1):
        e.event_id = f"{e.entity[:1]}{i:07d}"
    delivered = list(events)
    for e in events:
        if rng.random() < DUPLICATE_SHARE:
            delivered.append(
                Event(
                    e.entity,
                    e.key,
                    e.op,
                    e.change_type,
                    e.event_ts,
                    min(e.delivered_on + timedelta(days=rng.choice([0, 1])), last_day),
                    e.after,
                    e.changed_fields,
                    e.event_id,
                )
            )
    return delivered, events


def to_frame(events: list[Event], entity: str, key_column: str) -> pd.DataFrame:
    records = []
    for e in events:
        if e.entity != entity:
            continue
        rec = {k: v for k, v in e.after.items() if k != key_column} if e.op == "U" else {}
        rec.update(
            {
                "event_id": e.event_id,
                "op": e.op,
                "event_ts": e.event_ts,
                key_column: e.key,
                "delivered_on": e.delivered_on,
            }
        )
        records.append(rec)
    return pd.DataFrame.from_records(records)
