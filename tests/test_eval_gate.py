import json

from retail_lakehouse import evaluate_reviews
from retail_lakehouse.eval_gate import CHECKS
from retail_lakehouse.prompts import current_version


def test_prompt_versions_are_read_from_the_macros():
    assert current_version("er").startswith("er-judge-v")
    assert current_version("reviews").startswith("review-extract-v")


def test_committed_metrics_match_the_current_prompts():
    for use_case, (metrics_path, _, _) in CHECKS.items():
        from retail_lakehouse.prompts import ROOT

        assert json.loads((ROOT / metrics_path).read_text())["prompt_version"] == current_version(use_case)


def _report(**over):
    test = {m: 0.9 for m in evaluate_reviews.HIGHER_IS_BETTER} | {"wrong_product_matches": 0} | over
    return {"llm": {"test": test}}


def test_reviews_gate_passes_when_nothing_is_worse():
    assert evaluate_reviews.gate(_report(), _report()) == []


def test_reviews_gate_flags_a_drop_and_a_wrong_match():
    worse = evaluate_reviews.gate(_report(aspect_f1=0.8, wrong_product_matches=1), _report())
    assert worse == ["aspect_f1: 0.8 < 0.9", "wrong_product_matches: 1 > 0"]


def test_grounding_normalizes_case_and_whitespace():
    assert evaluate_reviews.norm("Got Contoso  E0800 ") == "got contoso e0800"


def test_governance_mask_twin_matches_the_dbt_rules():
    from datetime import date
    from decimal import Decimal

    from retail_lakehouse.verify_governance import mask

    assert mask("Smith", "name") == "S***"
    assert mask("ann@example.com", "email") == "a***@example.com"
    assert mask(date(1980, 7, 14), "birth_date") == date(1980, 1, 1)
    assert mask(Decimal("51.50734"), "geo") == Decimal("51.5")
    assert mask(Decimal("-17.65"), "geo") == Decimal("-17.7")  # ties away from zero, like Snowflake ROUND
    assert mask(Decimal("43.65"), "geo") == Decimal("43.7")
    assert mask("Engineer", "personal") == "***"
    assert mask(None, "name") is None
