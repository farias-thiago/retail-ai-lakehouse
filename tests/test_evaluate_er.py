import pandas as pd

from retail_lakehouse.evaluate_er import NEW_KEY_BASE, gate, resolve, score


def _signups():
    # S1 is customer 10; S2 is a new person; S3 is S2 signing up again; S4 is a namesake of customer 10.
    return pd.DataFrame(
        {
            "signup_id": ["S000001", "S000002", "S000003", "S000004"],
            "expected_key": [10.0, None, None, None],
            "person": ["C10", "N1", "N1", "N2"],
            "case": ["existing", "new_person", "repeat_signup", "namesake"],
        }
    )


def _candidates():
    return pd.DataFrame(
        {
            "signup_id": ["S000001", "S000003", "S000004", "S000004"],
            "target_id": ["C10", "S000002", "C10", "S000001"],
            "target_customer_key": [10.0, None, 10.0, None],
            "match_score": [9.0, 8.5, 6.5, 6.0],
            "ok": [True, True, False, False],
        }
    )


def test_resolve_follows_earlier_signups_and_numbers_new_customers():
    golden = resolve(_signups(), _candidates(), lambda c: c.ok)
    assert golden == {
        "S000001": 10,
        "S000002": NEW_KEY_BASE + 2,
        "S000003": NEW_KEY_BASE + 2,  # joins the golden customer of the sign-up it matched
        "S000004": NEW_KEY_BASE + 4,
    }


def test_resolve_prefers_the_highest_score():
    c = _candidates()
    c.loc[2, "ok"] = True  # the namesake pair is accepted too, but S000001's own pair is not in play here
    golden = resolve(_signups(), c, lambda x: x.ok)
    assert golden["S000004"] == 10  # a wrong link: score() must count it


def test_score_counts_a_namesake_merge_as_a_wrong_link():
    c = _candidates()
    c.loc[2, "ok"] = True
    m = score(_signups(), resolve(_signups(), c, lambda x: x.ok))
    assert m["wrong_links"] == 1
    assert m["link_precision"] == 0.5
    assert m["accuracy_by_case"]["namesake"] == 0.0


def test_score_perfect_resolution():
    m = score(_signups(), resolve(_signups(), _candidates(), lambda c: c.ok))
    assert m["accuracy"] == 1.0
    assert m["wrong_links"] == 0
    assert m["repeat_pair_recall"] == 1.0


def test_gate_fails_on_any_regression():
    base = {
        "methods": {
            "pipeline": {
                "test": {
                    "accuracy": 0.98,
                    "link_precision": 1.0,
                    "link_recall": 0.97,
                    "new_customer_accuracy": 1.0,
                    "repeat_pair_recall": 1.0,
                    "wrong_links": 0,
                }
            }
        }
    }
    same = {"methods": {"pipeline": {"test": dict(base["methods"]["pipeline"]["test"])}}}
    assert gate(same, base) == []
    worse = {"methods": {"pipeline": {"test": dict(base["methods"]["pipeline"]["test"], wrong_links=2)}}}
    assert gate(worse, base) == ["wrong_links: 2 > 0"]
