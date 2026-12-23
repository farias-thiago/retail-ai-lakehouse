"""Loyalty program sign-ups: the messy second source of customers that entity resolution has to match.

Most sign-ups come from people who are already Contoso customers, typed by hand into a web form, so the same person
looks different: nicknames, typos, a missing or extra middle initial, abbreviated street types, a new address after
a move, names swapped between fields, day and month swapped in the birthday. The rest are new people, and some of
them are deliberately hard: they share a full name with an existing customer in the same country (the base data
already has 5,790 customers who share a name with someone else), or they live at the same address as one (family).

Ground truth per sign-up: the customer it belongs to (or a new person id), the perturbations applied and a
difficulty label, so the matcher can be scored per case type and against a rules-only baseline.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import pandas as pd

SIGNUPS_PER_DAY = 25
EXISTING_SHARE = 0.70
REPEAT_SIGNUP_SHARE = 0.03

NICKNAMES = {
    "Robert": ["Bob", "Rob", "Bobby"],
    "William": ["Bill", "Will", "Billy"],
    "James": ["Jim", "Jimmy", "Jamie"],
    "John": ["Johnny", "Jack"],
    "Michael": ["Mike", "Mick"],
    "David": ["Dave"],
    "Richard": ["Rick", "Dick"],
    "Thomas": ["Tom", "Tommy"],
    "Charles": ["Charlie", "Chuck"],
    "Joseph": ["Joe", "Joey"],
    "Daniel": ["Dan", "Danny"],
    "Christopher": ["Chris"],
    "Elizabeth": ["Liz", "Beth", "Betty"],
    "Margaret": ["Maggie", "Peggy"],
    "Jennifer": ["Jen", "Jenny"],
    "Katherine": ["Kate", "Kathy"],
    "Patricia": ["Pat", "Patty"],
    "Anthony": ["Tony"],
    "Edward": ["Ed", "Eddie"],
    "Matthew": ["Matt"],
    "Andrew": ["Andy", "Drew"],
    "Steven": ["Steve"],
    "Nicholas": ["Nick"],
    "Benjamin": ["Ben"],
    "Alexander": ["Alex"],
    "Susan": ["Sue"],
    "Deborah": ["Debbie"],
    "Kimberly": ["Kim"],
    "Rebecca": ["Becky"],
    "Samuel": ["Sam"],
    "Timothy": ["Tim"],
    "Johannes": ["Hannes"],
    "Wolfgang": ["Wolf"],
    "Matthias": ["Matze"],
    "Katharina": ["Kathi"],
    "Christine": ["Chris"],
    "Nicolas": ["Nico"],
    "Guillaume": ["Guill"],
    "Giuseppe": ["Beppe", "Pino"],
}

STREET_ABBREVIATIONS = [
    (" Street", " St"),
    (" Road", " Rd"),
    (" Avenue", " Ave"),
    (" Drive", " Dr"),
    (" Lane", " Ln"),
    (" Boulevard", " Blvd"),
    ("strasse", "str."),
    ("straße", "str."),
    ("Boulevard ", "Bd "),
    ("Rue ", "R. "),
]

PERTURBATIONS = [
    "nickname",
    "typo_surname",
    "typo_given",
    "drop_middle",
    "abbreviate_street",
    "house_number_typo",
    "zip_format",
    "uppercase",
    "swap_names",
    "swap_birthday_day_month",
    "missing_birthday",
    "moved",
]


@dataclass
class Signup:
    signup_id: str
    signup_ts: datetime
    record: dict
    true_customer_key: int | None
    true_person_id: str
    case: str  # existing | new_person | namesake | same_address | repeat_signup
    perturbations: list[str] = field(default_factory=list)


def _typo(rng: random.Random, s: str) -> str:
    if len(s) < 4:
        return s
    i = rng.randrange(1, len(s) - 1)
    kind = rng.choice(["swap", "drop", "double"])
    if kind == "swap":
        return s[:i] + s[i + 1] + s[i] + s[i + 2 :]
    if kind == "drop":
        return s[:i] + s[i + 1 :]
    return s[:i] + s[i] + s[i:]


def _abbreviate(street: str) -> str | None:
    for long, short in STREET_ABBREVIATIONS:
        if long in street:
            return street.replace(long, short)
    return None


def _email(rng: random.Random, given: str, surname: str) -> str:
    local = rng.choice([f"{given}.{surname}", f"{given[0]}{surname}", f"{given}{rng.randint(1, 99)}"])
    local = "".join(c for c in local.lower() if c.isalnum() or c == ".")
    return f"{local}@{rng.choice(['example.com', 'example.org', 'example.net'])}"


def base_record(row: dict) -> dict:
    return {
        "given_name": row["given_name"],
        "middle_initial": row["middle_initial"],
        "surname": row["surname"],
        "birthday": row["birthday"].date() if isinstance(row["birthday"], datetime) else row["birthday"],
        "street_address": row["street_address"],
        "city": row["city"],
        "state": row["state"],
        "zip_code": row["zip_code"],
        "country": row["country"],
    }


def perturb(rng: random.Random, rec: dict, donors: list[dict], n: int) -> tuple[dict, list[str]]:
    rec = dict(rec)
    applied: list[str] = []
    for p in rng.sample(PERTURBATIONS, len(PERTURBATIONS)):
        if len(applied) == n:
            break
        if p == "nickname" and rec["given_name"] in NICKNAMES:
            rec["given_name"] = rng.choice(NICKNAMES[rec["given_name"]])
        elif p == "typo_surname":
            new = _typo(rng, rec["surname"])
            if new == rec["surname"]:
                continue
            rec["surname"] = new
        elif p == "typo_given":
            new = _typo(rng, rec["given_name"])
            if new == rec["given_name"]:
                continue
            rec["given_name"] = new
        elif p == "drop_middle" and rec["middle_initial"]:
            rec["middle_initial"] = None
        elif p == "abbreviate_street":
            new = _abbreviate(rec["street_address"])
            if not new:
                continue
            rec["street_address"] = new
        elif p == "house_number_typo":
            digits = [i for i, c in enumerate(rec["street_address"]) if c.isdigit()]
            if not digits:
                continue
            i = rng.choice(digits)
            rec["street_address"] = rec["street_address"][:i] + str(rng.randint(0, 9)) + rec["street_address"][i + 1 :]
        elif p == "zip_format" and " " in (rec["zip_code"] or ""):
            rec["zip_code"] = rec["zip_code"].replace(" ", "")
        elif p == "uppercase":
            rec["surname"] = rec["surname"].upper()
            rec["street_address"] = rec["street_address"].upper()
        elif p == "swap_names":
            rec["given_name"], rec["surname"] = rec["surname"], rec["given_name"]
        elif p == "swap_birthday_day_month" and rec["birthday"] and rec["birthday"].day <= 12:
            b = rec["birthday"]
            if b.day == b.month:
                continue
            rec["birthday"] = date(b.year, b.day, b.month)
        elif p == "missing_birthday" and rec["birthday"]:
            rec["birthday"] = None
        elif p == "moved":
            donor = rng.choice(donors)
            for f in ["street_address", "city", "state", "zip_code"]:
                rec[f] = donor[f]
        else:
            continue
        applied.append(p)
    return rec, applied


def _new_person(rng: random.Random, donors: list[dict]) -> dict:
    a, b, c = rng.choice(donors), rng.choice(donors), rng.choice(donors)
    rec = base_record(a)
    rec["surname"] = b["surname"]
    for f in ["street_address", "city", "state", "zip_code"]:
        rec[f] = c[f]
    rec["birthday"] = date(rng.randint(1945, 2004), rng.randint(1, 12), rng.randint(1, 28))
    return rec


def generate(customers: pd.DataFrame, buyers: set[int], days: list[date], seed: int = 21) -> list[Signup]:
    rng = random.Random(seed)
    rows = customers.to_dict("records")
    by_key = {r["customer_key"]: r for r in rows}
    by_country: dict[str, list[dict]] = {}
    for r in rows:
        by_country.setdefault(r["country"], []).append(r)
    buyer_keys = sorted(k for k in buyers if k in by_key)
    used: set[int] = set()
    out: list[Signup] = []
    n_new = 0

    for day in days:
        for _ in range(rng.randint(SIGNUPS_PER_DAY - 6, SIGNUPS_PER_DAY + 6)):
            ts = datetime.combine(day, datetime.min.time()) + timedelta(seconds=rng.randrange(0, 86400))
            sid = f"S{len(out) + 1:06d}"
            if out and rng.random() < REPEAT_SIGNUP_SHARE:
                prev = rng.choice(out)
                rec, applied = perturb(rng, prev.record, by_country[prev.record["country"]], rng.randint(0, 1))
                out.append(Signup(sid, ts, rec, prev.true_customer_key, prev.true_person_id, "repeat_signup", applied))
                continue
            if rng.random() < EXISTING_SHARE:
                key = rng.choice(buyer_keys)
                while key in used:
                    key = rng.choice(buyer_keys)
                used.add(key)
                row = by_key[key]
                n = rng.choices([0, 1, 2, 3], weights=[15, 35, 35, 15])[0]
                rec, applied = perturb(rng, base_record(row), by_country[row["country"]], n)
                out.append(Signup(sid, ts, rec, key, f"C{key}", "existing", applied))
                continue
            n_new += 1
            pid = f"N{n_new:06d}"
            country = rng.choice(list(by_country))
            donors = by_country[country]
            kind = rng.choices(["new_person", "namesake", "same_address"], weights=[70, 20, 10])[0]
            rec = _new_person(rng, donors)
            if kind == "namesake":
                twin = rng.choice(donors)
                rec["given_name"], rec["surname"], rec["middle_initial"] = (
                    twin["given_name"],
                    twin["surname"],
                    rng.choice([twin["middle_initial"], None]),
                )
            elif kind == "same_address":
                housemate = rng.choice(donors)
                rec["surname"] = housemate["surname"]
                for f in ["street_address", "city", "state", "zip_code"]:
                    rec[f] = housemate[f]
            out.append(Signup(sid, ts, rec, None, pid, kind, []))

    for s in out:
        s.record["email"] = _email(rng, s.record["given_name"] or "x", s.record["surname"] or "x")
    return out


def to_frames(signups: list[Signup]) -> tuple[pd.DataFrame, pd.DataFrame]:
    source = pd.DataFrame.from_records(
        [{"signup_id": s.signup_id, "signup_ts": s.signup_ts, **s.record} for s in signups]
    )
    truth = pd.DataFrame.from_records(
        [
            {
                "signup_id": s.signup_id,
                "true_customer_key": s.true_customer_key,
                "true_person_id": s.true_person_id,
                "case": s.case,
                "perturbations": ",".join(s.perturbations),
                "n_perturbations": len(s.perturbations),
            }
            for s in signups
        ]
    )
    return source, truth
