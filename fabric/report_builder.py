"""Generate the Power BI report (PBIR format) in fabric/workspace/Retail Lakehouse.Report.

The report is code. Each page is declared once (KPI cards, panels, slicers) and that declaration drives both:
  - the page background: HTML rendered to a 2x PNG (sidebar with labeled navigation, header with breadcrumb, KPI
    card frames, panel frames and titles), the usual technique for designed Power BI reports;
  - the visuals placed on top of it, transparent, styled by a custom theme (RetailDark.json or RetailLight.json).

Design ("analytics workspace"): one data color (blue), prior year and baselines in gray, green and red only for
good and bad. KPI cards show the value, its context, a weekly sparkline, and two comparisons: YoY (same dates one
year earlier) and QoQ (the last quarter in the selection against the one before, over the same number of days).
Positive vs negative review mentions use blue vs red, not green vs red, which deuteranopes cannot tell apart
(scripts/validate_palette.js: blue/red passes on both surfaces, green/red fails).

    python fabric/report_builder.py              # writes both reports (dark and light) and renders the backgrounds
    python fabric/report_builder.py --no-render  # PBIR only (keeps the committed PNGs)

The same declaration builds two reports: "Retail Lakehouse" (dark) and "Retail Lakehouse (light)". The palette is
chosen when the module loads (REPORT_THEME), because the page declarations below capture colors at import; the
dark build re-runs this script with REPORT_THEME=light for the second report.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

THEME = os.environ.get("REPORT_THEME", "dark")
REPORTS = {
    # theme: (folder, display name, logicalId, theme file)
    "dark": ("Retail Lakehouse.Report", "Retail Lakehouse", "6f1b2c3d-4e5f-4a60-8b71-9c0d1e2f3a05", "RetailDark"),
    "light": (
        "Retail Lakehouse Light.Report",
        "Retail Lakehouse (light)",
        "0c7e9a21-5b3d-4f86-9e12-7a4b6c8d2f19",
        "RetailLight",
    ),
}
FOLDER, DISPLAY_NAME, LOGICAL_ID, THEME_NAME = REPORTS[THEME]
OUT = Path(__file__).parent / "workspace" / FOLDER
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition"
VERSION_AT_IMPORT = {"visual": "2.0.0", "report": "3.0.0", "page": "2.0.0"}
W = 1280
SIDEBAR, HEADER = 200, 58
CX, CW = 220, 1040  # content column
GAP = 16

# Surfaces, inks and data colors per theme. One data hue (blue), a gray for comparisons, red for negative, green and
# red for good and bad deltas (always with an arrow). The light steps are darker so they keep contrast on white.
PALETTES = {
    "dark": {
        "surfaces": ("#101214", "#141619", "#191c20", "#2b3037"),
        "inks": ("#e8eaed", "#a0aab7", "#252a31"),
        "data": ("#648ceb", "#687382", "#e16b73", "#36b58a", "#e16b73"),
        "actual": "#e8eaed",
        "extra": "#c9a45c",
        "grid": "#2a2f37",
        "total_bg": "#1f2328",
        "accent_bg": "#253044",
        "accent_fg": "#b8ceff",
        "logo_bg": "#29364c",
        "logo_fg": "#a8c1ff",
    },
    "light": {
        "surfaces": ("#f5f6f8", "#ffffff", "#ffffff", "#dfe3e8"),
        "inks": ("#20252c", "#5f6b7a", "#e9ecf0"),
        "data": ("#416dc4", "#8a94a3", "#b33b49", "#087b59", "#b33b49"),
        "actual": "#20252c",
        "extra": "#a67c1f",
        "grid": "#e3e7ec",
        "total_bg": "#eef1f4",
        "accent_bg": "#e6edfb",
        "accent_fg": "#2f55a4",
        "logo_bg": "#e6edfb",
        "logo_fg": "#2f55a4",
    },
}
_P = PALETTES[THEME]
BG, SIDE, PANEL, LINE = _P["surfaces"]
INK, MUTED, TRACK = _P["inks"]
BLUE, GRAY, RED, GOOD, BAD = _P["data"]
ACTUAL = _P["actual"]
FONT = "'Segoe UI', wf_segoe-ui_normal, helvetica, arial, sans-serif"
FONT_SEMIBOLD = "'Segoe UI Semibold', wf_segoe-ui_semibold, helvetica, arial, sans-serif"

NAV = [
    ("sales", "Sales", "bars"),
    ("loyalty", "Customers & loyalty", "users"),
    ("reviews", "Review intelligence", "chat"),
    ("forecast", "Demand forecast", "trend"),
    ("guide", "Information & rules", "info"),
]
ANALYTICS_PAGES = 4  # the nav lists these under ANALYTICS; the rest under KNOWLEDGE

# ── PBIR expression helpers ──────────────────────────────────────────────────────────────────────────────────────


def lit(value) -> dict:
    if isinstance(value, bool):
        v = "true" if value else "false"
    elif isinstance(value, int | float):
        v = f"{value}D"
    else:
        v = "'" + str(value).replace("'", "''") + "'"
    return {"expr": {"Literal": {"Value": v}}}


def color(hex_: str) -> dict:
    return {"solid": {"color": lit(hex_)}}


def measure(entity: str, name: str) -> dict:
    return {"Measure": {"Expression": {"SourceRef": {"Entity": entity}}, "Property": name}}


def column(entity: str, name: str) -> dict:
    return {"Column": {"Expression": {"SourceRef": {"Entity": entity}}, "Property": name}}


def ref(field: dict) -> str:
    kind = "Measure" if "Measure" in field else "Column"
    return f"{field[kind]['Expression']['SourceRef']['Entity']}.{field[kind]['Property']}"


def projection(field: dict) -> dict:
    kind = "Measure" if "Measure" in field else "Column"
    return {"field": field, "queryRef": ref(field), "nativeQueryRef": field[kind]["Property"]}


def in_filter(name: str, entity: str, prop: str, values: list, negate: bool = False, null: bool = False) -> dict:
    expr = {"Column": {"Expression": {"SourceRef": {"Source": "t"}}, "Property": prop}}
    vals = [[{"Literal": {"Value": "null"}}]] if null else [[{"Literal": {"Value": v}}] for v in values]
    cond = {"In": {"Expressions": [expr], "Values": vals}}
    if negate:
        cond = {"Not": {"Expression": cond}}
    return {
        "name": name,
        "field": column(entity, prop),
        "type": "Categorical" if not negate else "Advanced",
        "filter": {"Version": 2, "From": [{"Name": "t", "Entity": entity, "Type": 0}], "Where": [{"Condition": cond}]},
    }


def sign_color(field: dict, up_is_good: bool = True) -> dict:
    """Green when the change goes the good way, red when it goes the bad way, muted when there is none."""
    good, bad = (GOOD, BAD) if up_is_good else (BAD, GOOD)

    def case(kind: int, value: str) -> dict:
        return {
            "Condition": {"Comparison": {"ComparisonKind": kind, "Left": field, "Right": {"Literal": {"Value": "0D"}}}},
            "Value": {"Literal": {"Value": f"'{value}'"}},
        }

    return {
        "solid": {
            "color": {
                "expr": {
                    "Conditional": {
                        "Cases": [case(1, good), case(3, bad)],
                        "DefaultValue": {"Literal": {"Value": f"'{MUTED}'"}},
                    }
                }
            }
        }
    }


# ── visuals ──────────────────────────────────────────────────────────────────────────────────────────────────────

_seq = {"n": 0}


def container(prefix: str, pos: tuple, visual: dict, filters: list | None = None) -> dict:
    _seq["n"] += 1
    x, y, w, h = pos
    v = {
        "$schema": f"{SCHEMA}/visualContainer/2.0.0/schema.json",
        "name": f"{prefix}{_seq['n']:03d}",
        "position": {"x": x, "y": y, "z": 1000, "width": w, "height": h},
        "visual": visual,
    }
    if filters:
        v["filterConfig"] = {"filters": filters}
    return v


def chart(
    kind: str,
    roles: dict,
    *,
    colors: list[tuple[dict, str]] | None = None,
    labels: bool = False,
    sort=None,
    legend: bool | None = None,
    millions: bool = False,
    extra: dict | None = None,
) -> dict:
    query = {"queryState": {r: {"projections": [projection(f) for f in fs]} for r, fs in roles.items()}}
    if sort:
        query["sortDefinition"] = {"sort": [{"field": sort[0], "direction": sort[1]}]}
    objects: dict = {}
    if colors:
        objects["dataPoint"] = [{"properties": {"fill": color(c)}, "selector": {"metadata": ref(f)}} for f, c in colors]
        if len(colors) == 1:
            objects["dataPoint"].insert(0, {"properties": {"defaultColor": color(colors[0][1])}})
    if labels:
        props = {"show": lit(True), "color": color(MUTED), "fontSize": lit(9)}
        if millions:
            props |= {"labelDisplayUnits": lit(1000000), "labelPrecision": lit(1)}
        objects["labels"] = [{"properties": props}]
    if millions:
        objects["valueAxis"] = [{"properties": {"labelDisplayUnits": lit(1000000)}}]
    if kind in ("clusteredBarChart", "barChart"):
        objects["categoryAxis"] = [{"properties": {"maxMarginFactor": lit(42)}}]
    if legend is not None:
        objects["legend"] = [{"properties": {"show": lit(legend), "position": lit("TopRight")}}]
    if extra:
        objects.update(extra)
    v = {"visualType": kind, "query": query, "drillFilterOtherVisuals": True}
    if objects:
        v["objects"] = objects
    return v


def text_value(field: dict, size: int, ink: str | dict = INK, bold: bool = False) -> dict:
    """A single value (classic card: no category label, transparent; it centers the value in its box)."""
    fill = ink if isinstance(ink, dict) else color(ink)
    return {
        "visualType": "card",
        "query": {"queryState": {"Values": {"projections": [projection(field)]}}},
        "objects": {
            "labels": [
                {
                    "properties": {
                        "color": fill,
                        "fontSize": lit(size),
                        "fontFamily": lit(FONT_SEMIBOLD if bold else FONT),
                    }
                }
            ],
            "categoryLabels": [{"properties": {"show": lit(False)}}],
            "wordWrap": [{"properties": {"show": lit(True)}}],
        },
    }


def sparkline(category: dict, value: dict) -> dict:
    return {
        "visualType": "lineChart",
        "query": {
            "queryState": {
                "Category": {"projections": [projection(category)]},
                "Y": {"projections": [projection(value)]},
            }
        },
        "objects": {
            # A sparkline must never scroll: a text axis keeps a minimum width per point and overflows a card,
            # so sparklines run on a date column with a continuous axis, which always fits its width.
            "categoryAxis": [{"properties": {"show": lit(False), "axisType": lit("Scalar")}}],
            "valueAxis": [{"properties": {"show": lit(False), "gridlineShow": lit(False)}}],
            "legend": [{"properties": {"show": lit(False)}}],
            "dataPoint": [{"properties": {"defaultColor": color(BLUE)}}],
            "lineStyles": [{"properties": {"strokeWidth": lit(2)}}],
        },
    }


def slicer(field: dict) -> dict:
    return {
        "visualType": "slicer",
        "query": {"queryState": {"Values": {"projections": [projection(field)]}}},
        "objects": {
            "data": [{"properties": {"mode": lit("Dropdown")}}],
            "header": [{"properties": {"show": lit(True), "fontColor": color(MUTED), "textSize": lit(8)}}],
            "items": [{"properties": {"fontColor": color(INK), "background": color(PANEL), "textSize": lit(9)}}],
        },
    }


def nav_button(page: str) -> dict:
    return {
        "visualType": "actionButton",
        "objects": {
            "icon": [{"properties": {"shapeType": lit("blank")}}],
            "fill": [{"properties": {"show": lit(False)}}],
            "outline": [{"properties": {"show": lit(False)}}],
        },
        "visualContainerObjects": {
            "visualLink": [
                {"properties": {"show": lit(True), "type": lit("PageNavigation"), "navigationSection": lit(page)}}
            ]
        },
    }


def heat_rule(field: dict) -> dict:
    """Diverging background for sentiment: red below zero, gray at zero, blue above."""
    return {
        "solid": {
            "color": {
                "expr": {
                    "FillRule": {
                        "Input": field,
                        "FillRule": {
                            "linearGradient3": {
                                "min": {
                                    "color": {"Literal": {"Value": f"'{RED}'"}},
                                    "value": {"Literal": {"Value": "-0.5D"}},
                                },
                                "mid": {
                                    "color": {"Literal": {"Value": f"'{_P['grid']}'"}},
                                    "value": {"Literal": {"Value": "0D"}},
                                },
                                "max": {
                                    "color": {"Literal": {"Value": f"'{BLUE}'"}},
                                    "value": {"Literal": {"Value": "0.5D"}},
                                },
                                "nullColoringStrategy": {"strategy": {"Literal": {"Value": "'asZero'"}}},
                            }
                        },
                    }
                }
            }
        }
    }


# ── pages ────────────────────────────────────────────────────────────────────────────────────────────────────────

S, R, RA, FB, DF, CU = "Sales", "Reviews", "Review Aspects", "Forecast Backtest", "Demand Forecast", "Customer"
WEEK = column("Date", "Week Start")


def kpi(
    name: str,
    value: dict,
    context: dict,
    spark: tuple | None,
    yoy: tuple | None,
    qoq: tuple | None,
    yoy_label: str = "YoY · prior year",
    up_is_good: bool = True,
) -> dict:
    """yoy/qoq: (text measure, numeric measure) or None when the comparison does not exist."""
    return {
        "name": name,
        "value": value,
        "context": context,
        "spark": spark,
        "yoy": yoy,
        "qoq": qoq,
        "yoy_label": yoy_label,
        "up_is_good": up_is_good,
    }


def panel(title: str, visual: dict, *, wide: bool = False, h: int = 320, filters: list | None = None) -> dict:
    return {"title": title, "visual": visual, "wide": wide, "h": h, "filters": filters}


def m(entity: str, name: str) -> dict:
    return measure(entity, name)


PAGES = [
    {
        "name": "sales",
        "title": "Sales performance",
        "subtitle": "Commercial performance · selected year · Contoso order lines on the customer, product and store "
        "versions valid on each order date",
        "slicers": [
            (column("Date", "Year"), [2023]),
            (column("Store", "Store Country"), None),
            (column("Product", "Category"), None),
        ],
        "kpis": [
            kpi(
                "Net sales",
                m(S, "Net Sales"),
                m(S, "Year Label"),
                (WEEK, m(S, "Net Sales")),
                (m(S, "Net Sales YoY Text"), m(S, "Net Sales YoY %")),
                (m(S, "Net Sales QoQ Text"), m(S, "Net Sales QoQ %")),
            ),
            kpi(
                "Gross margin",
                m(S, "Gross Margin %"),
                m(S, "Year Label"),
                (WEEK, m(S, "Gross Margin %")),
                (m(S, "Margin YoY Text"), m(S, "Margin YoY Pts")),
                (m(S, "Margin QoQ Text"), m(S, "Margin QoQ Pts")),
            ),
            kpi(
                "Orders",
                m(S, "Orders"),
                m(S, "Year Label"),
                (WEEK, m(S, "Orders")),
                (m(S, "Orders YoY Text"), m(S, "Orders YoY %")),
                (m(S, "Orders QoQ Text"), m(S, "Orders QoQ %")),
            ),
            kpi(
                "Average order value",
                m(S, "Avg Order Value"),
                m(S, "Year Label"),
                (WEEK, m(S, "Avg Order Value")),
                (m(S, "AOV YoY Text"), m(S, "AOV YoY %")),
                (m(S, "AOV QoQ Text"), m(S, "AOV QoQ %")),
            ),
        ],
        "panels": [
            panel(
                "Monthly net sales · selected year vs prior year",
                chart(
                    "clusteredColumnChart",
                    {"Category": [column("Date", "Month")], "Y": [m(S, "Net Sales"), m(S, "Net Sales PY")]},
                    colors=[(m(S, "Net Sales"), BLUE), (m(S, "Net Sales PY"), GRAY)],
                    legend=True,
                    millions=True,
                ),
                wide=True,
                h=300,
            ),
            panel(
                "Net sales by category",
                chart(
                    "clusteredBarChart",
                    {"Category": [column("Product", "Category")], "Y": [m(S, "Net Sales")]},
                    colors=[(m(S, "Net Sales"), BLUE)],
                    labels=True,
                    millions=True,
                    sort=(m(S, "Net Sales"), "Descending"),
                ),
            ),
            panel(
                "Net sales by store country",
                chart(
                    "clusteredBarChart",
                    {"Category": [column("Store", "Store Country")], "Y": [m(S, "Net Sales")]},
                    colors=[(m(S, "Net Sales"), BLUE)],
                    labels=True,
                    millions=True,
                    sort=(m(S, "Net Sales"), "Descending"),
                ),
            ),
            panel(
                "Top products",
                chart(
                    "tableEx",
                    {
                        "Values": [
                            column("Product", "Product"),
                            column("Product", "Category"),
                            m(S, "Net Sales"),
                            m(S, "Units"),
                            m(S, "Gross Margin %"),
                        ]
                    },
                    sort=(m(S, "Net Sales"), "Descending"),
                    extra={
                        "columnFormatting": [
                            {
                                "properties": {
                                    "dataBars": {
                                        "positiveColor": color(BLUE),
                                        "negativeColor": color(RED),
                                        "axisColor": color(MUTED),
                                        "reverseDirection": lit(False),
                                        "hideText": lit(False),
                                    }
                                },
                                "selector": {"metadata": "Sales.Net Sales"},
                            }
                        ]
                    },
                ),
                wide=True,
                h=330,
            ),
        ],
    },
    {
        "name": "loyalty",
        "title": "Customers & loyalty",
        "subtitle": "Customer intelligence · 2024 · loyalty sign-ups resolved to customers with Snowflake Cortex; "
        "enrollment is a tracked change in the customer SCD2",
        "page_filters": [in_filter("year_2024", "Date", "Year", ["2024L"])],
        "slicers": [(column("Store", "Store Country"), None)],
        "kpis": [
            kpi(
                "Member share of sales",
                m(S, "Loyalty Member Sales %"),
                m(S, "Member Share Label"),
                (WEEK, m(S, "Loyalty Member Sales %")),
                None,
                (m(S, "Member Share QoQ Text"), m(S, "Member Share QoQ Pts")),
            ),
            kpi("Loyalty members", m(CU, "Loyalty Members"), m(CU, "Members Label"), None, None, None),
            kpi(
                "Member net sales",
                m(S, "Member Net Sales"),
                m(S, "Member Net Sales Label"),
                (WEEK, m(S, "Member Net Sales")),
                None,
                (m(S, "Member Sales QoQ Text"), m(S, "Member Sales QoQ %")),
            ),
            kpi(
                "Customers who bought",
                m(S, "Customers"),
                m(S, "Year Label"),
                (WEEK, m(S, "Customers")),
                (m(S, "Customers YoY Text"), m(S, "Customers YoY %")),
                (m(S, "Customers QoQ Text"), m(S, "Customers QoQ %")),
            ),
        ],
        "panels": [
            panel(
                "Member share of net sales by month · membership on the order date",
                chart(
                    "clusteredColumnChart",
                    {"Category": [column("Date", "Month")], "Y": [m(S, "Loyalty Member Sales %")]},
                    colors=[(m(S, "Loyalty Member Sales %"), BLUE)],
                    labels=True,
                ),
                wide=True,
                h=300,
            ),
            panel(
                "Customers by continent",
                chart(
                    "clusteredBarChart",
                    {"Category": [column(CU, "Continent")], "Y": [m(S, "Customers")]},
                    colors=[(m(S, "Customers"), BLUE)],
                    labels=True,
                    sort=(m(S, "Customers"), "Descending"),
                ),
                filters=[in_filter("no_blank_continent", CU, "Continent", [], negate=True, null=True)],
            ),
            panel(
                "Customers by age band",
                chart(
                    "clusteredColumnChart",
                    {"Category": [column(CU, "Age Band")], "Y": [m(S, "Customers")]},
                    colors=[(m(S, "Customers"), BLUE)],
                    labels=True,
                ),
            ),
            panel(
                "Member sales by customer country",
                chart(
                    "clusteredBarChart",
                    {"Category": [column(CU, "Country")], "Y": [m(S, "Member Net Sales")]},
                    colors=[(m(S, "Member Net Sales"), BLUE)],
                    labels=True,
                    millions=True,
                    sort=(m(S, "Member Net Sales"), "Descending"),
                ),
                filters=[in_filter("no_blank_country", CU, "Country", [], negate=True, null=True)],
            ),
            panel(
                "Customer versions by change source",
                chart(
                    "tableEx",
                    {"Values": [column(CU, "Change Source"), m(CU, "Customer Versions")]},
                    sort=(m(CU, "Customer Versions"), "Descending"),
                ),
            ),
        ],
    },
    {
        "name": "reviews",
        "title": "Review intelligence",
        "subtitle": "Customer feedback · all languages · aspects and sentiment extracted by an LLM, kept only when the "
        "evidence is in the text",
        "slicers": [(column(R, "Language"), None)],
        "kpis": [
            kpi(
                "Average rating",
                m(R, "Avg Rating"),
                m(R, "Rating Label"),
                (WEEK, m(R, "Avg Rating")),
                None,
                (m(R, "Rating QoQ Text"), m(R, "Rating QoQ %")),
            ),
            kpi(
                "Negative mention share",
                m(RA, "Negative Share"),
                m(RA, "Sentiment Label"),
                (WEEK, m(RA, "Negative Share")),
                None,
                (m(RA, "Negative Share QoQ Text"), m(RA, "Negative Share QoQ Pts")),
                up_is_good=False,
            ),
            kpi(
                "Reviews",
                m(R, "Review Count"),
                m(R, "Review Period Label"),
                (WEEK, m(R, "Review Count")),
                None,
                (m(R, "Reviews QoQ Text"), m(R, "Reviews QoQ %")),
            ),
            kpi(
                "Tied to one product",
                m(R, "Product Match %"),
                m(R, "Match Label"),
                (WEEK, m(R, "Product Match %")),
                None,
                (m(R, "Match QoQ Text"), m(R, "Match QoQ Pts")),
            ),
        ],
        "panels": [
            panel(
                "Aspect mentions · positive vs negative",
                chart(
                    "barChart",
                    {"Category": [column(RA, "Aspect")], "Y": [m(RA, "Positive Mentions"), m(RA, "Negative Mentions")]},
                    colors=[(m(RA, "Positive Mentions"), BLUE), (m(RA, "Negative Mentions"), RED)],
                    legend=True,
                ),
            ),
            panel(
                "Net sentiment · aspect × language",
                chart(
                    "pivotTable",
                    {
                        "Rows": [column(RA, "Aspect")],
                        "Columns": [column(R, "Language")],
                        "Values": [m(RA, "Net Sentiment")],
                    },
                    extra={
                        "values": [
                            {
                                "properties": {"backColor": heat_rule(m(RA, "Net Sentiment"))},
                                "selector": {
                                    "data": [{"dataViewWildcard": {"matchingOption": 1}}],
                                    "metadata": "Review Aspects.Net Sentiment",
                                },
                            }
                        ]
                    },
                ),
            ),
            panel(
                "Rating distribution",
                chart(
                    "clusteredColumnChart",
                    {"Category": [column(R, "Rating")], "Y": [m(R, "Review Count")]},
                    colors=[(m(R, "Review Count"), BLUE)],
                    labels=True,
                ),
            ),
            panel(
                "Negative mentions by product category",
                chart(
                    "clusteredBarChart",
                    {"Category": [column("Product", "Category")], "Y": [m(RA, "Negative Mentions")]},
                    colors=[(m(RA, "Negative Mentions"), RED)],
                    labels=True,
                    sort=(m(RA, "Negative Mentions"), "Descending"),
                ),
                filters=[in_filter("no_blank_category", "Product", "Category", [], negate=True, null=True)],
            ),
            panel(
                "Review linkage method · how each review was tied to an order line",
                chart(
                    "clusteredBarChart",
                    {"Category": [column(R, "Match Method")], "Y": [m(R, "Review Count")]},
                    colors=[(m(R, "Review Count"), BLUE)],
                    labels=True,
                    sort=(m(R, "Review Count"), "Descending"),
                ),
                wide=True,
                h=280,
            ),
        ],
    },
    {
        "name": "forecast",
        "title": "Demand forecast",
        "subtitle": "LightGBM · eight weeks ahead · 26-week out-of-time holdout · weekly units per store region × "
        "category (Fabric notebook)",
        "slicers": [],
        "kpis": [
            kpi("Forecast error · LightGBM", m(FB, "WAPE LightGBM"), m(FB, "Holdout Label"), None, None, None),
            kpi("Error removed", m(FB, "Error Reduction Pts"), m(FB, "Error Reduction Label"), None, None, None),
            kpi("Seasonal naive error", m(FB, "WAPE Seasonal Naive"), m(FB, "Naive Label"), None, None, None),
            kpi(
                "Units, next 8 weeks",
                m(DF, "Forecast Units Next 8 Weeks"),
                m(DF, "Forecast Window Label"),
                (column(DF, "Week"), m(DF, "Forecast Units Next 8 Weeks")),
                (m(DF, "Forecast YoY Text"), m(DF, "Forecast YoY %")),
                None,
                yoy_label="YoY · same weeks",
            ),
        ],
        "panels": [
            panel(
                "Holdout · actual units vs eight-week-ahead forecasts",
                chart(
                    "lineChart",
                    {
                        "Category": [column(FB, "Week")],
                        "Y": [m(FB, "Backtest Actual"), m(FB, "Backtest LightGBM"), m(FB, "Backtest Seasonal Naive")],
                    },
                    colors=[
                        (m(FB, "Backtest Actual"), ACTUAL),
                        (m(FB, "Backtest LightGBM"), BLUE),
                        (m(FB, "Backtest Seasonal Naive"), GRAY),
                    ],
                    legend=True,
                ),
                wide=True,
                h=320,
            ),
            panel(
                "Forecast error by store region",
                chart(
                    "clusteredBarChart",
                    {"Category": [column(FB, "Region")], "Y": [m(FB, "WAPE LightGBM"), m(FB, "WAPE Seasonal Naive")]},
                    colors=[(m(FB, "WAPE LightGBM"), BLUE), (m(FB, "WAPE Seasonal Naive"), GRAY)],
                    labels=True,
                    legend=True,
                ),
            ),
            panel(
                "Forecast units · next eight weeks",
                chart(
                    "clusteredColumnChart",
                    {"Category": [column(DF, "Week")], "Y": [m(DF, "Forecast Units Next 8 Weeks")]},
                    colors=[(m(DF, "Forecast Units Next 8 Weeks"), BLUE)],
                    labels=True,
                ),
            ),
        ],
    },
    {
        "name": "guide",
        "title": "Information & rules",
        "subtitle": "How the report is built, what each measure means and how the comparisons work",
        "guide": True,
        "height": 930,
        "slicers": [],
        "kpis": [],
        "panels": [],
    },
]

# ── layout ───────────────────────────────────────────────────────────────────────────────────────────────────────
KPI_Y, KPI_H = 150, 252


def kpi_box(i: int) -> tuple[int, int, int, int]:
    w = (CW - 3 * GAP) // 4
    return (CX + i * (w + GAP), KPI_Y, w, KPI_H)


def layout_panels(panels: list[dict]) -> tuple[list[tuple[int, int, int, int]], int]:
    """Wide panels take the full width, the others pair up in two columns; returns positions and page height."""
    y = KPI_Y + KPI_H + 52
    half = (CW - GAP) // 2
    out, pending = [], None
    for p in panels:
        if p["wide"]:
            if pending is not None:
                y += pending + GAP
                pending = None
            out.append((CX, y, CW, p["h"]))
            y += p["h"] + GAP
        elif pending is None:
            out.append((CX, y, half, p["h"]))
            pending = p["h"]
        else:
            out.append((CX + half + GAP, y, half, p["h"]))
            y += max(pending, p["h"]) + GAP
            pending = None
    if pending is not None:
        y += pending + GAP
    return out, y + 40


def slicer_positions(page: dict) -> list[tuple[int, int, int, int]]:
    n = len(page["slicers"])
    w = 170
    return [(1260 - (n - i) * w - (n - 1 - i) * 10, 4, w, 50) for i in range(n)]


def nav_slot(i: int) -> tuple[int, int, int, int]:
    return (12, 122 + i * 44 + (40 if i >= ANALYTICS_PAGES else 0), SIDEBAR - 24, 38)


def page_height(spec: dict) -> int:
    return spec.get("height") or layout_panels(spec["panels"])[1]


# ── theme ────────────────────────────────────────────────────────────────────────────────────────────────────────


def theme() -> dict:
    axis = {
        "labelColor": {"solid": {"color": MUTED}},
        "titleColor": {"solid": {"color": MUTED}},
        "fontSize": 9,
        "gridlineColor": {"solid": {"color": LINE}},
        "gridlineStyle": "solid",
        "showAxisTitle": False,
    }
    return {
        "name": THEME_NAME,
        "dataColors": [BLUE, GRAY, RED, GOOD, _P["extra"]],
        "background": BG,
        "foreground": INK,
        "tableAccent": LINE,
        "good": GOOD,
        "neutral": MUTED,
        "bad": BAD,
        "textClasses": {
            "callout": {"fontFace": "Segoe UI Semibold", "color": INK, "fontSize": 24},
            "title": {"fontFace": "Segoe UI Semibold", "color": INK, "fontSize": 11},
            "header": {"fontFace": "Segoe UI Semibold", "color": INK, "fontSize": 10},
            "label": {"fontFace": "Segoe UI", "color": MUTED, "fontSize": 9},
        },
        "visualStyles": {
            "*": {
                "*": {
                    "background": [{"show": False}],
                    "border": [{"show": False}],
                    "dropShadow": [{"show": False}],
                    "visualHeader": [{"show": False}],
                    "title": [{"show": False}],
                    "categoryAxis": [axis],
                    "valueAxis": [axis],
                    "legend": [{"labelColor": {"solid": {"color": MUTED}}, "fontSize": 9}],
                    "labels": [{"color": {"solid": {"color": MUTED}}, "fontSize": 9}],
                }
            },
            "tableEx": {
                "*": {
                    "grid": [
                        {
                            "gridVertical": False,
                            "gridHorizontal": True,
                            "gridHorizontalColor": {"solid": {"color": LINE}},
                            "rowPadding": 6,
                        }
                    ],
                    "columnHeaders": [
                        {
                            "fontColor": {"solid": {"color": MUTED}},
                            "backColor": {"solid": {"color": PANEL}},
                            "fontSize": 9,
                        }
                    ],
                    "values": [
                        {
                            "fontColorPrimary": {"solid": {"color": INK}},
                            "backColorPrimary": {"solid": {"color": PANEL}},
                            "fontColorSecondary": {"solid": {"color": INK}},
                            "backColorSecondary": {"solid": {"color": PANEL}},
                            "fontSize": 10,
                        }
                    ],
                    "total": [
                        {"fontColor": {"solid": {"color": INK}}, "backColor": {"solid": {"color": _P["total_bg"]}}}
                    ],
                }
            },
            "pivotTable": {
                "*": {
                    "grid": [
                        {"gridVertical": False, "gridHorizontalColor": {"solid": {"color": LINE}}, "rowPadding": 8}
                    ],
                    "columnHeaders": [
                        {"fontColor": {"solid": {"color": MUTED}}, "backColor": {"solid": {"color": PANEL}}}
                    ],
                    "rowHeaders": [{"fontColor": {"solid": {"color": INK}}, "backColor": {"solid": {"color": PANEL}}}],
                    "values": [
                        {
                            "fontColorPrimary": {"solid": {"color": INK}},
                            "backColorPrimary": {"solid": {"color": PANEL}},
                            "backColorSecondary": {"solid": {"color": PANEL}},
                            "fontSize": 10,
                        }
                    ],
                    "subTotals": [
                        {"fontColor": {"solid": {"color": INK}}, "backColor": {"solid": {"color": _P["total_bg"]}}}
                    ],
                }
            },
            "slicer": {
                "*": {
                    "background": [{"show": True, "color": {"solid": {"color": PANEL}}, "transparency": 0}],
                    "border": [{"show": True, "color": {"solid": {"color": LINE}}, "radius": 6}],
                }
            },
            "page": {"*": {"outspace": [{"color": {"solid": {"color": BG}}}]}},
        },
    }


# ── backgrounds ──────────────────────────────────────────────────────────────────────────────────────────────────

ICONS = {
    "bars": '<path d="M3 3v18h18M7 16v-5m5 5V7m5 9v-8"/>',
    "users": '<circle cx="9" cy="8" r="3"/><path d="M2 20v-2a7 7 0 0 1 14 0v2M17 5a3 3 0 0 1 0 6m2 3a5 5 0 0 1 3 5"/>',
    "chat": '<path d="M21 11a8 8 0 0 1-8 8H4l2-4a8 8 0 1 1 15-4Z"/>',
    "trend": '<path d="m3 17 6-6 4 4 8-9m-6 0h6v6"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
}

GUIDE_STEPS = [
    (
        "01 / MODEL",
        "dbt in Snowflake",
        "Keeps SCD Type 2 history right when changes arrive late or out of order; "
        "every order line joins the versions valid on its order date.",
    ),
    (
        "02 / ENRICH",
        "Snowflake Cortex",
        "Resolves messy loyalty sign-ups to customers and reads reviews in four languages, inside the pipeline.",
    ),
    (
        "03 / SERVE",
        "Microsoft Fabric",
        "Mirrors the governed tables into OneLake, forecasts demand with LightGBM and serves this Direct Lake report.",
    ),
]

GUIDE_TERMS = [
    (
        "Net sales",
        "Net amount in US dollars on each order line. Each line uses the customer, product and store "
        "versions valid on its order date (SCD Type 2), so history is never restated.",
    ),
    (
        "Gross margin and order value",
        "Gross margin = (net sales − cost) / net sales. Orders = distinct order "
        "numbers; average order value = net sales / orders.",
    ),
    (
        "YoY · prior year",
        "The same dates one year earlier, capped at the last sale date: 2024 has sales only "
        "through April 20, so the prior year stops there too.",
    ),
    (
        "QoQ · prior quarter",
        "The last quarter in the selection against the one before it, over the same number "
        "of days, so a partial quarter is never compared with a full one.",
    ),
    (
        "Member share of sales",
        "Net sales made while the customer was a loyalty member on the order date (the "
        "customer version valid then), divided by all net sales.",
    ),
    (
        "Entity resolution",
        "Loyalty sign-ups are matched to existing customers by embeddings and fuzzy keys, with "
        "an LLM judge for ambiguous pairs: 98.9% resolved with 0 wrong links on the labeled test months.",
    ),
    (
        "Review aspects",
        "An LLM extracts aspects and their sentiment in a JSON schema; an aspect is kept only when "
        "its evidence is found in the review text. Negative share = negative mentions / all mentions.",
    ),
    (
        "Product and order match",
        "A review is tied to one product by a grounded order number or product "
        "mention; order match ties it to the exact order.",
    ),
    (
        "Forecast error (WAPE)",
        "Sum of absolute errors / actual units, eight weeks ahead, over a 26-week "
        "out-of-time holdout, per store region × category.",
    ),
    ("Seasonal naive", "The baseline the model has to beat: the forecast is the same week one year earlier."),
    (
        "Colors",
        "Blue is the data, gray the prior year or a baseline; green and red only for good and bad changes, "
        "always with an arrow. Positive vs negative mentions use blue vs red, which color-blind readers can tell "
        "apart.",
    ),
    (
        "Data and scope",
        "Contoso V2 order lines (SQLBI, MIT); loyalty sign-ups and reviews are synthetic with a "
        "known ground truth. The report reads the tables mirrored from Snowflake live, through Direct Lake.",
    ),
]


def guide_html() -> str:
    steps = "".join(f'<div class="step"><small>{k}</small><b>{t}</b><span>{x}</span></div>' for k, t, x in GUIDE_STEPS)
    terms = "".join(f'<div class="term"><b>{t}</b><span>{x}</span></div>' for t, x in GUIDE_TERMS)
    return (
        f'<div class="guide"><div class="gpanel"><div class="gt">Solution at a glance</div>'
        f'<div class="steps">{steps}</div></div>'
        f'<div class="gpanel"><div class="gt">Metric reference</div><div class="terms">{terms}</div></div></div>'
    )


def background_html(page: dict, positions: list, height: int) -> str:
    nav = []
    for i, (name, label, icon) in enumerate(NAV):
        x, y, w, h = nav_slot(i)
        active = name == page["name"]
        style = f"left:{x}px;top:{y}px;width:{w}px;height:{h}px;" + (
            f"background:{_P['accent_bg']};color:{_P['accent_fg']};" if active else ""
        )
        nav.append(
            f'<div class="nav" style="{style}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{ICONS[icon]}</svg>'
            f"<span>{label}</span></div>"
        )
    cards = []
    for i, k in enumerate(page["kpis"]):
        x, y, w, h = kpi_box(i)
        primary = " primary" if i == 0 else ""
        spark = "" if k["spark"] else '<div class="nospark">Trend not applicable</div>'
        rows = []
        for j, (label, comp) in enumerate([(k["yoy_label"], k["yoy"]), ("QoQ · prior quarter", k["qoq"])]):
            dash = "" if comp else "<b>—</b>"
            rows.append(f'<div class="cmp" style="top:{196 + j * 24}px"><span>{label}</span>{dash}</div>')
        cards.append(
            f'<div class="kpi{primary}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px">'
            f'<div class="kname">{k["name"]}</div>{spark}<div class="sep"></div>{"".join(rows)}</div>'
        )
    panels = []
    for p, (x, y, w, h) in zip(page["panels"], positions, strict=True):
        panels.append(
            f'<div class="panel" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px">'
            f'<div class="pt">{p["title"]}</div></div>'
        )
    slots = "".join(
        f'<div class="slot" style="left:{x}px;top:{y + 2}px;width:{w}px;height:{h - 4}px"></div>'
        for x, y, w, h in slicer_positions(page)
    )
    crumb = next(label for n, label, _ in NAV if n == page["name"])
    section = "Knowledge" if page.get("guide") else "Analytics"
    knowledge_y = nav_slot(ANALYTICS_PAGES)[1] - 22
    note_y = KPI_Y + KPI_H + 14
    note = (
        '<div class="note">YoY compares the same dates one year earlier. QoQ compares the last quarter in the '
        "selection with the one\nbefore, over the same number of days. — = no comparison for this measure.</div>"
        if page["kpis"]
        else ""
    )
    body = guide_html() if page.get("guide") else ""
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:{W}px;height:{height}px;overflow:hidden;position:relative;background:{BG};color:{INK};
  font-family:'Segoe UI','Inter',-apple-system,'Helvetica Neue',Arial,sans-serif}}
.side{{position:absolute;left:0;top:0;width:{SIDEBAR}px;height:{height}px;background:{SIDE};border-right:1px solid {LINE}}}
.brand{{position:absolute;left:20px;top:22px;display:flex;gap:11px;align-items:center;font-weight:700;font-size:15px}}
.brand .logo{{background:{_P["logo_bg"]};color:{_P["logo_fg"]};border-radius:9px;padding:8px;font-size:12px}}
.brand small{{display:block;font-size:10px;font-weight:400;color:{MUTED}}}
.eyebrow{{position:absolute;left:22px;top:98px;font-size:9px;letter-spacing:1.5px;color:{MUTED};font-weight:700}}
.nav{{position:absolute;border-radius:7px;display:flex;align-items:center;gap:10px;padding:0 10px;color:{MUTED};font-size:12.5px}}
.nav svg{{width:17px;height:17px;flex:none}}
.foot{{position:absolute;left:20px;bottom:18px;right:16px;border-top:1px solid {LINE};padding-top:12px;font-size:11px;color:{INK}}}
.foot small{{display:block;color:{MUTED}}}
.head{{position:absolute;left:{SIDEBAR}px;right:0;top:0;height:{HEADER}px;background:{SIDE};border-bottom:1px solid {LINE}}}
.crumb{{position:absolute;left:{CX}px;top:20px;font-size:13px;color:{MUTED}}}
.crumb b{{color:{INK};font-weight:600}}
.slot{{position:absolute;border-radius:6px;background:{PANEL};border:1px solid {LINE}}}
h1{{position:absolute;left:{CX}px;top:76px;font-size:27px;letter-spacing:-.8px;font-weight:700}}
.sub{{position:absolute;left:{CX}px;top:114px;width:{CW}px;font-size:12px;color:{MUTED};white-space:nowrap;overflow:hidden;
  text-overflow:ellipsis}}
.kpi,.panel{{position:absolute;background:{PANEL};border:1px solid {LINE};border-radius:10px}}
.kpi.primary{{border-top:2px solid {BLUE}}}
.kname{{position:absolute;left:0;right:0;top:14px;text-align:center;font-size:13px;font-weight:600}}
.nospark{{position:absolute;left:16px;right:16px;top:150px;border-bottom:1px dashed {LINE};padding-bottom:6px;font-size:11px;
  color:{MUTED}}}
.sep{{position:absolute;left:16px;right:16px;top:190px;border-top:1px solid {LINE}}}
.cmp{{position:absolute;left:16px;right:16px;display:flex;justify-content:space-between;font-size:11.5px;color:{MUTED}}}
.cmp b{{color:{MUTED};font-weight:600}}
.note{{position:absolute;left:{CX}px;top:{note_y}px;font-size:11px;color:{MUTED}}}
.pt{{position:absolute;left:18px;top:15px;font-size:14px;font-weight:600}}
.src{{position:absolute;left:{CX}px;bottom:16px;font-size:10.5px;color:{MUTED}}}
.guide{{position:absolute;left:{CX}px;top:150px;width:{CW}px;display:grid;gap:16px}}
.gpanel{{background:{PANEL};border:1px solid {LINE};border-radius:10px;padding:16px 18px 18px}}
.gt{{font-size:14px;font-weight:600;margin-bottom:12px}}
.steps{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}}
.step{{border:1px solid {LINE};border-radius:8px;padding:12px 14px;display:grid;gap:3px}}
.step small{{font-size:10px;letter-spacing:1px;color:{BLUE};font-weight:700}}.step b{{font-size:13px}}
.step span,.term span{{font-size:11.5px;color:{MUTED};line-height:1.45}}
.terms{{display:grid;grid-template-columns:1fr 1fr;column-gap:28px}}
.term{{border-top:1px solid {LINE};padding:11px 0 12px;display:grid;gap:3px}}.term b{{font-size:12.5px}}
</style></head><body>
<div class="side"><div class="brand"><span class="logo">RA</span><span>Retail AI<small>Lakehouse analytics</small></span></div>
<div class="eyebrow">ANALYTICS</div><div class="eyebrow" style="top:{knowledge_y}px">KNOWLEDGE</div>{"".join(nav)}
<div class="foot">Snowflake · Microsoft Fabric<small>Power BI · Direct Lake</small></div></div>
<div class="head"></div><div class="crumb">{section} / <b>{crumb}</b></div>{slots}
<h1>{page["title"]}</h1><div class="sub">{page["subtitle"]}</div>
{"".join(cards)}
{note}
{"".join(panels)}{body}
<div class="src">Live Direct Lake model over tables mirrored from Snowflake · Contoso V2 (SQLBI, MIT)</div>
</body></html>"""


def render_backgrounds(target: Path) -> None:
    from playwright.sync_api import sync_playwright  # noqa: PLC0415 (only for rendering)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        for spec in PAGES:
            positions, _ = layout_panels(spec["panels"])
            height = page_height(spec)
            page = browser.new_page(viewport={"width": W, "height": height}, device_scale_factor=2)
            page.set_content(background_html(spec, positions, height))
            page.wait_for_timeout(200)
            page.screenshot(path=str(target / f"bg_{spec['name']}.png"))
            page.close()
        browser.close()


# ── PBIR files ───────────────────────────────────────────────────────────────────────────────────────────────────


def page_visuals(spec: dict) -> list[dict]:
    out = [container("nav", nav_slot(i), nav_button(name)) for i, (name, _l, _i) in enumerate(NAV)]
    for (field, default), pos in zip(spec["slicers"], slicer_positions(spec), strict=True):
        v = container("slc", pos, slicer(field))
        if default:
            entity, prop = field["Column"]["Expression"]["SourceRef"]["Entity"], field["Column"]["Property"]
            f = in_filter("default", entity, prop, [f"{d}L" for d in default])["filter"]
            v["visual"]["objects"]["general"] = [{"properties": {"filter": {"filter": f}}}]
        out.append(v)
    for i, k in enumerate(spec["kpis"]):
        x, y, w, _h = kpi_box(i)
        out.append(
            container("kv", (x + 8, y + 34, w - 16, 58), text_value(k["value"], 30 if i == 0 else 26, bold=True))
        )
        out.append(container("kc", (x + 8, y + 92, w - 16, 40), text_value(k["context"], 10, MUTED)))
        if k["spark"]:
            out.append(container("ks", (x + 4, y + 118, w - 8, 74), sparkline(*k["spark"])))
        for j, comp in enumerate([k["yoy"], k["qoq"]]):
            if comp:
                text_m, num_m = comp
                out.append(
                    container(
                        "kd",
                        (x + w - 118, y + 190 + j * 24, 110, 26),
                        text_value(text_m, 10, sign_color(num_m, k["up_is_good"]), bold=True),
                    )
                )
    positions, _height = layout_panels(spec["panels"])
    for p, (x, y, w, h) in zip(spec["panels"], positions, strict=True):
        out.append(container("viz", (x + 10, y + 40, w - 20, h - 48), p["visual"], p["filters"]))
    return out


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--no-render", action="store_true")
    args = a.parse_args()
    resources = OUT / "StaticResources" / "RegisteredResources"
    keep = {f.name: f.read_bytes() for f in resources.glob("bg_*.png")} if resources.exists() else {}
    if OUT.exists():
        shutil.rmtree(OUT)
    d = OUT / "definition"
    resources.mkdir(parents=True)

    def write(path: Path, obj: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")

    if args.no_render:
        for name, data in keep.items():
            (resources / name).write_bytes(data)
    else:
        render_backgrounds(resources)
    write(resources / f"{THEME_NAME}.json", theme())
    write(
        OUT / ".platform",
        {
            "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
            "metadata": {
                "type": "Report",
                "displayName": DISPLAY_NAME,
                "description": "Sales, loyalty (entity resolution), review intelligence and demand forecast",
            },
            "config": {"version": "2.0", "logicalId": LOGICAL_ID},
        },
    )
    write(
        OUT / "definition.pbir",
        {
            "$schema": f"{SCHEMA}Properties/2.0.0/schema.json",
            "version": "4.0",
            "datasetReference": {"byPath": {"path": "../Retail Lakehouse.SemanticModel"}},
        },
    )
    write(d / "version.json", {"$schema": f"{SCHEMA}/versionMetadata/1.0.0/schema.json", "version": "2.0.0"})
    items = [{"name": f"bg_{p['name']}.png", "path": f"bg_{p['name']}.png", "type": "Image"} for p in PAGES]
    items.append({"name": f"{THEME_NAME}.json", "path": f"{THEME_NAME}.json", "type": "CustomTheme"})
    write(
        d / "report.json",
        {
            "$schema": f"{SCHEMA}/report/3.0.0/schema.json",
            "themeCollection": {
                "baseTheme": {
                    "name": "CY24SU10",
                    "reportVersionAtImport": VERSION_AT_IMPORT,
                    "type": "SharedResources",
                },
                "customTheme": {
                    "name": f"{THEME_NAME}.json",
                    "reportVersionAtImport": VERSION_AT_IMPORT,
                    "type": "RegisteredResources",
                },
            },
            "resourcePackages": [{"name": "RegisteredResources", "type": "RegisteredResources", "items": items}],
            "settings": {"useStylableVisualContainerHeader": True, "defaultDrillFilterOtherVisuals": True},
        },
    )
    write(
        d / "pages" / "pages.json",
        {
            "$schema": f"{SCHEMA}/pagesMetadata/1.0.0/schema.json",
            "pageOrder": [p["name"] for p in PAGES],
            "activePageName": PAGES[0]["name"],
        },
    )
    total = 0
    for spec in PAGES:
        height = page_height(spec)
        bg = f"bg_{spec['name']}.png"
        page = {
            "$schema": f"{SCHEMA}/page/2.0.0/schema.json",
            "name": spec["name"],
            "displayName": spec["title"],
            "displayOption": "FitToWidth",
            "height": height,
            "width": W,
            "objects": {
                "background": [
                    {
                        "properties": {
                            "image": {
                                "image": {
                                    "name": lit(bg),
                                    "url": {
                                        "expr": {
                                            "ResourcePackageItem": {
                                                "PackageName": "RegisteredResources",
                                                "PackageType": 1,
                                                "ItemName": bg,
                                            }
                                        }
                                    },
                                    "scaling": lit("Fit"),
                                }
                            },
                            "transparency": lit(0),
                        }
                    }
                ],
                "outspace": [{"properties": {"color": color(BG)}}],
            },
        }
        if spec.get("page_filters"):
            page["filterConfig"] = {"filters": spec["page_filters"]}
        write(d / "pages" / spec["name"] / "page.json", page)
        visuals = page_visuals(spec)
        total += len(visuals)
        for v in visuals:
            write(d / "pages" / spec["name"] / "visuals" / v["name"] / "visual.json", v)
    print(f"{DISPLAY_NAME} written: {len(PAGES)} pages, {total} visuals")
    if THEME == "dark":
        subprocess.run(
            [sys.executable, __file__, *sys.argv[1:]], env=os.environ | {"REPORT_THEME": "light"}, check=True
        )


if __name__ == "__main__":
    main()
