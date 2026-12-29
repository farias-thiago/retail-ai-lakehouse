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


def _health_inputs():
    h = {
        "loads": [
            {"batch": "seed", "files": 7, "expected": 100, "loaded": 100, "differences": 0, "not_ok": 0},
            {"batch": "2024-01-01", "files": 6, "expected": 10, "loaded": 10, "differences": 0, "not_ok": 0},
        ],
        "credits": [
            {"day": "2026-12-23", "compute": 3.0, "cloud_services": 0.0, "ai": 6.0},
            {"day": "2026-12-24", "compute": 0.0, "cloud_services": 1.0, "ai": 0.0},
        ],
        "idle_days": [
            {
                "day": "2026-12-24",
                "compute": 0.0,
                "cloud_services": 1.0,
                "ai": 0.0,
                "mirror_queries": 7680,
                "mirror_cloud_services": 0.9,
            }
        ],  # fmt: skip
        "ai": [{"function": "AI_COMPLETE", "model": "m", "tokens": 1000, "credits": 6.0}],
        "dbt": [{"day": "2026-12-23", "warehouse": "W", "queries": 10, "failed": 1, "seconds": 12.4}],
    }
    same = {"rows_production": 5, "rows_clone": 5, "only_in_production": 0, "only_in_clone": 0}
    rec = {"crash": {"models_finished": 2}, "after_crash": {t: dict(same) for t in html.SCD_TABLES},
           "after_rerun": {t: dict(same) for t in html.SCD_TABLES},
           "bench": {"XSMALL": {"seconds": 29.7}, "SMALL": {"seconds": 30.6}},
           "billed_credits": {"RETAIL_BENCH_XSMALL": 0.039, "RETAIL_BENCH_SMALL": 0.0585}}  # fmt: skip
    evo = {"drift": {"refused": True, "rows_loaded": 0},
           "evolution": {"rows_loaded_with_new_column": 24}, "isolation": {"new_column_reached_staging": False},
           "breaking": {"retype": {"failed_on_contract": True}, "drop": {"failed_on_contract": True}}}  # fmt: skip
    return h, rec, evo


def test_health_summary_counts_files_rows_and_ai_share():
    s = html.health_summary(*_health_inputs())
    assert s["kpis"][0][1:] == ("13", "110 rows · 0 differences")
    assert s["kpis"][1][1] == "0"
    assert s["kpis"][3][1] == "60%"  # 6 of 10 credits
    assert s["loads"]["days"] == ["2024-01-01"]  # the seed is not a daily batch
    assert s["idle_avg"] == 1.0


def test_health_summary_shows_any_row_off_after_a_crash():
    h, rec, evo = _health_inputs()
    rec["after_rerun"]["FACT_SALES"]["only_in_clone"] = 3
    rec["after_crash"]["DIM_STORE"]["rows_clone"] = 4  # a missing row counts even when EXCEPT finds nothing
    assert html.health_summary(h, rec, evo)["kpis"][1][1] == "4"


def test_health_summary_reports_a_contract_that_let_a_change_through():
    h, rec, evo = _health_inputs()
    evo["breaking"]["drop"]["failed_on_contract"] = False
    assert html.health_summary(h, rec, evo)["schema"][3][1] == "Built"
