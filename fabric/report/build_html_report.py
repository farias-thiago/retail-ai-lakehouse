"""Render a static, self-contained HTML snapshot of the Power BI report "Retail Lakehouse".

Every number comes from the semantic model itself (DAX executeQueries on the Direct Lake model), so the page shows
exactly the report's measures. The layout, palettes, page titles and the guide text are imported from
report_builder.py, the same declaration that builds the Power BI report.

    python fabric/report/build_html_report.py          # needs FABRIC_TENANT and the personal az login
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, datetime
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import report_builder as rb  # noqa: E402

OUT = HERE / "retail-ai-lakehouse.html"
DEFAULT_YEAR = 2023
LOYALTY_YEAR = 2024
SPEC = {p["name"]: p for p in rb.PAGES}

# ── queries ─────────────────────────────────────────────────────────────────────────────────────────────────────

SALES_KPI = [
    ("net", "Net Sales"),
    ("margin", "Gross Margin %"),
    ("orders", "Orders"),
    ("aov", "Avg Order Value"),
    ("label", "Year Label"),
    ("net_yt", "Net Sales YoY Text"),
    ("net_y", "Net Sales YoY %"),
    ("net_qt", "Net Sales QoQ Text"),
    ("net_q", "Net Sales QoQ %"),
    ("margin_yt", "Margin YoY Text"),
    ("margin_y", "Margin YoY Pts"),
    ("margin_qt", "Margin QoQ Text"),
    ("margin_q", "Margin QoQ Pts"),
    ("orders_yt", "Orders YoY Text"),
    ("orders_y", "Orders YoY %"),
    ("orders_qt", "Orders QoQ Text"),
    ("orders_q", "Orders QoQ %"),
    ("aov_yt", "AOV YoY Text"),
    ("aov_y", "AOV YoY %"),
    ("aov_qt", "AOV QoQ Text"),
    ("aov_q", "AOV QoQ %"),
]
LOYALTY_KPI = [
    ("share", "Loyalty Member Sales %"),
    ("share_label", "Member Share Label"),
    ("share_qt", "Member Share QoQ Text"),
    ("share_q", "Member Share QoQ Pts"),
    ("members", "Loyalty Members"),
    ("members_label", "Members Label"),
    ("msales", "Member Net Sales"),
    ("msales_label", "Member Net Sales Label"),
    ("msales_qt", "Member Sales QoQ Text"),
    ("msales_q", "Member Sales QoQ %"),
    ("cust", "Customers"),
    ("cust_label", "Year Label"),
    ("cust_yt", "Customers YoY Text"),
    ("cust_y", "Customers YoY %"),
    ("cust_qt", "Customers QoQ Text"),
    ("cust_q", "Customers QoQ %"),
]
REVIEW_KPI = [
    ("rating", "Avg Rating"),
    ("rating_label", "Rating Label"),
    ("rating_qt", "Rating QoQ Text"),
    ("rating_q", "Rating QoQ %"),
    ("neg", "Negative Share"),
    ("neg_label", "Sentiment Label"),
    ("neg_qt", "Negative Share QoQ Text"),
    ("neg_q", "Negative Share QoQ Pts"),
    ("reviews", "Review Count"),
    ("reviews_label", "Review Period Label"),
    ("reviews_qt", "Reviews QoQ Text"),
    ("reviews_q", "Reviews QoQ %"),
    ("match", "Product Match %"),
    ("match_label", "Match Label"),
    ("match_qt", "Match QoQ Text"),
    ("match_q", "Match QoQ Pts"),
]
FORECAST_KPI = [
    ("wape", "WAPE LightGBM"),
    ("wape_label", "Holdout Label"),
    ("reduction", "Error Reduction Pts"),
    ("reduction_label", "Error Reduction Label"),
    ("naive", "WAPE Seasonal Naive"),
    ("naive_label", "Naive Label"),
    ("units", "Forecast Units Next 8 Weeks"),
    ("units_label", "Forecast Window Label"),
    ("units_yt", "Forecast YoY Text"),
    ("units_y", "Forecast YoY %"),
]
Y24 = f"TREATAS({{{LOYALTY_YEAR}}}, 'Date'[Year])"


def measures(pairs: list[tuple[str, str]]) -> str:
    return ", ".join(f'"{k}", [{m}]' for k, m in pairs)


def queries() -> dict[str, str]:
    return {
        "sales_kpi": f"EVALUATE SUMMARIZECOLUMNS('Date'[Year], {measures(SALES_KPI)})",
        "sales_week": "EVALUATE SUMMARIZECOLUMNS('Date'[Year], 'Date'[Week Start], \"net\", [Net Sales], "
        '"margin", [Gross Margin %], "orders", [Orders], "aov", [Avg Order Value])',
        "sales_month": "EVALUATE SUMMARIZECOLUMNS('Date'[Year], 'Date'[Month Number], 'Date'[Month], "
        '"net", [Net Sales], "py", [Net Sales PY])',
        "sales_cat": "EVALUATE SUMMARIZECOLUMNS('Date'[Year], 'Product'[Category], \"net\", [Net Sales])",
        "sales_country": "EVALUATE SUMMARIZECOLUMNS('Date'[Year], 'Store'[Store Country], \"net\", [Net Sales])",
        "sales_top": "EVALUATE GENERATE(FILTER(VALUES('Date'[Year]), NOT ISBLANK([Net Sales])), "
        "CALCULATETABLE(TOPN(8, ADDCOLUMNS(SUMMARIZE(Sales, 'Product'[Product], 'Product'[Category]), "
        '"net", [Net Sales], "units", [Units], "margin", [Gross Margin %]), [net], DESC)))',
        "loyalty_kpi": f"EVALUATE CALCULATETABLE(ROW({measures(LOYALTY_KPI)}), {Y24})",
        "loyalty_week": f"EVALUATE SUMMARIZECOLUMNS('Date'[Week Start], {Y24}, \"share\", [Loyalty Member Sales %], "
        '"msales", [Member Net Sales], "cust", [Customers])',
        "loyalty_month": f"EVALUATE SUMMARIZECOLUMNS('Date'[Month Number], 'Date'[Month], {Y24}, "
        '"share", [Loyalty Member Sales %])',
        "loyalty_continent": f"EVALUATE SUMMARIZECOLUMNS('Customer'[Continent], {Y24}, \"cust\", [Customers])",
        "loyalty_age": f"EVALUATE SUMMARIZECOLUMNS('Customer'[Age Band], {Y24}, \"cust\", [Customers])",
        "loyalty_country": f"EVALUATE SUMMARIZECOLUMNS('Customer'[Country], {Y24}, \"ms\", [Member Net Sales])",
        "loyalty_versions": "EVALUATE SUMMARIZECOLUMNS('Customer'[Change Source], \"v\", [Customer Versions])",
        "review_kpi": f"EVALUATE ROW({measures(REVIEW_KPI)})",
        "review_week": "EVALUATE SUMMARIZECOLUMNS('Date'[Week Start], \"rating\", [Avg Rating], "
        '"neg", [Negative Share], "reviews", [Review Count], "match", [Product Match %])',
        "review_aspects": "EVALUATE SUMMARIZECOLUMNS('Review Aspects'[Aspect], \"pos\", [Positive Mentions], "
        '"neg", [Negative Mentions])',
        "review_heat": "EVALUATE SUMMARIZECOLUMNS('Review Aspects'[Aspect], 'Reviews'[Language], "
        '"ns", [Net Sentiment])',
        "review_heat_aspect": "EVALUATE SUMMARIZECOLUMNS('Review Aspects'[Aspect], \"ns\", [Net Sentiment])",
        "review_heat_lang": "EVALUATE SUMMARIZECOLUMNS('Reviews'[Language], \"ns\", [Net Sentiment])",
        "review_heat_all": 'EVALUATE ROW("ns", [Net Sentiment])',
        "review_ratings": "EVALUATE SUMMARIZECOLUMNS('Reviews'[Rating], \"n\", [Review Count])",
        "review_negcat": "EVALUATE SUMMARIZECOLUMNS('Product'[Category], \"neg\", [Negative Mentions])",
        "review_linkage": "EVALUATE SUMMARIZECOLUMNS('Reviews'[Match Method], \"n\", [Review Count])",
        "forecast_kpi": f"EVALUATE ROW({measures(FORECAST_KPI)})",
        "forecast_backtest": "EVALUATE SUMMARIZECOLUMNS('Forecast Backtest'[Week], \"actual\", [Backtest Actual], "
        '"lgbm", [Backtest LightGBM], "naive", [Backtest Seasonal Naive])',
        "forecast_regions": "EVALUATE SUMMARIZECOLUMNS('Forecast Backtest'[Region], \"lgbm\", [WAPE LightGBM], "
        '"naive", [WAPE Seasonal Naive])',
        "forecast_next": "EVALUATE SUMMARIZECOLUMNS('Demand Forecast'[Week], \"units\", [Forecast Units Next 8 Weeks])",
    }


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


# ── formatting (pure, unit-tested) ──────────────────────────────────────────────────────────────────────────────


def compact(v: float, money: bool = False) -> str:
    """$318M, $1.99K, 160K, 2,750: full digits below 10,000 unless it is money with decimals."""
    sign = "$" if money else ""
    a = abs(v)
    for div, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= div and (a >= 1e4 or money):
            return f"{sign}{v / div:.3g}{unit}"
    return f"{sign}{v:,.0f}" if float(v).is_integer() or a >= 100 else f"{sign}{v:,.2f}"


def pct(v: float, places: int = 1) -> str:
    return f"{v * 100:.{places}f}%"


def tone(v: float | None, up_is_good: bool = True) -> str:
    """CSS class for a change: good, bad or flat (no comparison, or no change)."""
    if v is None or abs(v) < 1e-12:
        return "flat"
    return "good" if (v > 0) == up_is_good else "bad"


def ticks(top: float, n: int = 4) -> list[float]:
    raw = top / n if top > 0 else 1
    mag = 10 ** int(f"{raw:e}".split("e")[1])
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    out = [0.0]
    while out[-1] < top:
        out.append(out[-1] + step)
    return out


def age_key(band: str) -> tuple[int, str]:
    """'18-24' < '25-39' < ... < '70+' < 'unknown', whatever dash the model uses."""
    head = band.replace("–", "-").split("-")[0].rstrip("+")
    return (int(head), band) if head.isdigit() else (10**6, band)


def heat(v: float, lo: float, hi: float) -> float:
    """0..1 position of a value inside [lo, hi]."""
    return 0.5 if hi == lo else (v - lo) / (hi - lo)


# ── components ──────────────────────────────────────────────────────────────────────────────────────────────────


def spark(values: list[float]) -> str:
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return '<div class="nospark">Trend not applicable</div>'
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    pts = " ".join(f"{i * 260 / (len(vals) - 1):.1f},{4 + (hi - v) / span * 44:.1f}" for i, v in enumerate(vals))
    return (
        '<svg class="spark" viewBox="0 0 260 52" preserveAspectRatio="none" aria-hidden="true">'
        f'<polyline points="{pts}" fill="none" stroke="var(--blue)" stroke-width="2" '
        'vector-effect="non-scaling-stroke"/></svg>'
    )


def kpi(name: str, value: str, context: str, trend: list[float] | None, comps: list[tuple], primary=False) -> str:
    """comps: (label, text, numeric, up_is_good); text None means no comparison for this measure."""
    rows = "".join(
        f'<div class="cmp"><span>{escape(label)}</span>'
        + (f'<b class="{tone(num, up)}">{escape(text)}</b>' if text and text != "—" else "<b>—</b>")
        + "</div>"
        for label, text, num, up in comps
    )
    trend_html = spark(trend) if trend else '<div class="nospark">Trend not applicable</div>'
    return (
        f'<article class="kpi{" primary" if primary else ""}"><div class="kname">{escape(name)}</div>'
        f'<div class="kval">{escape(value)}</div><div class="kctx">{escape(context or "")}</div>'
        f'{trend_html}<div class="cmps">{rows}</div></article>'
    )


def kpi_row(cards: list[str], note: bool = True) -> str:
    n = (
        '<p class="note">YoY compares the same dates one year earlier. QoQ compares the last quarter in the selection '
        "with the one before, over the same number of days. — = no comparison for this measure.</p>"
        if note
        else ""
    )
    return f'<div class="kpis">{"".join(cards)}</div>{n}'


def panel(title: str, body: str, wide: bool = False, legend: list[tuple[str, str]] | None = None) -> str:
    leg = ""
    if legend:
        leg = (
            '<div class="legend">'
            + "".join(f'<span><i style="background:var(--{c})"></i>{escape(n)}</span>' for n, c in legend)
            + "</div>"
        )
    return f'<article class="panel{" wide" if wide else ""}"><h3>{escape(title)}</h3>{leg}{body}</article>'


def hbars(rows: list[tuple[str, float]], fmt, colour: str = "blue") -> str:
    rows = [(k, v) for k, v in rows if k not in (None, "") and v is not None]
    top = max((v for _, v in rows), default=1) or 1
    return (
        '<div class="hbars">'
        + "".join(
            f'<div class="hb"><span>{escape(str(k))}</span><div class="ht"><i style="width:{v / top * 100:.2f}%;'
            f'background:var(--{colour})"></i></div><b>{escape(fmt(v))}</b></div>'
            for k, v in rows
        )
        + "</div>"
    )


def hbars_grouped(rows: list[tuple[str, list[float]]], colours: list[str], fmt) -> str:
    top = max((v for _, vs in rows for v in vs if v is not None), default=1) or 1
    out = []
    for k, vs in rows:
        bars = "".join(
            f'<div class="hg"><div class="ht"><i style="width:{(v or 0) / top * 100:.2f}%;background:var(--{c})">'
            f"</i></div><b>{escape(fmt(v)) if v is not None else '—'}</b></div>"
            for v, c in zip(vs, colours, strict=True)
        )
        out.append(f'<div class="hgrp"><span>{escape(str(k))}</span><div>{bars}</div></div>')
    return '<div class="hbars">' + "".join(out) + "</div>"


def stacked(rows: list[tuple[str, float, float]], colours: tuple[str, str]) -> str:
    top = max((a + b for _, a, b in rows), default=1) or 1
    return (
        '<div class="hbars">'
        + "".join(
            f'<div class="hb"><span>{escape(k)}</span><div class="ht st">'
            f'<i style="width:{a / top * 100:.2f}%;background:var(--{colours[0]})" title="{a:,.0f}"></i>'
            f'<i style="width:{b / top * 100:.2f}%;background:var(--{colours[1]})" title="{b:,.0f}"></i></div>'
            f"<b>{a:,.0f} · {b:,.0f}</b></div>"
            for k, a, b in rows
        )
        + "</div>"
    )


def columns(cats: list[str], series: list[tuple[list[float], str]], fmt, labels: bool = True, w: int = 640) -> str:
    """Vertical columns, one or more series side by side; w=1280 for a full-width panel keeps the text size."""
    x0, x1, y0, y1 = 48, w - 8, 200, 14
    vals = [v for s, _ in series for v in s if v is not None]
    tk = ticks(max(vals) if vals else 1)
    top = tk[-1] or 1
    sy = lambda v: y0 - v / top * (y0 - y1)  # noqa: E731
    parts = []
    for t in tk:
        parts.append(f'<path d="M{x0} {sy(t):.1f}H{x1}" class="grid"/>')
        parts.append(f'<text x="{x0 - 8}" y="{sy(t) + 4:.1f}" text-anchor="end">{escape(fmt(t, axis=True))}</text>')
    slot = (x1 - x0) / len(cats)
    bw = min(46, slot * 0.78 / len(series))
    for i, c in enumerate(cats):
        cx = x0 + slot * i + slot / 2
        parts.append(f'<text x="{cx:.1f}" y="{y0 + 18}" text-anchor="middle">{escape(str(c))}</text>')
        for j, (s, colour) in enumerate(series):
            v = s[i]
            if v is None:
                continue
            x = cx - bw * len(series) / 2 + j * bw
            parts.append(
                f'<rect x="{x + 1:.1f}" y="{sy(v):.1f}" width="{bw - 2:.1f}" height="{y0 - sy(v):.1f}" rx="2" '
                f'fill="var(--{colour})"><title>{escape(str(c))}: {escape(fmt(v))}</title></rect>'
            )
            if labels and len(series) == 1:
                parts.append(
                    f'<text class="lbl" x="{x + bw / 2:.1f}" y="{sy(v) - 5:.1f}" text-anchor="middle">'
                    f"{escape(fmt(v))}</text>"
                )
    return f'<svg class="chart" viewBox="0 0 {w} 230" role="img">{"".join(parts)}</svg>'


def lines(xs: list[str], series: list[tuple[list[float], str]], fmt, every: int = 4, w: int = 640) -> str:
    x0, x1, y0, y1 = 52, w - 8, 200, 14
    vals = [v for s, _ in series for v in s if v is not None]
    tk = ticks(max(vals))
    top = tk[-1] or 1
    sy = lambda v: y0 - v / top * (y0 - y1)  # noqa: E731
    sx = lambda i: x0 + (x1 - x0) * i / (len(xs) - 1)  # noqa: E731
    parts = []
    for t in tk:
        parts.append(f'<path d="M{x0} {sy(t):.1f}H{x1}" class="grid"/>')
        parts.append(f'<text x="{x0 - 8}" y="{sy(t) + 4:.1f}" text-anchor="end">{escape(fmt(t, axis=True))}</text>')
    for i, x in enumerate(xs):
        if i % every == 0:
            parts.append(f'<text x="{sx(i):.1f}" y="{y0 + 18}" text-anchor="middle">{escape(x)}</text>')
    for s, colour in series:
        pts = " ".join(f"{sx(i):.1f},{sy(v):.1f}" for i, v in enumerate(s) if v is not None)
        parts.append(f'<polyline points="{pts}" fill="none" stroke="var(--{colour})" stroke-width="2.2"/>')
    return f'<svg class="chart" viewBox="0 0 {w} 230" role="img">{"".join(parts)}</svg>'


def table(
    head: list[str], rows: list[list[str]], bar_col: int | None = None, bar_vals: list[float] | None = None
) -> str:
    th = "".join(f"<th>{escape(h)}</th>" for h in head)
    top = max(bar_vals or [1]) or 1
    body = []
    for i, r in enumerate(rows):
        cells = []
        for j, c in enumerate(r):
            if j == bar_col and bar_vals:
                cells.append(
                    f'<td class="bar"><i style="width:{bar_vals[i] / top * 100:.1f}%"></i><span>{escape(c)}</span></td>'
                )
            else:
                cells.append(f"<td>{escape(c)}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f'<div class="tw"><table><thead><tr>{th}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def money_fmt(v, axis=False):
    return compact(v, money=True) if v else "$0"


def num_fmt(v, axis=False):
    """Charts: K from 1,000 up, so labels and axes read the same way."""
    if not v:
        return "0"
    return f"{v / 1e3:.3g}K" if abs(v) >= 1e3 else f"{v:,.0f}"


def pct_fmt(v, axis=False):
    return pct(v, 0 if axis else 1)


# ── pages ───────────────────────────────────────────────────────────────────────────────────────────────────────


def header(name: str, extra: str = "") -> str:
    spec = SPEC[name]
    return f"<header><h1>{escape(spec['title'])}</h1><p>{escape(spec['subtitle'])}</p>{extra}</header>"


def sales_year(d: dict, year: int) -> str:
    k = next(r for r in d["sales_kpi"] if r["Year"] == year)
    weeks = sorted(
        (r for r in d["sales_week"] if r["Year"] == year and r["net"] is not None), key=lambda r: r["Week Start"]
    )
    trend = lambda f: [r[f] for r in weeks]  # noqa: E731
    cards = [
        kpi("Net sales", compact(k["net"], money=True), k["label"], trend("net"),
            [("YoY · prior year", k["net_yt"], k["net_y"], True), ("QoQ · prior quarter", k["net_qt"], k["net_q"], True)],
            primary=True),
        kpi("Gross margin", pct(k["margin"]), k["label"], trend("margin"),
            [("YoY · prior year", k["margin_yt"], k["margin_y"], True), ("QoQ · prior quarter", k["margin_qt"], k["margin_q"], True)]),
        kpi("Orders", compact(k["orders"]), k["label"], trend("orders"),
            [("YoY · prior year", k["orders_yt"], k["orders_y"], True), ("QoQ · prior quarter", k["orders_qt"], k["orders_q"], True)]),
        kpi("Average order value", compact(k["aov"], money=True), k["label"], trend("aov"),
            [("YoY · prior year", k["aov_yt"], k["aov_y"], True), ("QoQ · prior quarter", k["aov_qt"], k["aov_q"], True)]),
    ]  # fmt: skip
    months = sorted(
        (r for r in d["sales_month"] if r["Year"] == year and r["Month Number"]), key=lambda r: r["Month Number"]
    )
    monthly = panel(
        "Monthly net sales · selected year vs prior year",
        columns([r["Month"] for r in months], [([r["net"] for r in months], "blue"), ([r["py"] for r in months], "gray")], money_fmt, w=1280),
        wide=True,
        legend=[("Net sales", "blue"), ("Prior year", "gray")],
    )  # fmt: skip
    cat = sorted(
        ((r["Category"], r["net"]) for r in d["sales_cat"] if r["Year"] == year and r["net"]), key=lambda x: -x[1]
    )
    country = sorted(
        ((r["Store Country"], r["net"]) for r in d["sales_country"] if r["Year"] == year and r["net"]),
        key=lambda x: -x[1],
    )
    top = sorted((r for r in d["sales_top"] if r["Year"] == year), key=lambda r: -r["net"])
    products = panel(
        "Top products",
        table(
            ["Product", "Category", "Net sales", "Units", "Gross margin"],
            [[r["Product"], r["Category"], compact(r["net"], money=True), f"{r['units']:,.0f}", pct(r["margin"])] for r in top],
            bar_col=2,
            bar_vals=[r["net"] for r in top],
        ),
        wide=True,
    )  # fmt: skip
    return (
        f'<div class="yr" data-year="{year}">{kpi_row(cards)}<div class="panels">{monthly}'
        f"{panel('Net sales by category', hbars(cat, money_fmt))}"
        f"{panel('Net sales by store country', hbars(country, money_fmt))}{products}</div></div>"
    )


def sales(d: dict) -> str:
    years = sorted(r["Year"] for r in d["sales_kpi"] if r["Year"] and r["net"])
    picker = (
        '<label class="picker">Year <select id="year">'
        + "".join(f"<option{' selected' if y == DEFAULT_YEAR else ''}>{y}</option>" for y in years)
        + "</select></label>"
    )
    body = "".join(sales_year(d, y) for y in years)
    return page("sales", header("sales", picker) + body)


def loyalty(d: dict) -> str:
    k = d["loyalty_kpi"][0]
    weeks = sorted((r for r in d["loyalty_week"] if r["cust"] is not None), key=lambda r: r["Week Start"])
    trend = lambda f: [r[f] for r in weeks]  # noqa: E731
    cards = [
        kpi("Member share of sales", pct(k["share"]), k["share_label"], trend("share"),
            [("YoY · prior year", None, None, True), ("QoQ · prior quarter", k["share_qt"], k["share_q"], True)], primary=True),
        kpi("Loyalty members", f"{k['members']:,.0f}", k["members_label"], None,
            [("YoY · prior year", None, None, True), ("QoQ · prior quarter", None, None, True)]),
        kpi("Member net sales", compact(k["msales"], money=True), k["msales_label"], trend("msales"),
            [("YoY · prior year", None, None, True), ("QoQ · prior quarter", k["msales_qt"], k["msales_q"], True)]),
        kpi("Customers who bought", compact(k["cust"]), k["cust_label"], trend("cust"),
            [("YoY · prior year", k["cust_yt"], k["cust_y"], True), ("QoQ · prior quarter", k["cust_qt"], k["cust_q"], True)]),
    ]  # fmt: skip
    months = sorted((r for r in d["loyalty_month"] if r["share"] is not None), key=lambda r: r["Month Number"])
    cont = sorted(
        ((r["Continent"], r["cust"]) for r in d["loyalty_continent"] if r["Continent"] and r["cust"]),
        key=lambda x: -x[1],
    )
    ages = {r["Age Band"]: r["cust"] for r in d["loyalty_age"] if r["Age Band"]}
    age_cats = sorted(ages, key=age_key)
    country = sorted(
        ((r["Country"], r["ms"]) for r in d["loyalty_country"] if r["Country"] and r["ms"]), key=lambda x: -x[1]
    )
    versions = sorted((r for r in d["loyalty_versions"] if r["Change Source"]), key=lambda r: -r["v"])
    panels = (
        panel("Member share of net sales by month · membership on the order date",
              columns([r["Month"] for r in months], [([r["share"] for r in months], "blue")], pct_fmt, w=1280), wide=True)
        + panel("Customers by continent", hbars(cont, num_fmt))
        + panel("Customers by age band", columns(age_cats, [([ages[a] for a in age_cats], "blue")], num_fmt))
        + panel("Member sales by customer country", hbars(country[:8], money_fmt))
        + panel("Customer versions by change source",
                table(["Change source", "Customer versions"], [[r["Change Source"], f"{r['v']:,.0f}"] for r in versions]))
    )  # fmt: skip
    return page("loyalty", header("loyalty") + kpi_row(cards) + f'<div class="panels">{panels}</div>')


def reviews(d: dict) -> str:
    k = d["review_kpi"][0]
    weeks = sorted((r for r in d["review_week"] if r["reviews"]), key=lambda r: r["Week Start"])
    trend = lambda f: [r[f] for r in weeks]  # noqa: E731
    cards = [
        kpi("Average rating", f"{k['rating']:.2f}", k["rating_label"], trend("rating"),
            [("YoY · prior year", None, None, True), ("QoQ · prior quarter", k["rating_qt"], k["rating_q"], True)], primary=True),
        kpi("Negative mention share", pct(k["neg"]), k["neg_label"], trend("neg"),
            [("YoY · prior year", None, None, False), ("QoQ · prior quarter", k["neg_qt"], k["neg_q"], False)]),
        kpi("Reviews", f"{k['reviews']:,.0f}", k["reviews_label"], trend("reviews"),
            [("YoY · prior year", None, None, True), ("QoQ · prior quarter", k["reviews_qt"], k["reviews_q"], True)]),
        kpi("Tied to one product", pct(k["match"]), k["match_label"], trend("match"),
            [("YoY · prior year", None, None, True), ("QoQ · prior quarter", k["match_qt"], k["match_q"], True)]),
    ]  # fmt: skip
    aspects = sorted((r for r in d["review_aspects"] if r["Aspect"]), key=lambda r: r["Aspect"])
    langs = sorted({r["Language"] for r in d["review_heat"] if r["Language"]})
    cell = {(r["Aspect"], r["Language"]): r["ns"] for r in d["review_heat"]}
    by_aspect = {r["Aspect"]: r["ns"] for r in d["review_heat_aspect"]}
    by_lang = {r["Language"]: r["ns"] for r in d["review_heat_lang"]}
    vals = [v for v in cell.values() if v is not None]
    lo, hi = min(vals), max(vals)

    def hc(v):
        if v is None:
            return "<td>—</td>"
        a = 0.15 + 0.75 * heat(v, lo, hi)
        return f'<td class="hc" style="--a:{a:.2f}">{v:+.2f}</td>'

    head = "<tr><th>Aspect</th>" + "".join(f"<th>{escape(lg)}</th>" for lg in langs) + "<th>Total</th></tr>"
    rows = "".join(
        f"<tr><td>{escape(a['Aspect'])}</td>"
        + "".join(hc(cell.get((a["Aspect"], lg))) for lg in langs)
        + f"<td><b>{by_aspect[a['Aspect']]:+.2f}</b></td></tr>"
        for a in aspects
    )
    total = (
        "<tr><td><b>Total</b></td>"
        + "".join(f"<td><b>{by_lang[lg]:+.2f}</b></td>" for lg in langs)
        + f"<td><b>{d['review_heat_all'][0]['ns']:+.2f}</b></td></tr>"
    )
    heatmap = f'<div class="tw"><table class="heat"><thead>{head}</thead><tbody>{rows}{total}</tbody></table></div>'
    ratings = sorted((r for r in d["review_ratings"] if r["Rating"] is not None), key=lambda r: r["Rating"])
    negcat = sorted(
        ((r["Category"], r["neg"]) for r in d["review_negcat"] if r["Category"] and r["neg"]), key=lambda x: -x[1]
    )
    linkage = sorted(
        ((r["Match Method"], r["n"]) for r in d["review_linkage"] if r["Match Method"]), key=lambda x: -x[1]
    )
    panels = (
        panel("Aspect mentions · positive vs negative",
              stacked([(a["Aspect"], a["pos"] or 0, a["neg"] or 0) for a in aspects], ("blue", "red")),
              legend=[("Positive mentions", "blue"), ("Negative mentions", "red")])
        + panel("Net sentiment · aspect × language", heatmap)
        + panel("Rating distribution", columns([f"{r['Rating']}★" for r in ratings], [([r["n"] for r in ratings], "blue")], num_fmt))
        + panel("Negative mentions by product category", hbars(negcat[:8], num_fmt, "red"))
        + panel("Review linkage method · how each review was tied to an order line", hbars(linkage, num_fmt), wide=True)
    )  # fmt: skip
    return page("reviews", header("reviews") + kpi_row(cards) + f'<div class="panels">{panels}</div>')


def forecast(d: dict) -> str:
    k = d["forecast_kpi"][0]
    nxt = sorted(d["forecast_next"], key=lambda r: r["Week"])
    none = [("YoY · prior year", None, None, True), ("QoQ · prior quarter", None, None, True)]
    cards = [
        kpi("Forecast error · LightGBM", pct(k["wape"]), k["wape_label"], None, none, primary=True),
        kpi("Error removed", f"{k['reduction']:.1f} pts", k["reduction_label"], None, none),
        kpi("Seasonal naive error", pct(k["naive"]), k["naive_label"], None, none),
        kpi("Units, next 8 weeks", compact(k["units"]), k["units_label"], [r["units"] for r in nxt],
            [("YoY · same weeks", k["units_yt"], k["units_y"], True), ("QoQ · prior quarter", None, None, True)]),
    ]  # fmt: skip
    bt = sorted(d["forecast_backtest"], key=lambda r: r["Week"])
    xs = [datetime.fromisoformat(r["Week"]).strftime("%b %Y") for r in bt]
    regions = sorted((r for r in d["forecast_regions"] if r["Region"]), key=lambda r: r["Region"])
    panels = (
        panel("Holdout · actual units vs eight-week-ahead forecasts",
              lines(xs, [([r["actual"] for r in bt], "actual"), ([r["lgbm"] for r in bt], "blue"), ([r["naive"] for r in bt], "gray")], num_fmt, w=1280),
              wide=True, legend=[("Actual", "actual"), ("LightGBM", "blue"), ("Seasonal naive", "gray")])
        + panel("Forecast error by store region",
                hbars_grouped([(r["Region"], [r["lgbm"], r["naive"]]) for r in regions], ["blue", "gray"], pct_fmt),
                legend=[("LightGBM", "blue"), ("Seasonal naive", "gray")])
        + panel("Forecast units · next eight weeks",
                columns([datetime.fromisoformat(r["Week"]).strftime("%b %d") for r in nxt], [([r["units"] for r in nxt], "blue")], num_fmt))
    )  # fmt: skip
    return page("forecast", header("forecast") + kpi_row(cards) + f'<div class="panels">{panels}</div>')


def guide(generated: str) -> str:
    steps = "".join(
        f'<div class="step"><small>{escape(k)}</small><b>{escape(t)}</b><span>{escape(x)}</span></div>'
        for k, t, x in rb.GUIDE_STEPS
    )
    terms = []
    for t, x in rb.GUIDE_TERMS:
        if t == "Data and scope":
            x = (
                "Contoso V2 order lines (SQLBI, MIT); loyalty sign-ups and reviews are synthetic with a known ground "
                f"truth. This page is a snapshot of the Direct Lake model on {generated}; the Power BI report reads "
                "the tables mirrored from Snowflake live."
            )
        terms.append(f"<details open><summary>{escape(t)}</summary><p>{escape(x)}</p></details>")
    body = (
        f'<article class="panel wide"><h3>Solution at a glance</h3><div class="steps">{steps}</div></article>'
        '<article class="panel wide"><h3>Metric reference</h3>'
        '<input id="search" type="search" placeholder="Search definitions..." aria-label="Search definitions">'
        f'<div id="terms">{"".join(terms)}</div><p id="noterm" hidden>No definition matches.</p></article>'
    )
    return page("guide", header("guide") + f'<div class="panels">{body}</div>')


def page(name: str, body: str) -> str:
    return f'<section id="{name}" class="page">{body}</section>'


# ── document ────────────────────────────────────────────────────────────────────────────────────────────────────


def css_vars(p: dict) -> str:
    bg, side, panel_, line = p["surfaces"]
    ink, muted, track = p["inks"]
    blue, gray, red, good, bad = p["data"]
    return (
        f"--bg:{bg};--side:{side};--panel:{panel_};--line:{line};--ink:{ink};--muted:{muted};--track:{track};"
        f"--blue:{blue};--gray:{gray};--red:{red};--good:{good};--bad:{bad};--actual:{p['actual']};"
        f"--accent-bg:{p['accent_bg']};--accent-fg:{p['accent_fg']};--logo-bg:{p['logo_bg']};--logo-fg:{p['logo_fg']}"
    )


CSS = """*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 'Segoe UI',Inter,
-apple-system,'Helvetica Neue',Arial,sans-serif;font-variant-numeric:tabular-nums}
aside{position:fixed;inset:0 auto 0 0;width:220px;background:var(--side);border-right:1px solid var(--line);
padding:22px 14px;display:flex;flex-direction:column}
.brand{display:flex;gap:11px;align-items:center;font-weight:700;font-size:15px;margin:0 6px 30px}
.brand .logo{background:var(--logo-bg);color:var(--logo-fg);border-radius:9px;padding:8px;font-size:12px}
.brand small{display:block;font-size:11px;font-weight:400;color:var(--muted)}
.navlabel{font-size:10px;letter-spacing:1.6px;color:var(--muted);font-weight:700;margin:14px 8px 6px}
nav button{display:flex;align-items:center;gap:10px;width:100%;font:inherit;font-size:13px;color:var(--muted);
background:none;border:0;border-radius:7px;padding:9px 10px;cursor:pointer;text-align:left}
nav button:hover{color:var(--ink)}nav button.active{background:var(--accent-bg);color:var(--accent-fg)}
nav svg{width:17px;height:17px;flex:none}
.foot{margin-top:auto;border-top:1px solid var(--line);padding:12px 6px 0;font-size:11.5px}.foot small{display:block;color:var(--muted)}
main{margin-left:220px;min-width:0}
.top{height:56px;display:flex;align-items:center;justify-content:space-between;padding:0 28px;background:var(--side);
border-bottom:1px solid var(--line);color:var(--muted);font-size:13px}.top b{color:var(--ink)}
.badge{border:1px solid var(--line);border-radius:5px;padding:3px 8px;font-size:10px;letter-spacing:1.4px;font-weight:700;
color:var(--ink);margin-right:10px}
#theme{font:inherit;font-size:12.5px;color:var(--muted);background:none;border:1px solid var(--line);border-radius:7px;
padding:6px 11px;cursor:pointer}
.content{padding:22px 28px 40px;max-width:1480px}
header{position:relative;margin-bottom:18px}h1{font-size:27px;letter-spacing:-.8px;margin:0 0 4px}header p{margin:0;color:var(--muted);font-size:12.5px}
.picker{position:absolute;right:0;top:4px;font-size:12px;color:var(--muted)}
.picker select{margin-left:6px;font:inherit;color:var(--ink);background:var(--panel);border:1px solid var(--line);
border-radius:6px;padding:5px 8px}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}
.kpi,.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;min-width:0}
.kpi{padding:14px 16px;text-align:center}.kpi.primary{border-top:2px solid var(--blue)}
.kname{font-weight:600;font-size:13px}.kval{font-size:clamp(26px,2.6vw,34px);font-weight:600;letter-spacing:-.5px;margin:4px 0 0}
.kctx{color:var(--muted);font-size:11.5px;min-height:18px}
.spark{width:100%;height:46px;margin:10px 0 6px;display:block}
.nospark{margin:22px 0 14px;border-bottom:1px dashed var(--line);padding-bottom:6px;font-size:11px;color:var(--muted);text-align:left}
.cmps{border-top:1px solid var(--line);padding-top:6px}
.cmp{display:flex;justify-content:space-between;font-size:11.5px;color:var(--muted);padding:2px 0}
.cmp b{font-weight:600}.good{color:var(--good)}.bad{color:var(--bad)}.flat{color:var(--muted)}
.note{color:var(--muted);font-size:11px;margin:10px 0 18px}
.panels{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.panel{padding:15px 18px}.panel.wide{grid-column:1/-1}
h3{font-size:14px;font-weight:600;margin:0 0 10px}
.legend{display:flex;gap:14px;justify-content:flex-end;font-size:11.5px;color:var(--muted);margin:-28px 0 10px}
.legend i{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px}
.chart{width:100%;display:block}.chart text{fill:var(--muted);font-size:11px}.chart .lbl{fill:var(--ink);font-size:10.5px}
.chart .grid{stroke:var(--line)}
.hbars{display:grid;gap:9px;margin-top:4px}
.hb,.hgrp{display:grid;grid-template-columns:minmax(90px,1.1fr) 2fr;gap:10px;align-items:center;font-size:12.5px}
.hb{grid-template-columns:minmax(90px,1.1fr) 2fr 86px}.hb b,.hg b{text-align:right;font-weight:600;font-size:12px}
.hb span,.hgrp>span{text-align:right;color:var(--muted)}
.ht{height:15px;display:flex}.ht i{display:block;height:100%;border-radius:2px}.ht.st i{border-radius:0}
.hgrp>div{display:grid;gap:3px}.hg{display:grid;grid-template-columns:1fr 64px;gap:8px;align-items:center}
.tw{overflow:auto}table{border-collapse:collapse;width:100%;font-size:12.5px;white-space:nowrap}
th,td{padding:8px 10px;text-align:right;border-bottom:1px solid var(--line)}th{color:var(--muted);font-weight:600;font-size:11.5px}
th:first-child,td:first-child{text-align:left}td.bar{position:relative}
td.bar i{position:absolute;right:10px;top:7px;bottom:7px;background:var(--blue);opacity:.35;border-radius:2px}
td.bar span{position:relative}
.heat td,.heat th{text-align:center}.heat td:first-child,.heat th:first-child{text-align:left}
.hc{background:color-mix(in srgb,var(--blue) calc(var(--a)*100%),transparent)}
.steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
.step{border:1px solid var(--line);border-radius:8px;padding:12px 14px;display:grid;gap:3px}
.step small{font-size:10px;letter-spacing:1px;color:var(--blue);font-weight:700}.step b{font-size:13.5px}.step span{color:var(--muted);font-size:12.5px}
#search{width:100%;margin:4px 0 6px;padding:10px 12px;border:1px solid var(--line);border-radius:7px;background:var(--bg);
color:var(--ink);font:inherit}
details{border-bottom:1px solid var(--line);padding:12px 0}details p{margin:6px 0 0;color:var(--muted);font-size:13px}
summary{cursor:pointer;font-weight:600}summary::marker{color:var(--blue)}
.page[hidden],.yr[hidden]{display:none}
@media(max-width:1100px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:800px){aside{position:static;width:auto}nav{display:flex;overflow:auto}nav button{white-space:nowrap}
.navlabel,.foot{display:none}main{margin:0}.panels,.steps{grid-template-columns:1fr}.picker{position:static;display:block;margin-top:8px}}
@media(max-width:520px){.kpis{grid-template-columns:1fr}.content{padding:16px}}"""

JS = """const btn=[...document.querySelectorAll("[data-page]")];
function show(id){document.querySelectorAll(".page").forEach(p=>p.hidden=p.id!==id);
btn.forEach(b=>b.classList.toggle("active",b.dataset.page===id));
const c=document.querySelector("#crumb");const b=btn.find(b=>b.dataset.page===id);
c.innerHTML=(id==="guide"?"Knowledge":"Analytics")+" / <b>"+b.textContent.trim()+"</b>";scrollTo(0,0)}
btn.forEach(b=>b.onclick=()=>show(b.dataset.page));
const y=document.querySelector("#year");function year(){document.querySelectorAll(".yr").forEach(e=>e.hidden=e.dataset.year!==y.value)}
y.onchange=year;year();
const q=new URLSearchParams(location.search);show(q.get("page")||"sales");
const t=document.querySelector("#theme");
function label(){t.textContent=document.body.classList.contains("light")?"☾  Dark mode":"☼  Light mode"}
if(q.get("theme")==="light")document.body.classList.add("light");label();
t.onclick=()=>{document.body.classList.toggle("light");label()};
const s=document.querySelector("#search");
s.oninput=()=>{const v=s.value.trim().toLowerCase();let n=0;
document.querySelectorAll("#terms details").forEach(e=>{const h=e.textContent.toLowerCase().includes(v);e.hidden=!h;n+=h});
document.querySelector("#noterm").hidden=n>0};"""


def render(d: dict, generated: str) -> str:
    def nav_button(name, label, icon):
        return (
            f'<button data-page="{name}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{rb.ICONS[icon]}</svg>'
            f"<span>{escape(label)}</span></button>"
        )

    analytics = "".join(nav_button(*n) for n in rb.NAV[: rb.ANALYTICS_PAGES])
    knowledge = "".join(nav_button(*n) for n in rb.NAV[rb.ANALYTICS_PAGES :])
    styles = f":root{{{css_vars(rb.PALETTES['dark'])}}}body.light{{{css_vars(rb.PALETTES['light'])}}}{CSS}"
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Retail AI Lakehouse | Analytics workspace</title><style>{styles}</style></head><body>"
        '<aside><div class="brand"><span class="logo">RA</span><span>Retail AI<small>Lakehouse analytics</small></span></div>'
        f'<div class="navlabel">ANALYTICS</div><nav>{analytics}</nav>'
        f'<div class="navlabel">KNOWLEDGE</div><nav>{knowledge}</nav>'
        '<div class="foot">Snowflake · Microsoft Fabric<small>Power BI · Direct Lake</small></div></aside>'
        f'<main><div class="top"><span><span class="badge">REPORT SNAPSHOT</span>'
        f'<span id="crumb"></span> · {generated}</span><button id="theme"></button></div><div class="content">'
        f"{sales(d)}{loyalty(d)}{reviews(d)}{forecast(d)}{guide(generated)}"
        f"</div></main><script>{JS}</script></body></html>\n"
    )


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--out", type=Path, default=OUT)
    args = a.parse_args()
    data = {name: run(q) for name, q in queries().items()}
    generated = datetime.now(UTC).strftime("%b %d, %Y").replace(" 0", " ")
    args.out.write_text(render(data, generated))
    print(f"wrote {args.out} ({args.out.stat().st_size / 1e3:.0f} KB)")


if __name__ == "__main__":
    main()
