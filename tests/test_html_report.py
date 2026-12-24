"""Data helpers of the interactive HTML snapshot of the Power BI report (fabric/report/build_html_report.py)."""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "fabric" / "report" / "build_html_report.py"
_spec = importlib.util.spec_from_file_location("build_html_report", _PATH)
html = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(html)


def test_age_bands_sort_by_age_whatever_the_dash():
    # regression: '70+' sorted first and 'unknown' was not recognised because the model uses '-' and lower case
    bands = ["70+", "unknown", "25-39", "18–24", "55-69", "40-54"]
    assert sorted(bands, key=html.age_key) == ["18–24", "25-39", "40-54", "55-69", "70+", "unknown"]


def test_dax_columns_are_cleaned():
    assert html.clean([{"Date[Year]": 2023, "[net]": 1.0}]) == [{"Year": 2023, "net": 1.0}]


def test_text_columns_are_dictionary_encoded():
    rows = [{"country": "Online", "net": 3.5}, {"country": "Germany", "net": 1.0}, {"country": "Online", "net": 2.0}]
    out = html.encode(rows, ["country", "net"], {"country"})
    assert out["dicts"] == {"country": ["Germany", "Online"]}
    assert out["rows"] == [[1, 3.5], [0, 1.0], [1, 2.0]]


def test_week_starts_on_monday():
    assert html.week_start("2024-04-20T00:00:00") == "2024-04-15"
    assert html.week_start("2024-04-15") == "2024-04-15"


def test_values_are_compared_exactly_not_rounded():
    # regression: cube values rounded to cents drifted $0.87 from the model over 41K cells
    assert html.close(318425877.52005774, 318425877.52005774)
    assert not html.close(318425876.6499983, 318425877.52005774)
    assert html.mismatches({"v.k": {"value": 1.0}}, {"v.k": {"value": 1.5}}) == ["v.k.value: page 1.0 vs model 1.5"]


def test_date_range_is_a_dax_filter():
    f = html.date_range("2024-01-01", "2024-01-20")
    assert "DATE(2024,1,1)" in f and "DATE(2024,1,20)" in f


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_engine_core_rules():
    engine = _PATH.with_name("engine.js")
    script = Path(__file__).with_name("js") / "engine_test.js"
    out = subprocess.run(["node", str(script), str(engine)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
