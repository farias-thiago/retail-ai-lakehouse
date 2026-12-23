"""Formatting helpers of the static HTML snapshot of the Power BI report (fabric/report/build_html_report.py)."""

import importlib.util
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "fabric" / "report" / "build_html_report.py"
_spec = importlib.util.spec_from_file_location("build_html_report", _PATH)
html = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(html)


@pytest.mark.parametrize(
    ("value", "money", "shown"),
    [
        (318_425_877.52, True, "$318M"),
        (1_990.4, True, "$1.99K"),
        (159_870, False, "160K"),
        (2_750, False, "2,750"),
        (2_090_000, True, "$2.09M"),
    ],
)
def test_compact_numbers(value, money, shown):
    assert html.compact(value, money=money) == shown


def test_tone_follows_direction_and_preference():
    assert html.tone(0.08) == "good"
    assert html.tone(-0.28) == "bad"
    assert html.tone(0.024, up_is_good=False) == "bad"  # a rising negative-mention share is bad news
    assert html.tone(None) == "flat"
    assert html.tone(0.0) == "flat"


def test_age_bands_sort_by_age_whatever_the_dash():
    # regression: '70+' sorted first and 'unknown' was not recognised because the model uses '-' and lower case
    bands = ["70+", "unknown", "25-39", "18–24", "55-69", "40-54"]
    assert sorted(bands, key=html.age_key) == ["18–24", "25-39", "40-54", "55-69", "70+", "unknown"]


@pytest.mark.parametrize("top", [0.06, 7, 19_600, 444_516_718])
def test_ticks_cover_the_maximum(top):
    t = html.ticks(top)
    assert t[0] == 0 and t[-1] >= top and len(t) <= 6


def test_chart_numbers_use_k_from_one_thousand():
    # regression: axes mixed "5,000" with "10K"
    assert html.num_fmt(5_000, axis=True) == "5K"
    assert html.num_fmt(9_321) == "9.32K"
    assert html.num_fmt(73) == "73"


def test_dax_columns_are_cleaned():
    assert html.clean([{"Date[Year]": 2023, "[net]": 1.0}]) == [{"Year": 2023, "net": 1.0}]
