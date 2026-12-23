import random
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from retail_lakehouse.generate import cdc, reviews, signups

DAYS = [date(2024, 1, 1) + timedelta(days=i) for i in range(20)]


@pytest.fixture(scope="module")
def customers():
    rng = random.Random(1)
    countries = ["US", "DE", "FR", "GB"]
    rows = []
    for k in range(1, 401):
        rows.append(
            {
                "customer_key": k,
                "geo_area_key": k % 7,
                "given_name": rng.choice(["Robert", "Mary", "Hans", "Claire"]),
                "middle_initial": rng.choice(["A", "B", None]),
                "surname": rng.choice(["Smith", "Meyer", "Martin", "Jones"]),
                "street_address": f"{rng.randint(1, 900)} {rng.choice(['Watson Street', 'Oak Road'])}",
                "city": rng.choice(["Leeds", "Lyon"]),
                "state": "XX",
                "state_full": "Some State",
                "zip_code": rng.choice(["LS1 4AP", "69001"]),
                "country": countries[k % 4],
                "birthday": datetime(1950 + k % 50, 1 + k % 12, 1 + k % 28),
                "occupation": rng.choice(["Clerk", "Chef"]),
                "company": rng.choice(["Opti-Tek", "Acme"]),
                "latitude": 1.0,
                "longitude": 2.0,
            }
        )
    return pd.DataFrame(rows)


def test_cdc_truth_is_deduplicated_and_ordered(customers):
    delivered, truth = cdc.finalize(cdc.customer_events(customers, DAYS), DAYS[-1])
    ids = [e.event_id for e in truth]
    assert len(ids) == len(set(ids))
    assert [e.event_ts for e in truth] == sorted(e.event_ts for e in truth)
    assert len(delivered) >= len(truth)
    assert {e.event_id for e in delivered} == set(ids)
    # A delivery is never before the change happened.
    assert all(e.delivered_on >= e.event_ts.date() for e in delivered)


def test_cdc_changes_only_the_fields_it_reports(customers):
    _, truth = cdc.finalize(cdc.customer_events(customers, DAYS), DAYS[-1])
    current = {r["customer_key"]: r for r in customers.to_dict("records")}
    for e in truth:
        if e.op == "D":
            continue
        before = current[e.key]
        diff = {f for f in e.after if e.after[f] != before[f]}
        assert diff == set(e.changed_fields), e
        current[e.key] = e.after


def test_no_change_after_a_delete(customers):
    _, truth = cdc.finalize(cdc.customer_events(customers, DAYS), DAYS[-1])
    deleted_at = {e.key: e.event_ts for e in truth if e.op == "D"}
    assert all(not (e.key in deleted_at and e.event_ts > deleted_at[e.key]) for e in truth if e.op == "U")


def test_new_street_keeps_the_street_name():
    rng = random.Random(0)
    assert cdc.new_street(rng, "96 Watson Street").endswith(" Watson Street")
    assert cdc.new_street(rng, "Messedamm 2").startswith("Messedamm ")
    assert cdc.new_street(rng, "Rue Haute") == "Rue Haute"


def test_signups_truth_points_at_real_customers(customers):
    out = signups.generate(customers, set(customers["customer_key"]), DAYS)
    keys = set(customers["customer_key"])
    existing = [s for s in out if s.case == "existing"]
    assert existing and all(s.true_customer_key in keys for s in existing)
    assert all(s.true_customer_key is None for s in out if s.case in {"new_person", "namesake", "same_address"})
    # Each existing customer signs up once; repeats are labelled separately.
    assert len({s.true_customer_key for s in existing}) == len(existing)


def test_perturbations_are_applied_as_reported():
    rng = random.Random(3)
    rec = {
        "given_name": "Robert",
        "middle_initial": "A",
        "surname": "Anderson",
        "birthday": date(1980, 3, 7),
        "street_address": "12 Watson Street",
        "city": "Leeds",
        "state": "WY",
        "zip_code": "LS1 4AP",
        "country": "GB",
    }
    donors = [dict(rec, street_address="5 Oak Road", city="York", zip_code="YO1 7HH")]
    for _ in range(200):
        new, applied = signups.perturb(rng, rec, donors, 3)
        changed = {k for k in rec if new[k] != rec[k]}
        assert bool(applied) == bool(changed)
        if "nickname" in applied:
            assert new["given_name"] in signups.NICKNAMES["Robert"] or {"swap_names", "typo_given"} & set(applied)
        if "missing_birthday" in applied:
            assert new["birthday"] is None


def test_reviews_are_about_a_line_of_the_order():
    orders = pd.DataFrame(
        {
            "order_key": [1, 2],
            "customer_key": [10, 20],
            "dt": [datetime(2024, 1, 1)] * 2,
            "delivery_date": [datetime(2024, 1, 2)] * 2,
        }
    )
    order_rows = pd.DataFrame({"order_key": [1, 1, 2], "product_key": [100, 101, 102]})
    products = pd.DataFrame(
        {
            "product_key": [100, 101, 102],
            "product_name": ["Contoso Lamp M100 Red", "WWI Mouse E20 Black", "Fabrikam Cam"],
            "brand": ["Contoso", "WWI", "Fabrikam"],
        }
    )
    customers = pd.DataFrame({"customer_key": [10, 20], "country": ["DE", "US"]})
    out = reviews.generate(orders, order_rows, products, customers, DAYS[:5])
    lines = {(1, 100), (1, 101), (2, 102)}
    assert out
    for r in out:
        assert (r.true_order_key, r.true_product_key) in lines
        assert 1 <= r.rating <= 5
        if r.order_mentioned:
            assert str(r.true_order_key) in r.text
        if r.product_text:
            assert r.product_text.lower() in r.text.lower()
        if r.customer_key == 10:
            assert r.language == "de"
        assert " 1 days" not in r.text


def test_same_day_follow_up_changes_are_applied(customers, monkeypatch):
    # Regression: a follow-up planned for the same day went to a queue that had already been read and was lost.
    monkeypatch.setattr(cdc, "REPEAT_SHARE", 1.0)
    monkeypatch.setattr(cdc, "DELETE_SHARE", 0.0)
    monkeypatch.setattr(cdc, "FOLLOW_UP_DAYS", (0, 0))
    _, truth = cdc.finalize(cdc.customer_events(customers, DAYS), DAYS[-1])
    per_day: dict[tuple, int] = {}
    for e in truth:
        per_day[(e.key, e.event_ts.date())] = per_day.get((e.key, e.event_ts.date()), 0) + 1
    with_follow_up = sum(1 for n in per_day.values() if n >= 2)
    # Every change gets a same-day follow-up. In this small fixture about half are no-ops (two companies only) or
    # roll past midnight; without the fix only chance collisions remain (3 of 235 key-days).
    assert with_follow_up >= 0.3 * len(per_day)
