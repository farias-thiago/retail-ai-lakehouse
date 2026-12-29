"""Render an interactive, self-contained HTML snapshot of the Power BI report "Retail Lakehouse".

The data comes from the semantic model itself (DAX executeQueries on the Direct Lake model): small cubes and row
sets at the grain of the filters, recomputed in the browser as filters change, with Power BI-style
cross-filtering on click and tooltips (engine.js, spec.js, Apache ECharts embedded). Distinct counts stay exact:
orders come from an order cube (or per-category distinct orders, category being single-select) and customers from
a customer × period table. Page titles, palettes and the guide text come from report_builder.py, the declaration
that builds the Power BI report.

Before writing the page, its own JavaScript runs in Node on the default views (and on 2024 for sales, where the
April 20 cap matters) and must reproduce the model's measures; any difference stops the build.

    python fabric/report/build_html_report.py          # needs FABRIC_TENANT and the personal az login
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
import time
from datetime import UTC, date, datetime, timedelta
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import report_builder as rb  # noqa: E402

OUT = HERE / "retail-ai-lakehouse.html"
ECHARTS = HERE / "vendor" / "echarts-6.1.0.min.js"
ENGINE, SPEC = HERE / "engine.js", HERE / "spec.js"
DEFAULT_YEAR = 2023
TITLES = {p["name"]: p for p in rb.PAGES}

# ── reference measures (what the default views must reproduce) ─────────────────────────────────────────────────

SALES_KPI = {
    "net": "Net Sales", "margin": "Gross Margin %", "orders": "Orders", "aov": "Avg Order Value",
    "net_y": "Net Sales YoY %", "net_q": "Net Sales QoQ %", "margin_y": "Margin YoY Pts", "margin_q": "Margin QoQ Pts",
    "orders_y": "Orders YoY %", "orders_q": "Orders QoQ %", "aov_y": "AOV YoY %", "aov_q": "AOV QoQ %",
}  # fmt: skip
LOYALTY_KPI = {
    "share": "Loyalty Member Sales %", "share_q": "Member Share QoQ Pts", "members": "Loyalty Members",
    "fresh": "Golden Customers from Sign-ups", "msales": "Member Net Sales", "msales_q": "Member Sales QoQ %",
    "cust": "Customers", "cust_y": "Customers YoY %", "cust_q": "Customers QoQ %",
}  # fmt: skip
REVIEW_KPI = {
    "rating": "Avg Rating", "rating_q": "Rating QoQ %", "neg": "Negative Share", "neg_q": "Negative Share QoQ Pts",
    "reviews": "Review Count", "reviews_q": "Reviews QoQ %", "match": "Product Match %", "match_q": "Match QoQ Pts",
}  # fmt: skip
FORECAST_KPI = {
    "wape": "WAPE LightGBM", "reduction": "Error Reduction Pts", "naive": "WAPE Seasonal Naive",
    "units": "Forecast Units Next 8 Weeks", "units_y": "Forecast YoY %", "window": "Forecast Window Label",
}  # fmt: skip


def measures(pairs: dict[str, str]) -> str:
    return ", ".join(f'"{k}", [{m}]' for k, m in pairs.items())


def date_range(a: str, b: str) -> str:
    """A filter table of dates between two ISO days (DAX)."""
    (y1, m1, d1), (y2, m2, d2) = (map(int, a.split("-")), map(int, b.split("-")))
    return f"FILTER(ALL('Date'[Date]), 'Date'[Date] >= DATE({y1},{m1},{d1}) && 'Date'[Date] <= DATE({y2},{m2},{d2}))"


SALES_DIMS = ("'Date'[Year], 'Date'[Month Number], 'Store'[Store Country], 'Customer'[Continent], "
              "'Customer'[Age Band], 'Customer'[Loyalty Member]")  # fmt: skip
# 2023 and 2024 are split at day 20 (part 1 = days 1–20): the April 20 cap and the 2024 QoQ need it
SPLIT_FROM, SPLIT_DAY = 2023, 20
PARTS = {
    1: f"FILTER(ALL('Date'[Date]), YEAR('Date'[Date]) < {SPLIT_FROM})",
    "1s": f"FILTER(ALL('Date'[Date]), YEAR('Date'[Date]) >= {SPLIT_FROM} && DAY('Date'[Date]) <= {SPLIT_DAY})",
    0: f"FILTER(ALL('Date'[Date]), YEAR('Date'[Date]) >= {SPLIT_FROM} && DAY('Date'[Date]) > {SPLIT_DAY})",
}
LOYALTY_PERIODS = {  # 2024 through the last sale, cut where the quarter comparisons need it; D = same dates of 2023
    "A": ("2024-01-01", "2024-01-20"),
    "B": ("2024-01-21", "2024-03-31"),
    "C": ("2024-04-01", "2024-04-20"),
    "D": ("2023-01-01", "2023-04-20"),
}


def queries() -> dict[str, str]:
    q = {}
    for tag, flt in PARTS.items():
        part = 0 if tag == 0 else 1
        q[f"sv_{tag}"] = (
            f"EVALUATE ADDCOLUMNS(SUMMARIZECOLUMNS({SALES_DIMS}, 'Product'[Category], {flt}, "
            f'"net", [Net Sales], "cost", SUM(Sales[Cost Amount USD]), "orders", [Orders]), "part", {part})'
        )
        q[f"so_{tag}"] = (
            f'EVALUATE ADDCOLUMNS(SUMMARIZECOLUMNS({SALES_DIMS}, {flt}, "orders", [Orders]), "part", {part})'
        )
    for p, (a, b) in LOYALTY_PERIODS.items():
        if p != "D":
            q[f"lv_{p}"] = (
                f"EVALUATE ADDCOLUMNS(SUMMARIZECOLUMNS('Date'[Month Number], 'Store'[Store Country], "
                f"'Customer'[Continent], 'Customer'[Age Band], 'Customer'[Country], 'Customer'[Loyalty Member], "
                f'{date_range(a, b)}, "net", [Net Sales]), "part", "{p}")'
            )
        q[f"lc_{p}"] = (
            f"EVALUATE ADDCOLUMNS(SUMMARIZECOLUMNS(Sales[Customer Key], 'Store'[Store Country], "
            f'\'Customer\'[Continent], \'Customer\'[Age Band], {date_range(a, b)}, "n", [Net Sales]), "part", "{p}")'
        )
    q["lm"] = (
        "EVALUATE CALCULATETABLE(SUMMARIZE(Customer, Customer[Customer Key], Customer[Continent], Customer[Age Band]), "
        "Customer[Loyalty Member] = TRUE(), Customer[Is Current] = TRUE())"
    )
    q["versions"] = "EVALUATE SUMMARIZECOLUMNS('Customer'[Change Source], \"v\", [Customer Versions])"
    q["rev"] = (
        'EVALUATE SELECTCOLUMNS(Reviews, "id", Reviews[Review ID], "date", Reviews[Review Date], '
        '"rating", Reviews[Rating], "language", Reviews[Language], "method", Reviews[Match Method], '
        '"pm", Reviews[Product Matched], "om", Reviews[Order Matched])'
    )
    q["asp"] = (
        "EVALUATE SELECTCOLUMNS('Review Aspects', \"id\", 'Review Aspects'[Review ID], \"aspect\", 'Review Aspects'[Aspect], "
        "\"sentiment\", 'Review Aspects'[Sentiment], \"score\", 'Review Aspects'[Sentiment Score], "
        '"category", RELATED(Product[Category]))'
    )
    q["bt"] = (
        "EVALUATE SELECTCOLUMNS('Forecast Backtest', \"region\", 'Forecast Backtest'[Region], \"category\", "
        "'Forecast Backtest'[Category], \"week\", 'Forecast Backtest'[Week], \"actual\", 'Forecast Backtest'[Actual Units], "
        "\"lgbm\", 'Forecast Backtest'[LightGBM], \"naive\", 'Forecast Backtest'[Seasonal Naive])"
    )
    q["fc"] = (
        "EVALUATE SELECTCOLUMNS('Demand Forecast', \"region\", 'Demand Forecast'[Region], \"category\", "
        "'Demand Forecast'[Category], \"week\", 'Demand Forecast'[Week], \"units\", 'Demand Forecast'[Forecast Units], "
        "\"naive\", 'Demand Forecast'[Seasonal Naive Units])"
    )
    q["meta"] = (
        'EVALUATE ROW("last_sale", MAXX(ALL(Sales), Sales[Order Date]), "last_review", '
        'MAXX(ALL(Reviews), Reviews[Review Date]), "holdout", [Holdout Label], "naive", [Naive Label], '
        '"period", [Review Period Label])'
    )
    q["years"] = "EVALUATE SUMMARIZECOLUMNS('Date'[Year], \"n\", [Net Sales])"
    q["ref_sales"] = f"EVALUATE SUMMARIZECOLUMNS('Date'[Year], {measures(SALES_KPI)})"
    q["ref_loyalty"] = f"EVALUATE CALCULATETABLE(ROW({measures(LOYALTY_KPI)}), TREATAS({{2024}}, 'Date'[Year]))"
    q["ref_reviews"] = f"EVALUATE ROW({measures(REVIEW_KPI)})"
    q["ref_forecast"] = f"EVALUATE ROW({measures(FORECAST_KPI)})"
    return q  # fmt: skip


def top_products_query(year: int) -> str:
    """Top 10 products of a year overall and within each category (the table follows year and category)."""
    metrics = '"net", [Net Sales], "units", [Units], "margin", [Gross Margin %]'
    overall = (
        f"ADDCOLUMNS(CALCULATETABLE(TOPN(10, ADDCOLUMNS(SUMMARIZE(Sales, 'Product'[Product], 'Product'[Category]), "
        f'{metrics}), [net], DESC), \'Date\'[Year] = {year}), "scope", "ALL")'
    )
    per_category = (
        f"SELECTCOLUMNS(GENERATE(VALUES('Product'[Category]), CALCULATETABLE(TOPN(10, ADDCOLUMNS("
        f"VALUES('Product'[Product]), {metrics}), [net], DESC), 'Date'[Year] = {year})), "
        f'"Product", \'Product\'[Product], "Category", \'Product\'[Category], "net", [net], '
        f'"units", [units], "margin", [margin], "scope", \'Product\'[Category])'
    )
    return f"EVALUATE UNION({overall}, {per_category})"


# ── data helpers (pure, unit-tested) ────────────────────────────────────────────────────────────────────────────


def run(query: str, attempts: int = 4) -> list[dict]:
    """DAX with a short retry: the API sometimes refuses a connection under a burst of queries."""
    from pbi import dax  # noqa: PLC0415 (needs the workspace environment; kept out of import for tests)

    for i in range(attempts):
        try:
            return clean(dax(query))
        except OSError:
            if i == attempts - 1:
                raise
            time.sleep(2 * (i + 1))
    raise AssertionError("unreachable")


def clean(rows: list[dict]) -> list[dict]:
    """'Date[Year]' and '[net]' become 'Year' and 'net'."""
    return [{k.split("[")[-1].rstrip("]"): v for k, v in r.items()} for r in rows]


def age_key(band: str) -> tuple[int, str]:
    """'18-24' < '25-39' < ... < '70+' < 'unknown', whatever dash the model uses."""
    head = band.replace("–", "-").split("-")[0].rstrip("+")
    return (int(head), band) if head.isdigit() else (10**6, band)


def encode(rows: list[dict], cols: list[str], text: set[str]) -> dict:
    """Columnar rows; text columns become indexes into a sorted dictionary (the engine decodes them)."""
    dicts = {c: sorted({str(r[c]) for r in rows}) for c in cols if c in text}
    index = {c: {v: i for i, v in enumerate(vs)} for c, vs in dicts.items()}
    out = [[index[c][str(r[c])] if c in index else r[c] for c in cols] for r in rows]
    return {"cols": cols, "dicts": dicts, "rows": out}


def week_start(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return (d - timedelta(days=d.weekday())).isoformat()


def close(a, b, tol: float = 1e-9) -> bool:
    if a is None or b is None:
        return a is b
    return math.isclose(a, b, rel_tol=tol, abs_tol=1e-9)


def unknown(v):
    return "Unknown" if v in (None, "") else v


# ── page shells ─────────────────────────────────────────────────────────────────────────────────────────────────


def chart(cid: str, height: int = 280) -> str:
    return f'<div class="echart" id="{cid}" style="height:{height}px"></div>'


def panel(title: str, sub: str, body: str, wide: bool = False) -> str:
    return f'<article class="panel{" wide" if wide else ""}"><h3>{escape(title)}</h3><p class="sub">{escape(sub)}</p>{body}</article>'


def header(name: str) -> str:
    spec = TITLES[name]
    return f"<header><h1>{escape(spec['title'])}</h1><p>{escape(spec['subtitle'])}</p></header>"


def ai_note(text: str) -> str:
    return f'<div class="ai"><b>AI in the pipeline</b><p>{text}</p></div>'


def page(name: str, body: str, ai: str = "", filters: bool = True) -> str:
    return (f'<section id="{name}" class="page">{header(name)}{ai_note(ai) if ai else ""}'
            f'{"<div class=filters></div>" if filters else ""}{body}</section>')  # fmt: skip


def kpis(*ids: str) -> str:
    return '<div class="kpis">' + "".join(f'<article class="kpi" id="{i}"></article>' for i in ids) + "</div>"


NOTE = ('<p class="note">YoY compares the same dates one year earlier. QoQ compares the quarter to date with the same '
        "days of the previous quarter. — = no comparison for this measure.</p>")  # fmt: skip


def sales_page() -> str:
    body = (
        kpis("k_net", "k_margin", "k_orders", "k_aov") + NOTE + '<div class="panels">'
        + panel("Monthly net sales · selected year vs prior year", "Prior year capped at the last sale date · click a month", chart("c_month", 300), wide=True)
        + panel("Net sales by category", "Click a category", chart("c_cat"))
        + panel("Net sales by store country", "Click a country", chart("c_country"))
        + panel("Net sales by customer continent", "Click a continent", chart("c_continent", 220))
        + panel("Net sales by age band", "Click an age band", chart("c_age", 220))
        + panel("Loyalty members vs other customers", "Membership on the order date · click to filter", chart("c_member", 150))
        + panel("Top products", "Top 10 of the selected year · follows the year and category filters", '<div id="b_top"></div>', wide=True)
        + "</div>"
    )  # fmt: skip
    return page("sales", body, "Every order line joins the customer, product and store versions valid on its order date "
                "(SCD Type 2 in dbt). The <b>loyalty member</b> filter uses the membership that "
                "<b>Snowflake Cortex entity resolution</b> attached to each customer, as of the order date.")  # fmt: skip


def loyalty_page() -> str:
    body = (
        kpis("k_share", "k_members", "k_msales", "k_cust") + NOTE + '<div class="panels">'
        + panel("Member share of net sales by month", "Membership on the order date", chart("c_lmonth", 260), wide=True)
        + panel("Customers who bought, by continent", "Distinct customers · click a continent", chart("c_cont", 220))
        + panel("Customers who bought, by age band", "Distinct customers · click an age band", chart("c_lage", 220))
        + panel("Member sales by customer country", "Click a country", chart("c_ccountry"))
        + panel("Customer versions by change source", "SCD Type 2 versions · not affected by filters", '<div id="b_versions"></div>')
        + "</div>"
    )  # fmt: skip
    return page("loyalty", body, "<b>Snowflake Cortex resolves each loyalty sign-up to a customer inside the pipeline</b>: "
                "embeddings and fuzzy keys find candidates and an LLM judges the ambiguous pairs (98.9% resolved, 0 wrong "
                "links on the labeled test months). People with no match become new golden customers, and enrollment is "
                "a tracked change in the customer history.")  # fmt: skip


def reviews_page() -> str:
    body = (
        kpis("k_rating", "k_neg", "k_reviews", "k_match") + NOTE + '<div class="panels">'
        + panel("Aspect mentions · positive vs negative", "Click an aspect", chart("c_aspect"))
        + panel("Net sentiment · aspect × language", "Average sentiment score of the mentions", '<div id="b_heat"></div>')
        + panel("Rating distribution", "Click a rating", chart("c_rating", 240))
        + panel("Negative mentions by product category", "Click a category", chart("c_negcat"))
        + panel("Review linkage method · how each review was tied to an order line", "Click a method", chart("c_method", 240), wide=True)
        + "</div>"
    )  # fmt: skip
    return page("reviews", body, "<b>An LLM (Snowflake Cortex AI_COMPLETE with a JSON schema) reads every review inside the "
                "pipeline</b>, in four languages: it extracts the aspects, their sentiment and the product and order "
                "hints. An aspect is kept only when its evidence is found in the review text; 99.4% aspect F1 against "
                "61.9% for Cortex AI_SENTIMENT.")  # fmt: skip


def forecast_page() -> str:
    body = (
        kpis("k_wape", "k_red", "k_naive", "k_units") + NOTE + '<div class="panels">'
        + panel("Holdout · actual units vs eight-week-ahead forecasts", "Weekly units, all filtered series", chart("c_bt", 300), wide=True)
        + panel("Forecast error by store region", "WAPE · click a region", chart("c_region", 240))
        + panel("Forecast error by category", "WAPE · click a category", chart("c_fcat", 300))
        + panel("Forecast units · next eight weeks", "Tooltip compares with the same weeks last year", chart("c_next", 240), wide=True)
        + "</div>"
    )  # fmt: skip
    return page("forecast", body, "<b>A LightGBM model in a Fabric notebook</b> forecasts weekly units eight weeks ahead for "
                "each store region × category, from the tables mirrored out of Snowflake; it is scored on a 26-week "
                "out-of-time holdout against a seasonal naive baseline.")  # fmt: skip


def guide_page(generated: str) -> str:
    steps = "".join(f'<div class="step"><small>{escape(k)}</small><b>{escape(t)}</b><span>{escape(x)}</span></div>'
                    for k, t, x in rb.GUIDE_STEPS)  # fmt: skip
    terms = [
        (
            "Filters and cross-filtering",
            "Each page has its own filters. Clicking a bar or a point filters the rest "
            "of the page, as in Power BI; the clicked chart keeps all its categories and highlights the selection. "
            "Click again to clear, Ctrl/⌘-click to select several. Year and category are single-select so that order "
            "counts stay exact. With a month filter, QoQ shows — because Power BI compares exact days there.",
        )
    ]
    for t, x in rb.GUIDE_TERMS:
        if t == "Data and scope":
            x = ("Contoso V2 order lines (SQLBI, MIT); loyalty sign-ups and reviews are synthetic with a known ground "
                 f"truth. This page is a snapshot of the Direct Lake model on {generated}; the Power BI report reads the "
                 "tables mirrored from Snowflake live.")  # fmt: skip
        terms.append((t, x))
    items = "".join(f"<details open><summary>{escape(t)}</summary><p>{escape(x)}</p></details>" for t, x in terms)
    body = (f'<div class="panels"><article class="panel wide"><h3>Solution at a glance</h3><div class="steps">{steps}</div></article>'
            '<article class="panel wide"><h3>Metric reference</h3>'
            '<input id="search" type="search" placeholder="Search definitions..." aria-label="Search definitions">'
            f'<div id="terms">{items}</div><p id="noterm" hidden>No definition matches.</p></article></div>')  # fmt: skip
    return page("guide", body, filters=False)


# ── Pipeline health (HTML only): read from Snowflake and the verification results, not from the semantic model ────

RESULTS = HERE.parents[1] / "docs" / "results"
HEALTH_TITLE = ("Pipeline health",
                "Loads, credits, recovery and schema rules · from Snowflake (load manifest, ACCOUNT_USAGE) and the "
                "verification runs, not from the Power BI model")  # fmt: skip
SCD_TABLES = ("DIM_CUSTOMER", "DIM_PRODUCT", "DIM_STORE", "FACT_SALES")


def fmt_int(n: float) -> str:
    return f"{round(n):,}"


def health_summary(h: dict, rec: dict, evo: dict) -> dict:
    """Everything the page shows, computed once here (pure, unit-tested)."""
    batches = [r for r in h["loads"] if r["batch"] != "seed"]
    files = sum(r["files"] for r in h["loads"])
    rows = sum(r["loaded"] for r in h["loads"])
    diffs = sum(r["differences"] for r in h["loads"]) + sum(r["not_ok"] for r in h["loads"])
    service = {
        "Warehouse compute": sum(c["compute"] for c in h["credits"]),
        "AI functions": sum(c["ai"] for c in h["credits"]),
        "Cloud services": sum(c["cloud_services"] for c in h["credits"]),
    }
    total = sum(service.values())

    def off(stage: str) -> int:
        """Rows on one side only, plus any row-count gap, across the CORE tables."""
        return sum(v["only_in_production"] + v["only_in_clone"] + abs(v["rows_production"] - v["rows_clone"])
                   for v in rec[stage].values())  # fmt: skip

    xs, sm = rec["bench"]["XSMALL"], rec["bench"]["SMALL"]
    billed = rec.get("billed_credits", {})
    idle = h["idle_days"]
    return {
        "kpis": [
            ("Files reconciled", fmt_int(files), f"{fmt_int(rows)} rows · {fmt_int(diffs)} differences"),
            ("Rows off after a crash", fmt_int(off("after_crash") + off("after_rerun")),
             f"dbt killed after {rec['crash']['models_finished']} models, then rerun"),
            ("Warehouse size", "X-Small", f"Small: {sm['seconds']} s vs {xs['seconds']} s, twice the credits/hour"),
            ("AI share of credits", f"{service['AI functions'] / total:.0%}",
             f"{service['AI functions']:.2f} of {total:.2f} credits billed"),
        ],  # fmt: skip
        "loads": {"days": [r["batch"] for r in batches], "rows": [r["loaded"] for r in batches],
                  "files": [r["files"] for r in batches], "diffs": [r["differences"] for r in batches]},  # fmt: skip
        "service": [[k, round(v, 3)] for k, v in sorted(service.items(), key=lambda kv: kv[1])],
        "first_day": h["credits"][0]["day"], "last_day": h["credits"][-1]["day"],
        "ai": [[r["function"], r["model"] or "—", fmt_int(r["tokens"]), f"{r['credits']:.3f}"] for r in h["ai"]],
        "idle": [[d["day"], fmt_int(d["mirror_queries"]), f"{d['mirror_cloud_services']:.3f}", f"{d['cloud_services']:.3f}"]
                 for d in idle],  # fmt: skip
        "idle_avg": sum(d["cloud_services"] for d in idle) / len(idle) if idle else 0.0,
        "recovery": [[t, fmt_int(rec["after_crash"][t]["rows_production"]),
                      fmt_int(rec["after_crash"][t]["only_in_production"] + rec["after_crash"][t]["only_in_clone"]),
                      fmt_int(rec["after_rerun"][t]["only_in_production"] + rec["after_rerun"][t]["only_in_clone"])]
                     for t in SCD_TABLES],  # fmt: skip
        "sizing": [["X-Small", f"{xs['seconds']} s", "1", f"{billed.get('RETAIL_BENCH_XSMALL', 0):.4f}",
                    "the crashed run and the rerun"],
                   ["Small", f"{sm['seconds']} s", "2", f"{billed.get('RETAIL_BENCH_SMALL', 0):.4f}", "one rebuild"]],  # fmt: skip
        "schema": [
            ["New column, not declared", "Load refused" if evo["drift"]["refused"] else "Loaded",
             f"{evo['drift']['rows_loaded']} rows loaded"],
            ["New column, declared", "Column added and audited",
             f"{evo['evolution']['rows_loaded_with_new_column']} rows; staging unchanged"
             if not evo["isolation"]["new_column_reached_staging"] else "reached staging"],
            ["Column retyped in a model", "Build stopped" if evo["breaking"]["retype"]["failed_on_contract"] else "Built",
             "enforced contract"],
            ["Column dropped from a model", "Build stopped" if evo["breaking"]["drop"]["failed_on_contract"] else "Built",
             "enforced contract"],
        ],  # fmt: skip
        "dbt": [[r["day"], r["warehouse"], fmt_int(r["queries"]), fmt_int(r["failed"]), f"{r['seconds']:,.0f} s"]
                for r in h["dbt"]],  # fmt: skip
    }


def table(head: list[str], rows: list[list[str]], text: tuple[int, ...] = (), wrap: bool = False) -> str:
    """Numbers align right; the columns in `text` align left."""

    def cls(i: int) -> str:
        return ' class="t"' if i in text else ""

    th = "".join(f"<th{cls(i)}>{escape(x)}</th>" for i, x in enumerate(head))
    tr = "".join("<tr>" + "".join(f"<td{cls(i)}>{escape(str(x))}</td>" for i, x in enumerate(r)) + "</tr>"
                 for r in rows)  # fmt: skip
    return (f'<div class="tablewrap"><table{" class=wrap" if wrap else ""}><thead><tr>{th}</tr></thead>'
            f"<tbody>{tr}</tbody></table></div>")


def health_page(s: dict) -> str:
    cards = "".join(f'<article class="kpi"><div class="kcard primary"><div class="kname">{escape(n)}</div>'
                    f'<div class="kval">{escape(v)}</div><div class="kctx">{escape(c)}</div></div></article>'
                    for n, v, c in s["kpis"])  # fmt: skip
    body = (
        f'<div class="kpis">{cards}</div><p class="note">Every number on this page is read from Snowflake or from a '
        "verification run on a zero-copy clone; production was never touched by the tests.</p>"
        '<div class="panels">'
        + panel("Rows loaded per daily batch", f"Manifest vs RAW · {len(s['loads']['days'])} batches · every batch "
                "matched its manifest", chart("h_loads", 260), wide=True)
        + panel("Credits billed by service", f"Snowflake METERING_DAILY_HISTORY · {s['first_day']} to {s['last_day']}",
                chart("h_service", 200))
        + panel("AI credits by function and model", "OPS.AI_CREDITS_DAILY · the dbt guard sums these before each run",
                table(["Function", "Model", "Tokens", "Credits"], s["ai"], text=(1,)))
        + panel("Idle days · what Fabric mirroring costs",
                f"No warehouse ran, yet about {s['idle_avg']:.2f} credits a day were billed: the mirroring user polls "
                "Snowflake every 22 seconds, and cloud services are only free up to 10% of the day's compute",
                table(["Day", "Mirror queries", "Mirror cloud services", "Billed that day"], s["idle"]))
        + panel("Crash recovery · CORE on a clone vs production",
                "dbt killed with SIGKILL mid-build, then rerun · rows on one side only",
                table(["Table", "Rows", "Off after crash", "Off after rerun"], s["recovery"]))
        + panel("Right-sizing · the CORE full rebuild",
                "Same build on two warehouse sizes · billed credits from WAREHOUSE_METERING_HISTORY",
                table(["Size", "Rebuild time", "Credits/hour", "Billed", "Billed for"], s["sizing"], text=(4,)))
        + panel("Schema changes · what the pipeline does",
                "Tested on a clone with a new reviews batch and edited copies of the dbt project",
                table(["Change", "Result", "Detail"], s["schema"], text=(1, 2), wrap=True))
        + panel("dbt queries in Snowflake", "QUERY_HISTORY with query tag retail_lakehouse_dbt · failures were "
                "compile errors while developing", table(["Day", "Warehouse", "Queries", "Failed", "Elapsed"], s["dbt"], text=(1,)),
                wide=True)
        + "</div>"
    )  # fmt: skip
    t, sub = HEALTH_TITLE
    return f'<section id="health" class="page"><header><h1>{escape(t)}</h1><p>{escape(sub)}</p></header>{body}</section>'


HEALTH_JS = """const HEALTH_CHARTS={};
function renderHealth(){const css=n=>getComputedStyle(document.body).getPropertyValue("--"+n).trim();
const ink=css("ink"),muted=css("muted"),line=css("line"),blue=css("blue"),panel=css("panel");
const tip={trigger:"axis",backgroundColor:panel,borderColor:line,textStyle:{color:ink,fontSize:12},axisPointer:{type:"shadow"}};
const ax={axisLine:{lineStyle:{color:line}},axisLabel:{color:muted,fontSize:11},splitLine:{lineStyle:{color:line}}};
const mk=(id,opt)=>{const el=document.getElementById(id);if(HEALTH_CHARTS[id])HEALTH_CHARTS[id].dispose();
HEALTH_CHARTS[id]=echarts.init(el,null,{renderer:"svg"});HEALTH_CHARTS[id].setOption(opt)};
const L=HEALTH.loads;
mk("h_loads",{animation:false,grid:{left:56,right:12,top:12,bottom:28},tooltip:{...tip,formatter:p=>{const i=p[0].dataIndex;
return `<b>Batch ${L.days[i]}</b><br>${L.rows[i].toLocaleString("en-US")} rows in ${L.files[i]} files<br>${L.diffs[i]} differences`}},
xAxis:{type:"category",data:L.days,...ax,splitLine:{show:false},axisLabel:{color:muted,fontSize:11,formatter:v=>v.slice(5)}},
yAxis:{type:"value",...ax},series:[{type:"bar",data:L.rows,itemStyle:{color:blue,borderRadius:[3,3,0,0]},barCategoryGap:"20%"}]});
const S=HEALTH.service;
mk("h_service",{animation:false,grid:{left:130,right:56,top:6,bottom:6},tooltip:{...tip,formatter:p=>`<b>${p[0].name}</b><br>${p[0].value.toFixed(3)} credits`},
xAxis:{type:"value",show:false},yAxis:{type:"category",data:S.map(x=>x[0]),...ax,axisLine:{show:false},axisTick:{show:false},axisLabel:{color:ink,fontSize:12}},
series:[{type:"bar",data:S.map(x=>x[1]),barWidth:18,itemStyle:{color:blue,borderRadius:[0,4,4,0]},
label:{show:true,position:"right",color:ink,fontSize:12,formatter:p=>p.value.toFixed(2)}}]})}
addEventListener("resize",()=>Object.values(HEALTH_CHARTS).forEach(c=>c.resize()));"""


def css_vars(p: dict) -> str:
    bg, side, panel_, line = p["surfaces"]
    ink, muted, track = p["inks"]
    blue, gray, red, good, bad = p["data"]
    return (f"--bg:{bg};--side:{side};--panel:{panel_};--line:{line};--ink:{ink};--muted:{muted};--track:{track};"
            f"--blue:{blue};--gray:{gray};--red:{red};--good:{good};--bad:{bad};--actual:{p['actual']};"
            f"--accent-bg:{p['accent_bg']};--accent-fg:{p['accent_fg']};--logo-bg:{p['logo_bg']};--logo-fg:{p['logo_fg']};"
            # names the engine uses
            f"--accent:{blue};--mutedbar:{gray};--text:{ink};--surface:{panel_};--border:{line}")  # fmt: skip


CSS = """*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 'Segoe UI',Inter,-apple-system,'Helvetica Neue',Arial,sans-serif;font-variant-numeric:tabular-nums}
aside{position:fixed;inset:0 auto 0 0;width:220px;background:var(--side);border-right:1px solid var(--line);padding:22px 14px;display:flex;flex-direction:column;z-index:5}
.brand{display:flex;gap:11px;align-items:center;font-weight:700;font-size:15px;margin:0 6px 30px}
.brand .logo{background:var(--logo-bg);color:var(--logo-fg);border-radius:9px;padding:8px;font-size:12px}.brand small{display:block;font-size:11px;font-weight:400;color:var(--muted)}
.navlabel{font-size:10px;letter-spacing:1.6px;color:var(--muted);font-weight:700;margin:14px 8px 6px}
nav button{display:flex;align-items:center;gap:10px;width:100%;font:inherit;font-size:13px;color:var(--muted);background:none;border:0;border-radius:7px;padding:9px 10px;cursor:pointer;text-align:left}
nav button:hover{color:var(--ink)}nav button.active{background:var(--accent-bg);color:var(--accent-fg)}nav svg{width:17px;height:17px;flex:none}
.foot{margin-top:auto;border-top:1px solid var(--line);padding:12px 6px 0;font-size:11.5px}.foot small{display:block;color:var(--muted)}
main{margin-left:220px;min-width:0}
.top{height:56px;display:flex;align-items:center;justify-content:space-between;padding:0 28px;background:var(--side);border-bottom:1px solid var(--line);color:var(--muted);font-size:13px}.top b{color:var(--ink)}
.badge{border:1px solid var(--line);border-radius:5px;padding:3px 8px;font-size:10px;letter-spacing:1.4px;font-weight:700;color:var(--ink);margin-right:10px}
#theme{font:inherit;font-size:12.5px;color:var(--muted);background:none;border:1px solid var(--line);border-radius:7px;padding:6px 11px;cursor:pointer}
.content{padding:22px 28px 40px;max-width:1480px}
header{margin-bottom:14px}h1{font-size:27px;letter-spacing:-.8px;margin:0 0 4px}header p{margin:0;color:var(--muted);font-size:12.5px}
.ai{border:1px solid var(--line);border-left:3px solid var(--blue);background:var(--panel);border-radius:10px;padding:10px 14px;margin-bottom:12px}
.ai>b{display:block;font-size:10px;letter-spacing:1.8px;text-transform:uppercase;color:var(--blue);margin-bottom:3px}.ai p{margin:0;color:var(--ink);font-size:13px}.ai p b{color:var(--blue);font-weight:650}
.filters{position:sticky;top:0;z-index:4;background:var(--bg);padding:10px 0 8px;margin-bottom:12px;border-bottom:1px solid var(--line)}
.controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.fl{position:relative;font-size:13px}.ddb{display:flex;gap:8px;align-items:center;font:inherit;font-size:12.5px;background:var(--panel);color:var(--ink);border:1px solid var(--line);border-radius:7px;padding:6px 10px;cursor:pointer}
.ddb span{color:var(--muted)}.ddb b{font-weight:600}
.ddp{display:none;position:absolute;top:calc(100% + 4px);left:0;min-width:210px;max-height:320px;overflow:auto;background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:6px;box-shadow:0 12px 32px rgba(0,0,0,.25);z-index:6}
.ddp.open{display:block}.opt{display:flex;gap:8px;align-items:center;width:100%;padding:6px 8px;border-radius:5px;cursor:pointer;color:var(--ink);font:inherit;font-size:13px;background:none;border:0;text-align:left}
.opt:hover{background:var(--bg)}.opt.all{color:var(--blue);font-weight:600}.opt input{accent-color:var(--blue)}
.range{display:flex;gap:6px;align-items:center;background:var(--panel);border:1px solid var(--line);border-radius:7px;padding:4px 8px}.range span{color:var(--muted)}.range i{color:var(--muted);font-style:normal}
.range input{font:inherit;font-size:12.5px;color:var(--ink);background:transparent;border:0}
.reset{font:inherit;font-size:12.5px;color:var(--muted);background:none;border:1px dashed var(--line);border-radius:7px;padding:6px 10px;cursor:pointer;margin-left:auto}.reset:hover{color:var(--ink)}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;min-height:24px;align-items:center}.hint{font-size:12px;color:var(--muted)}
.chip{display:inline-flex;gap:6px;align-items:center;font-size:12px;background:color-mix(in srgb,var(--blue) 14%,transparent);color:var(--ink);border:1px solid color-mix(in srgb,var(--blue) 45%,transparent);border-radius:999px;padding:3px 4px 3px 10px}
.chip button{font:inherit;font-size:11px;color:var(--muted);background:none;border:0;cursor:pointer;padding:0 5px}.chip button:hover{color:var(--ink)}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}
.kpi,.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;min-width:0}
.kpi{padding:0}.kcard{padding:14px 16px;text-align:center;border-radius:10px;height:100%}.kcard.primary{border-top:2px solid var(--blue)}
.kname{font-weight:600;font-size:13px}.kval{font-size:clamp(26px,2.6vw,34px);font-weight:600;letter-spacing:-.5px;margin:4px 0 0}
.kctx{color:var(--muted);font-size:11.5px;min-height:18px}
.spark{width:100%;height:46px;margin:10px 0 6px;display:block}
.nospark{margin:22px 0 14px;border-bottom:1px dashed var(--line);padding-bottom:6px;font-size:11px;color:var(--muted);text-align:left}
.cmps{border-top:1px solid var(--line);padding-top:6px}.cmp{display:flex;justify-content:space-between;gap:8px;font-size:11.5px;color:var(--muted);padding:2px 0;text-align:left}
.cmp b{font-weight:600;white-space:nowrap}.good{color:var(--good)}.bad{color:var(--bad)}.flat{color:var(--muted)}
.note{color:var(--muted);font-size:11px;margin:10px 0 16px}
.panels{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.panel{padding:15px 18px}.panel.wide{grid-column:1/-1}
h3{font-size:14px;font-weight:600;margin:0 0 2px}.sub{margin:0;color:var(--muted);font-size:12px}.echart{width:100%;margin-top:8px}
.tablewrap{overflow:auto;margin-top:10px}table{border-collapse:collapse;width:100%;font-size:12.5px;white-space:nowrap}
th,td{padding:8px 10px;text-align:right;border-bottom:1px solid var(--line)}th{color:var(--muted);font-weight:600;font-size:11.5px}
th:first-child,td:first-child{text-align:left}td.bar{position:relative}
td.bar i{position:absolute;right:10px;top:7px;bottom:7px;background:var(--blue);opacity:.35;border-radius:2px}td.bar span{position:relative}
.heat td,.heat th{text-align:center}.heat td:first-child,.heat th:first-child{text-align:left}
.hc{background:color-mix(in srgb,var(--blue) calc(var(--a)*100%),transparent)}
.steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
.step{border:1px solid var(--line);border-radius:8px;padding:12px 14px;display:grid;gap:3px}
.step small{font-size:10px;letter-spacing:1px;color:var(--blue);font-weight:700}.step b{font-size:13.5px}.step span{color:var(--muted);font-size:12.5px}
#search{width:100%;margin:4px 0 6px;padding:10px 12px;border:1px solid var(--line);border-radius:7px;background:var(--bg);color:var(--ink);font:inherit}
details{border-bottom:1px solid var(--line);padding:12px 0}details p{margin:6px 0 0;color:var(--muted);font-size:13px}
summary{cursor:pointer;font-weight:600}summary::marker{color:var(--blue)}
.page[hidden]{display:none}\nth.t,td.t{text-align:left}table.wrap{white-space:normal}table.wrap td{vertical-align:top}
@media(max-width:1100px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:800px){aside{position:static;width:auto}nav{display:flex;overflow:auto}nav button{white-space:nowrap}.navlabel,.foot{display:none}main{margin:0}.panels,.steps{grid-template-columns:1fr}.reset{margin-left:0}}
@media(max-width:520px){.kpis{grid-template-columns:1fr}.content{padding:16px}}"""

BOOT = """const SPEC=makeSpec(DATA,ReportEngine.core);const app=ReportEngine.mount(DATA,SPEC);
const btn=[...document.querySelectorAll("[data-page]")];
function show(id){document.querySelectorAll(".page").forEach(p=>p.hidden=p.id!==id);
btn.forEach(b=>b.classList.toggle("active",b.dataset.page===id));
const c=document.querySelector("#crumb");const b=btn.find(b=>b.dataset.page===id);
c.innerHTML=(id==="guide"?"Knowledge":id==="health"?"Operations":"Analytics")+" / <b>"+b.textContent.trim()+"</b>";if(SPEC.pages[id])app.show(id);if(id==="health")renderHealth();scrollTo(0,0)}
btn.forEach(b=>b.onclick=()=>show(b.dataset.page));
const q=new URLSearchParams(location.search);const t=document.querySelector("#theme");
function label(){t.textContent=document.body.classList.contains("light")?"☾  Dark mode":"☼  Light mode"}
if(q.get("theme")==="light")document.body.classList.add("light");label();
t.onclick=()=>{document.body.classList.toggle("light");label();app.renderAll();if(!document.querySelector("#health").hidden)renderHealth()};
show(q.get("page")||"sales");
const s=document.querySelector("#search");
s.oninput=()=>{const v=s.value.trim().toLowerCase();let n=0;
document.querySelectorAll("#terms details").forEach(e=>{const h=e.textContent.toLowerCase().includes(v);e.hidden=!h;n+=h});
document.querySelector("#noterm").hidden=n>0};"""

CHECK = """const {core}=require(process.argv[2]);const {makeSpec}=require(process.argv[3]);
const DATA=JSON.parse(require("fs").readFileSync(process.argv[4],"utf8"));const variants=JSON.parse(process.argv[5]);
const SPEC=makeSpec(DATA,core);const out={};
for(const v of variants){const page=SPEC.pages[v.page];const st=core.defaults(page);
for(const [k,vals] of Object.entries(v.filters||{}))st[k]=new Set(vals);
for(const kp of page.kpis||[])out[`${v.name}.${kp.id}`]=kp.compute(core.getter(DATA,page,st,kp),core).raw}
process.stdout.write(JSON.stringify(out));"""

VARIANTS = [
    {"name": "sales2023", "page": "sales"},
    {"name": "sales2024", "page": "sales", "filters": {"year": [2024]}},
    {"name": "loyalty", "page": "loyalty"},
    {"name": "reviews", "page": "reviews"},
    {"name": "forecast", "page": "forecast"},
]


def default_view(data: dict) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        data_path, check = Path(tmp) / "data.json", Path(tmp) / "check.js"
        data_path.write_text(json.dumps(data))
        check.write_text(CHECK)
        out = subprocess.run(["node", str(check), str(ENGINE), str(SPEC), str(data_path), json.dumps(VARIANTS)],
                             capture_output=True, text=True, check=True).stdout  # fmt: skip
    return json.loads(out)


def expected_view(ref: dict) -> dict:
    s = {r["Year"]: r for r in ref["ref_sales"]}
    sales = lambda r: {  # noqa: E731
        "k_net": {"value": r["net"], "yoy": r["net_y"], "qoq": r["net_q"]},
        "k_margin": {"value": r["margin"], "yoy": r["margin_y"], "qoq": r["margin_q"]},
        "k_orders": {"value": r["orders"], "yoy": r["orders_y"], "qoq": r["orders_q"]},
        "k_aov": {"value": r["aov"], "yoy": r["aov_y"], "qoq": r["aov_q"]},
    }
    lo, rv, fc = ref["ref_loyalty"][0], ref["ref_reviews"][0], ref["ref_forecast"][0]
    views = {
        "sales2023": sales(s[DEFAULT_YEAR]),
        "sales2024": sales(s[2024]),
        "loyalty": {"k_share": {"value": lo["share"], "qoq": lo["share_q"]}, "k_members": {"value": lo["members"], "fresh": lo["fresh"]},
                    "k_msales": {"value": lo["msales"], "qoq": lo["msales_q"]},
                    "k_cust": {"value": lo["cust"], "yoy": lo["cust_y"], "qoq": lo["cust_q"]}},
        "reviews": {"k_rating": {"value": rv["rating"], "qoq": rv["rating_q"]}, "k_neg": {"value": rv["neg"], "qoq": rv["neg_q"]},
                    "k_reviews": {"value": rv["reviews"], "qoq": rv["reviews_q"]}, "k_match": {"value": rv["match"], "qoq": rv["match_q"]}},
        "forecast": {"k_wape": {"value": fc["wape"]}, "k_red": {"value": fc["reduction"]}, "k_naive": {"value": fc["naive"]},
                     "k_units": {"value": fc["units"], "yoy": fc["units_y"]}},
    }  # fmt: skip
    return {f"{v}.{k}": vals for v, kp in views.items() for k, vals in kp.items()}


def mismatches(actual: dict, expected: dict) -> list[str]:
    return [f"{kpi}.{key}: page {actual.get(kpi, {}).get(key)} vs model {v}"
            for kpi, vals in expected.items() for key, v in vals.items()
            if not close(actual.get(kpi, {}).get(key), v)]  # fmt: skip


def build_data(raw: dict, tops: list[dict]) -> dict:
    sv, so = [], []
    for tag in PARTS:
        sv += raw[f"sv_{tag}"]
        so += raw[f"so_{tag}"]
    lv = [r for p in "ABC" for r in raw[f"lv_{p}"]]
    lc = [r for p in "ABCD" for r in raw[f"lc_{p}"]]
    cust_ids = {k: i for i, k in enumerate(sorted({r["Customer Key"] for r in lc}))}
    rev = {r["id"]: r for r in raw["rev"]}
    ages = sorted({unknown(r["Age Band"]) for r in sv + lc + raw["lm"]}, key=age_key)
    sales_row = lambda r: {"year": r["Year"], "month": r["Month Number"], "part": r["part"], "country": unknown(r["Store Country"]),  # noqa: E731
                           "continent": unknown(r["Continent"]), "age": unknown(r["Age Band"]), "member": int(bool(r["Loyalty Member"]))}  # fmt: skip
    ds = {
        "sv": encode([sales_row(r) | {"category": unknown(r["Category"]), "net": r["net"] or 0,
                                       "cost": r["cost"] or 0, "orders": r["orders"] or 0} for r in sv],
                     ["year", "month", "part", "country", "category", "continent", "age", "member", "net", "cost", "orders"],
                     {"country", "category", "continent", "age"}),
        "so": encode([sales_row(r) | {"orders": r["orders"] or 0} for r in so],
                     ["year", "month", "part", "country", "continent", "age", "member", "orders"], {"country", "continent", "age"}),
        "tp": encode([{"year": t["year"], "scope": t["scope"], "product": t["Product"], "category": t["Category"],
                       "net": t["net"], "units": t["units"], "margin": t["margin"]} for t in tops if t["net"]],
                     ["year", "scope", "product", "category", "net", "units", "margin"], {"scope", "category"}),
        "lv": encode([{"part": r["part"], "month": r["Month Number"], "country": unknown(r["Store Country"]),
                       "continent": unknown(r["Continent"]), "age": unknown(r["Age Band"]), "ccountry": unknown(r["Country"]),
                       "member": int(bool(r["Loyalty Member"])), "net": r["net"] or 0} for r in lv],
                     ["part", "month", "country", "continent", "age", "ccountry", "member", "net"],
                     {"part", "country", "continent", "age", "ccountry"}),
        "lc": encode([{"cust": cust_ids[r["Customer Key"]], "part": r["part"], "country": unknown(r["Store Country"]),
                       "continent": unknown(r["Continent"]), "age": unknown(r["Age Band"])} for r in lc],
                     ["cust", "part", "country", "continent", "age"], {"part", "country", "continent", "age"}),
        "lm": encode([{"is_new": int(r["Customer Key"] >= 100_000_000), "continent": unknown(r["Continent"]),
                       "age": unknown(r["Age Band"])} for r in raw["lm"]], ["is_new", "continent", "age"], {"continent", "age"}),
        "rev": encode([{"date": r["date"][:10], "week": week_start(r["date"]), "month": int(r["date"][5:7]), "rating": r["rating"],
                        "language": r["language"], "method": r["method"], "pm": int(bool(r["pm"])), "om": int(bool(r["om"]))}
                       for r in raw["rev"]], ["date", "week", "month", "rating", "language", "method", "pm", "om"],
                      {"date", "week", "language", "method"}),
        "asp": encode([{"date": rev[a["id"]]["date"][:10], "week": week_start(rev[a["id"]]["date"]), "month": int(rev[a["id"]]["date"][5:7]),
                        "rating": rev[a["id"]]["rating"], "language": rev[a["id"]]["language"], "method": rev[a["id"]]["method"],
                        "aspect": a["aspect"], "sentiment": a["sentiment"], "score": a["score"], "category": unknown(a["category"])}
                       for a in raw["asp"]],
                      ["date", "week", "month", "rating", "language", "method", "aspect", "sentiment", "score", "category"],
                      {"date", "week", "language", "method", "aspect", "sentiment", "category"}),
        "bt": encode([{"region": r["region"], "category": r["category"], "week": r["week"][:10], "actual": r["actual"],
                       "lgbm": r["lgbm"], "naive": r["naive"]} for r in raw["bt"]],
                     ["region", "category", "week", "actual", "lgbm", "naive"], {"region", "category", "week"}),
        "fc": encode([{"region": r["region"], "category": r["category"], "week": r["week"][:10], "units": r["units"],
                       "naive": r["naive"]} for r in raw["fc"]], ["region", "category", "week", "units", "naive"],
                     {"region", "category", "week"}),
    }  # fmt: skip
    meta = raw["meta"][0]
    versions = sorted((r for r in raw["versions"] if r["Change Source"]), key=lambda r: -r["v"])
    return {
        "datasets": ds,
        "static": {
            "years": sorted(r["Year"] for r in raw["years"] if r["Year"] and r["n"]),
            "default_year": DEFAULT_YEAR,
            "age_bands": ages,
            "last_sale": meta["last_sale"][:10],
            "last_review": meta["last_review"][:10],
            "review_months": sorted({int(r["date"][5:7]) for r in raw["rev"]}),
            "review_period": meta["period"],
            "holdout_label": meta["holdout"],
            "naive_label": meta["naive"],
            "forecast_window": raw["ref_forecast"][0]["window"],
            "versions_html": ('<div class="tablewrap"><table><thead><tr><th>Change source</th><th>Customer versions</th></tr></thead><tbody>'
                              + "".join(f"<tr><td>{escape(r['Change Source'])}</td><td>{r['v']:,}</td></tr>" for r in versions)
                              + "</tbody></table></div>"),
        },
    }  # fmt: skip


def render(data: dict, generated: str, health: dict) -> str:
    icons = rb.ICONS | {"pulse": '<path d="M3 12h4l3-8 4 16 3-8h4"/>'}

    def nav_button(name, label, icon):
        return (f'<button data-page="{name}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" '
                f'stroke-linecap="round" stroke-linejoin="round">{icons[icon]}</svg><span>{escape(label)}</span></button>')  # fmt: skip

    analytics = "".join(nav_button(*n) for n in rb.NAV[: rb.ANALYTICS_PAGES])
    knowledge = "".join(nav_button(*n) for n in rb.NAV[rb.ANALYTICS_PAGES :])
    operations = nav_button("health", HEALTH_TITLE[0], "pulse")  # HTML only: the Power BI report has no such page
    styles = f":root{{{css_vars(rb.PALETTES['dark'])}}}body.light{{{css_vars(rb.PALETTES['light'])}}}{CSS}"
    payload = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Retail AI Lakehouse | Analytics workspace</title><style>{styles}</style></head><body>"
        '<aside><div class="brand"><span class="logo">RA</span><span>Retail AI<small>Lakehouse analytics</small></span></div>'
        f'<div class="navlabel">ANALYTICS</div><nav>{analytics}</nav><div class="navlabel">OPERATIONS</div><nav>{operations}</nav>'
        f'<div class="navlabel">KNOWLEDGE</div><nav>{knowledge}</nav>'
        '<div class="foot">Snowflake · Microsoft Fabric<small>Power BI · Direct Lake</small></div></aside>'
        f'<main><div class="top"><span><span class="badge">REPORT SNAPSHOT</span><span id="crumb"></span> · {generated}</span>'
        '<button id="theme"></button></div><div class="content">'
        f"{sales_page()}{loyalty_page()}{reviews_page()}{forecast_page()}{health_page(health)}{guide_page(generated)}</div></main>"
        f"<script>{ECHARTS.read_text()}</script><script>{ENGINE.read_text()}</script><script>{SPEC.read_text()}</script>"
        f"<script>const DATA={payload};const HEALTH={json.dumps(health, separators=(',', ':'))};</script>"
        f"<script>{HEALTH_JS}</script><script>{BOOT}</script></body></html>\n"
    )  # fmt: skip


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--out", type=Path, default=OUT)
    a.add_argument("--cache", type=Path, help="reuse (or write) the raw query results here, to iterate on the layout")
    args = a.parse_args()
    if args.cache and args.cache.exists():
        raw, tops = json.loads(args.cache.read_text()).values()
    else:
        raw = {name: run(q) for name, q in queries().items()}
        years = sorted(r["Year"] for r in raw["years"] if r["Year"] and r["n"])
        tops = [r | {"year": y} for y in years for r in run(top_products_query(y))]
        if args.cache:
            args.cache.write_text(json.dumps({"raw": raw, "tops": tops}))
    data = build_data(raw, tops)
    bad = mismatches(default_view(data), expected_view(raw))
    if bad:
        raise SystemExit("the page does not reproduce the model:\n  " + "\n  ".join(bad))
    generated = datetime.now(UTC).strftime("%b %d, %Y").replace(" 0", " ")
    health = health_summary(*(json.loads((RESULTS / f).read_text())
                              for f in ("pipeline_health.json", "recovery.json", "schema_evolution.json")))
    args.out.write_text(render(data, generated, health))
    n = len(expected_view(raw))
    print(f"wrote {args.out} ({args.out.stat().st_size / 1e6:.1f} MB); {n} KPIs in 5 views reproduce the model")


if __name__ == "__main__":
    main()
