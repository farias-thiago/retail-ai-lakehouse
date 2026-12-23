"""Generate the Power BI report (PBIR format) in fabric/workspace/Retail Lakehouse.Report.

The report is code. Each page is declared once (KPI tiles, panels, slicers) and that declaration drives both:
  - the page background: HTML rendered to a 2x PNG (navigation rail, header, gradient KPI tiles, rounded panels with
    their titles), the usual technique for designed Power BI reports;
  - the visuals placed on top of it, transparent, styled by a dark custom theme (RetailDark.json).
Series colors come from a palette validated for color-vision deficiency and contrast on the dark surface
(purple, cyan, pink, amber, green); prior-year and baseline series use a neutral lavender gray.

    python fabric/report_builder.py              # writes the PBIR files and renders the backgrounds
    python fabric/report_builder.py --no-render  # PBIR only (keeps the committed PNGs)
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

OUT = Path(__file__).parent / "workspace" / "Retail Lakehouse.Report"
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition"
W, H = 1280, 720
VERSION_AT_IMPORT = {"visual": "2.0.0", "report": "3.0.0", "page": "2.0.0"}

# Surfaces and inks (dark).
BG = "#0B0E1A"
PANEL = "#141830"
PANEL_LINE = "#252B4D"
INK = "#EEF0FA"
INK_DIM = "#A3A9CC"
INK_FAINT = "#6E7499"
GRID = "#262C4A"
# Categorical series, in fixed order (validated: scripts/validate_palette.js --mode dark --surface #151933).
# One color per meaning, the same on every page (validated all-pairs: --pairs all, dark surface #141830):
#   purple = money · cyan = volume and counts (incl. positive mentions, forecast units) · amber = rates and scores
#   pink = negative and error · lavender gray = baseline (prior year, seasonal naive) · white = actual values
PURPLE, CYAN, AMBER, PINK = "#8B5CF6", "#0891B2", "#D97706", "#DB2777"
MONEY, VOLUME, RATE, NEGATIVE = PURPLE, CYAN, AMBER, PINK
NEUTRAL = "#5B6189"  # prior year, baselines
ACTUAL = "#E2E5F5"  # observed values
# Power BI web font lists (a bare "Segoe UI Semibold" falls back to a serif font off Windows).
FONT_SEMIBOLD = "'Segoe UI Semibold', wf_segoe-ui_semibold, helvetica, arial, sans-serif"
# KPI tile gradients (decorative, not data encoding).
TILE = {
    "money": ("#5B21B6", "#8B5CF6"),
    "volume": ("#0E5F78", "#0891B2"),
    "rate": ("#92400E", "#D97706"),
    "negative": ("#9D174D", "#DB2777"),
    "baseline": ("#2E3356", "#5B6189"),
}

# Navigation rail: one entry per page, in order.
NAV = [
    ("sales", "Sales", "bars"),
    ("loyalty", "Customers", "users"),
    ("reviews", "Reviews", "chat"),
    ("forecast", "Forecast", "trend"),
]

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


# ── visuals ──────────────────────────────────────────────────────────────────────────────────────────────────────

_seq = {"n": 0}


def _name(prefix: str) -> str:
    _seq["n"] += 1
    return f"{prefix}{_seq['n']:02d}"


def container(prefix: str, pos: tuple, visual: dict, filters: list | None = None) -> dict:
    x, y, w, h = pos
    v = {
        "$schema": f"{SCHEMA}/visualContainer/2.0.0/schema.json",
        "name": _name(prefix),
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
    series_colors: dict | None = None,
    labels: bool = False,
    sort=None,
    legend: bool | None = None,
    extra: dict | None = None,
    millions: bool = False,
) -> dict:
    query = {"queryState": {r: {"projections": [projection(f) for f in fs]} for r, fs in roles.items()}}
    if sort:
        field, direction = sort
        query["sortDefinition"] = {"sort": [{"field": field, "direction": direction}]}
    objects: dict = {}
    if series_colors:
        objects["dataPoint"] = [
            {"properties": {"fill": color(c)}, "selector": {"metadata": ref(f)}} for f, c in series_colors
        ]
        if len(series_colors) == 1:
            # Single series: also set the visual's default color (what Power BI writes when the color is picked in
            # the UI); the per-series selector alone is not applied to every single-series chart.
            objects["dataPoint"].insert(0, {"properties": {"defaultColor": color(series_colors[0][1])}})
    if labels:
        props = {"show": lit(True), "color": color(INK_DIM), "fontSize": lit(8)}
        if millions:
            props |= {"labelDisplayUnits": lit(1000000), "labelPrecision": lit(1)}
        objects["labels"] = [{"properties": props}]
    if millions:
        objects["valueAxis"] = [{"properties": {"labelDisplayUnits": lit(1000000)}}]
    if kind in ("clusteredBarChart", "barChart"):
        objects["categoryAxis"] = [{"properties": {"maxMarginFactor": lit(45)}}]
    if legend is not None:
        objects["legend"] = [{"properties": {"show": lit(legend), "position": lit("TopRight")}}]
    if extra:
        objects.update(extra)
    v = {"visualType": kind, "query": query, "drillFilterOtherVisuals": True}
    if objects:
        v["objects"] = objects
    return v


def card(field: dict, size: int, ink: str = "#FFFFFF") -> dict:
    return {
        "visualType": "card",
        "query": {"queryState": {"Values": {"projections": [projection(field)]}}},
        "objects": {
            "labels": [{"properties": {"color": color(ink), "fontSize": lit(size), "fontFamily": lit(FONT_SEMIBOLD)}}],
            "categoryLabels": [{"properties": {"show": lit(False)}}],
            "wordWrap": [{"properties": {"show": lit(True)}}],
        },
    }


def slicer(field: dict) -> dict:
    return {
        "visualType": "slicer",
        "query": {"queryState": {"Values": {"projections": [projection(field)]}}},
        "objects": {
            "data": [{"properties": {"mode": lit("Dropdown")}}],
            "header": [{"properties": {"show": lit(True), "fontColor": color(INK_DIM), "textSize": lit(8)}}],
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


def heat_rule(field: dict, low: str, mid: str, high: str) -> dict:
    """Diverging background: low ← neutral 0 → high (sentiment)."""
    return {
        "expr": {
            "FillRule": {
                "Input": field,
                "FillRule": {
                    "linearGradient3": {
                        "min": {"color": {"Literal": {"Value": f"'{low}'"}}},
                        "mid": {"color": {"Literal": {"Value": f"'{mid}'"}}, "value": {"Literal": {"Value": "0D"}}},
                        "max": {"color": {"Literal": {"Value": f"'{high}'"}}},
                        "nullColoringStrategy": {"strategy": {"Literal": {"Value": "'asZero'"}}},
                    }
                },
            }
        }
    }


# ── pages ────────────────────────────────────────────────────────────────────────────────────────────────────────
# Grid: rail 0-64, content 80-1268. Header 0-64. KPI row 76-166. Panels from 178.

S = "Sales"


def tiles(specs: list[tuple]) -> list[dict]:
    """specs: (label, value field, sub field, gradient) -> tile geometry for the background and the visuals."""
    n = len(specs)
    w = (1188 - 12 * (n - 1)) // n
    return [
        {"label": lab, "value": val, "sub": sub, "grad": g, "pos": (80 + i * (w + 12), 76, w, 90)}
        for i, (lab, val, sub, g) in enumerate(specs)
    ]


def panel(title: str, pos: tuple, visual: dict, filters: list | None = None, note: str = "") -> dict:
    return {"title": title, "pos": pos, "visual": visual, "filters": filters, "note": note}


MONTH = column("Date", "Month")

PAGES = [
    {
        "name": "sales",
        "title": "Sales performance",
        "subtitle": "Contoso order lines from Snowflake, mirrored to OneLake · each line on the customer, product and "
        "store versions valid on its order date",
        "slicers": [
            (column("Date", "Year"), [2023]),
            (column("Store", "Store Country"), None),
            (column("Product", "Category"), None),
        ],
        "tiles": tiles(
            [
                ("Net sales", measure(S, "Net Sales"), measure(S, "Net Sales vs PY"), "money"),
                ("Gross margin", measure(S, "Gross Margin %"), measure(S, "Gross Margin vs PY"), "rate"),
                ("Orders", measure(S, "Orders"), measure(S, "Orders vs PY"), "volume"),
                ("Average order value", measure(S, "Avg Order Value"), measure(S, "Avg Order Value vs PY"), "money"),
            ]
        ),
        "panels": [
            panel(
                "Net sales by month · selected year vs prior year",
                (80, 178, 740, 262),
                chart(
                    "clusteredColumnChart",
                    {"Category": [MONTH], "Y": [measure(S, "Net Sales"), measure(S, "Net Sales PY")]},
                    series_colors=[(measure(S, "Net Sales"), MONEY), (measure(S, "Net Sales PY"), NEUTRAL)],
                    legend=True,
                    millions=True,
                ),
            ),
            panel(
                "Net sales by category",
                (832, 178, 436, 262),
                chart(
                    "clusteredBarChart",
                    {"Category": [column("Product", "Category")], "Y": [measure(S, "Net Sales")]},
                    series_colors=[(measure(S, "Net Sales"), MONEY)],
                    labels=True,
                    millions=True,
                    sort=(measure(S, "Net Sales"), "Descending"),
                ),
            ),
            panel(
                "Top products",
                (80, 452, 740, 256),
                chart(
                    "tableEx",
                    {
                        "Values": [
                            column("Product", "Product"),
                            column("Product", "Category"),
                            measure(S, "Net Sales"),
                            measure(S, "Units"),
                            measure(S, "Gross Margin %"),
                        ]
                    },
                    sort=(measure(S, "Net Sales"), "Descending"),
                    extra={
                        "columnFormatting": [
                            {
                                "properties": {
                                    "dataBars": {
                                        "positiveColor": color(MONEY),
                                        "negativeColor": color(NEGATIVE),
                                        "axisColor": color(INK_FAINT),
                                        "reverseDirection": lit(False),
                                        "hideText": lit(False),
                                    }
                                },
                                "selector": {"metadata": "Sales.Net Sales"},
                            }
                        ]
                    },
                ),
            ),
            panel(
                "Net sales by store country",
                (832, 452, 436, 256),
                chart(
                    "clusteredBarChart",
                    {"Category": [column("Store", "Store Country")], "Y": [measure(S, "Net Sales")]},
                    series_colors=[(measure(S, "Net Sales"), MONEY)],
                    labels=True,
                    millions=True,
                    sort=(measure(S, "Net Sales"), "Descending"),
                ),
            ),
        ],
    },
    {
        "name": "loyalty",
        "title": "Customers & loyalty",
        "subtitle": "2024 · loyalty sign-ups resolved to customers with Snowflake Cortex (embeddings + LLM judge); "
        "enrollment is a tracked change in the customer SCD2",
        "page_filters": [in_filter("year_2024", "Date", "Year", ["2024L"])],
        "slicers": [(column("Store", "Store Country"), None)],
        "tiles": tiles(
            [
                (
                    "Loyalty members",
                    measure("Customer", "Loyalty Members"),
                    measure("Customer", "Members Label"),
                    "volume",
                ),
                (
                    "Member share of sales",
                    measure(S, "Loyalty Member Sales %"),
                    measure(S, "Member Share Label"),
                    "rate",
                ),
                ("Member net sales", measure(S, "Member Net Sales"), measure(S, "Member Net Sales Label"), "money"),
                ("Customers who bought", measure(S, "Customers"), measure(S, "Customers vs PY"), "volume"),
            ]
        ),
        "panels": [
            panel(
                "Member share of net sales by month (membership on the order date)",
                (80, 178, 740, 262),
                chart(
                    "clusteredColumnChart",
                    {"Category": [MONTH], "Y": [measure(S, "Loyalty Member Sales %")]},
                    series_colors=[(measure(S, "Loyalty Member Sales %"), RATE)],
                    labels=True,
                ),
            ),
            panel(
                "Customers by continent",
                (832, 178, 436, 262),
                chart(
                    "clusteredBarChart",
                    {"Category": [column("Customer", "Continent")], "Y": [measure(S, "Customers")]},
                    series_colors=[(measure(S, "Customers"), VOLUME)],
                    labels=True,
                    sort=(measure(S, "Customers"), "Descending"),
                ),
                filters=[in_filter("no_blank_continent", "Customer", "Continent", [], negate=True, null=True)],
            ),
            panel(
                "Customers by age band",
                (80, 452, 360, 256),
                chart(
                    "clusteredColumnChart",
                    {"Category": [column("Customer", "Age Band")], "Y": [measure(S, "Customers")]},
                    series_colors=[(measure(S, "Customers"), VOLUME)],
                    labels=True,
                ),
            ),
            panel(
                "What opened each customer version",
                (452, 452, 368, 256),
                chart(
                    "tableEx",
                    {"Values": [column("Customer", "Change Source"), measure("Customer", "Customer Versions")]},
                    sort=(measure("Customer", "Customer Versions"), "Descending"),
                ),
            ),
            panel(
                "Member sales by customer country",
                (832, 452, 436, 256),
                chart(
                    "clusteredBarChart",
                    {"Category": [column("Customer", "Country")], "Y": [measure(S, "Member Net Sales")]},
                    series_colors=[(measure(S, "Member Net Sales"), MONEY)],
                    labels=True,
                    millions=True,
                    sort=(measure(S, "Member Net Sales"), "Descending"),
                ),
                filters=[in_filter("no_blank_country", "Customer", "Country", [], negate=True, null=True)],
            ),
        ],
    },
    {
        "name": "reviews",
        "title": "Review intelligence",
        "subtitle": "Reviews in English, Spanish, French and German · aspects and sentiment extracted by an LLM, "
        "kept only when the evidence is in the text",
        "slicers": [(column("Reviews", "Language"), None)],
        "tiles": tiles(
            [
                ("Reviews", measure("Reviews", "Review Count"), measure("Reviews", "Reviews Label"), "volume"),
                ("Average rating", measure("Reviews", "Avg Rating"), measure("Reviews", "Rating Label"), "rate"),
                (
                    "Negative mentions",
                    measure("Review Aspects", "Negative Mentions"),
                    measure("Review Aspects", "Sentiment Label"),
                    "negative",
                ),
                (
                    "Tied to one product",
                    measure("Reviews", "Product Match %"),
                    measure("Reviews", "Match Label"),
                    "rate",
                ),
            ]
        ),
        "panels": [
            panel(
                "Aspect mentions · positive vs negative",
                (80, 178, 560, 262),
                chart(
                    "barChart",
                    {
                        "Category": [column("Review Aspects", "Aspect")],
                        "Y": [
                            measure("Review Aspects", "Positive Mentions"),
                            measure("Review Aspects", "Negative Mentions"),
                        ],
                    },
                    series_colors=[
                        (measure("Review Aspects", "Positive Mentions"), VOLUME),
                        (measure("Review Aspects", "Negative Mentions"), NEGATIVE),
                    ],
                    legend=True,
                ),
            ),
            panel(
                "Net sentiment · aspect × language",
                (652, 178, 616, 262),
                chart(
                    "pivotTable",
                    {
                        "Rows": [column("Review Aspects", "Aspect")],
                        "Columns": [column("Reviews", "Language")],
                        "Values": [measure("Review Aspects", "Net Sentiment")],
                    },
                    extra={
                        "values": [
                            {
                                "properties": {
                                    "backColor": {
                                        "solid": {
                                            "color": heat_rule(
                                                measure("Review Aspects", "Net Sentiment"), NEGATIVE, "#2A2F4E", VOLUME
                                            )
                                        }
                                    }
                                },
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
                (80, 452, 400, 256),
                chart(
                    "clusteredColumnChart",
                    {"Category": [column("Reviews", "Rating")], "Y": [measure("Reviews", "Review Count")]},
                    series_colors=[(measure("Reviews", "Review Count"), VOLUME)],
                    labels=True,
                ),
            ),
            panel(
                "How each review was tied to an order line",
                (492, 452, 388, 256),
                chart(
                    "clusteredBarChart",
                    {"Category": [column("Reviews", "Match Method")], "Y": [measure("Reviews", "Review Count")]},
                    series_colors=[(measure("Reviews", "Review Count"), VOLUME)],
                    labels=True,
                    sort=(measure("Reviews", "Review Count"), "Descending"),
                ),
            ),
            panel(
                "Negative mentions by product category",
                (892, 452, 376, 256),
                chart(
                    "clusteredBarChart",
                    {
                        "Category": [column("Product", "Category")],
                        "Y": [measure("Review Aspects", "Negative Mentions")],
                    },
                    series_colors=[(measure("Review Aspects", "Negative Mentions"), NEGATIVE)],
                    labels=True,
                    sort=(measure("Review Aspects", "Negative Mentions"), "Descending"),
                ),
                filters=[in_filter("no_blank_category", "Product", "Category", [], negate=True, null=True)],
            ),
        ],
    },
    {
        "name": "forecast",
        "title": "Demand forecast",
        "subtitle": "Weekly units per store region × category, eight weeks ahead · LightGBM against a seasonal naive "
        "on a 26-week out-of-time holdout (Fabric notebook)",
        "slicers": [],
        "tiles": tiles(
            [
                (
                    "Forecast error · LightGBM",
                    measure("Forecast Backtest", "WAPE LightGBM"),
                    measure("Forecast Backtest", "Holdout Label"),
                    "negative",
                ),
                (
                    "Forecast error · seasonal naive",
                    measure("Forecast Backtest", "WAPE Seasonal Naive"),
                    measure("Forecast Backtest", "Naive Label"),
                    "baseline",
                ),
                (
                    "Error removed",
                    measure("Forecast Backtest", "Error Reduction Pts"),
                    measure("Forecast Backtest", "Error Reduction Label"),
                    "rate",
                ),
                (
                    "Units, next 8 weeks",
                    measure("Demand Forecast", "Forecast Units Next 8 Weeks"),
                    measure("Demand Forecast", "Forecast vs Last Year"),
                    "volume",
                ),
            ]
        ),
        "panels": [
            panel(
                "Holdout weeks · actual units vs eight-week-ahead forecasts",
                (80, 178, 1188, 262),
                chart(
                    "lineChart",
                    {
                        "Category": [column("Forecast Backtest", "Week")],
                        "Y": [
                            measure("Forecast Backtest", "Backtest Actual"),
                            measure("Forecast Backtest", "Backtest LightGBM"),
                            measure("Forecast Backtest", "Backtest Seasonal Naive"),
                        ],
                    },
                    series_colors=[
                        (measure("Forecast Backtest", "Backtest Actual"), ACTUAL),
                        (measure("Forecast Backtest", "Backtest LightGBM"), VOLUME),
                        (measure("Forecast Backtest", "Backtest Seasonal Naive"), NEUTRAL),
                    ],
                    legend=True,
                ),
            ),
            panel(
                "Forecast error by store region",
                (80, 452, 560, 256),
                chart(
                    "clusteredBarChart",
                    {
                        "Category": [column("Forecast Backtest", "Region")],
                        "Y": [
                            measure("Forecast Backtest", "WAPE LightGBM"),
                            measure("Forecast Backtest", "WAPE Seasonal Naive"),
                        ],
                    },
                    series_colors=[
                        (measure("Forecast Backtest", "WAPE LightGBM"), NEGATIVE),
                        (measure("Forecast Backtest", "WAPE Seasonal Naive"), NEUTRAL),
                    ],
                    labels=True,
                    legend=True,
                ),
            ),
            panel(
                "Forecast units, next eight weeks (all regions)",
                (652, 452, 616, 256),
                chart(
                    "columnChart",
                    {
                        "Category": [column("Demand Forecast", "Week")],
                        "Y": [measure("Demand Forecast", "Forecast Units Next 8 Weeks")],
                    },
                    series_colors=[(measure("Demand Forecast", "Forecast Units Next 8 Weeks"), VOLUME)],
                    labels=True,
                ),
            ),
        ],
    },
]

# ── theme ────────────────────────────────────────────────────────────────────────────────────────────────────────


def theme() -> dict:
    axis = {
        "labelColor": {"solid": {"color": INK_DIM}},
        "titleColor": {"solid": {"color": INK_FAINT}},
        "fontSize": 8,
        "gridlineColor": {"solid": {"color": GRID}},
        "gridlineStyle": "dotted",
    }
    return {
        "name": "RetailDark",
        "dataColors": [MONEY, VOLUME, RATE, NEGATIVE, NEUTRAL],
        "background": BG,
        "foreground": INK,
        "tableAccent": "#4A5180",
        "good": VOLUME,
        "neutral": AMBER,
        "bad": PINK,
        "textClasses": {
            "callout": {"fontFace": "Segoe UI Semibold", "color": INK, "fontSize": 24},
            "title": {"fontFace": "Segoe UI Semibold", "color": INK, "fontSize": 11},
            "header": {"fontFace": "Segoe UI Semibold", "color": INK, "fontSize": 10},
            "label": {"fontFace": "Segoe UI", "color": INK_DIM, "fontSize": 9},
        },
        "visualStyles": {
            "*": {
                "*": {
                    "background": [{"show": False}],
                    "border": [{"show": False}],
                    "dropShadow": [{"show": False}],
                    "visualHeader": [{"show": False}],
                    "title": [{"show": False}],
                    "categoryAxis": [{**axis, "showAxisTitle": False}],
                    "valueAxis": [{**axis, "showAxisTitle": False}],
                    "legend": [{"labelColor": {"solid": {"color": INK_DIM}}, "fontSize": 8}],
                    "labels": [{"color": {"solid": {"color": INK_DIM}}, "fontSize": 8}],
                }
            },
            "tableEx": {
                "*": {
                    "grid": [
                        {
                            "gridVertical": False,
                            "gridHorizontal": True,
                            "gridHorizontalColor": {"solid": {"color": GRID}},
                            "rowPadding": 4,
                        }
                    ],
                    "columnHeaders": [
                        {
                            "fontColor": {"solid": {"color": INK_DIM}},
                            "backColor": {"solid": {"color": PANEL}},
                            "fontSize": 8,
                        }
                    ],
                    "values": [
                        {
                            "fontColorPrimary": {"solid": {"color": INK}},
                            "backColorPrimary": {"solid": {"color": PANEL}},
                            "fontColorSecondary": {"solid": {"color": INK}},
                            "backColorSecondary": {"solid": {"color": "#181D38"}},
                            "fontSize": 9,
                        }
                    ],
                    "total": [{"fontColor": {"solid": {"color": INK}}, "backColor": {"solid": {"color": "#1C2244"}}}],
                }
            },
            "pivotTable": {
                "*": {
                    "grid": [
                        {"gridVertical": False, "gridHorizontalColor": {"solid": {"color": GRID}}, "rowPadding": 6}
                    ],
                    "columnHeaders": [
                        {"fontColor": {"solid": {"color": INK_DIM}}, "backColor": {"solid": {"color": PANEL}}}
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
                        {"fontColor": {"solid": {"color": INK}}, "backColor": {"solid": {"color": "#1C2244"}}}
                    ],
                }
            },
            "slicer": {
                "*": {
                    "background": [{"show": True, "color": {"solid": {"color": PANEL}}, "transparency": 0}],
                    "border": [{"show": True, "color": {"solid": {"color": PANEL_LINE}}, "radius": 8}],
                }
            },
            "page": {"*": {"outspace": [{"color": {"solid": {"color": BG}}}]}},
        },
    }


# ── backgrounds ──────────────────────────────────────────────────────────────────────────────────────────────────

ICONS = {
    "bars": '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5"/>'
    '<path d="M16 4.5a3.5 3.5 0 0 1 0 7M18.5 14.8c1.7.8 2.8 2.6 3.2 5.2"/>',
    "chat": '<path d="M21 12a8 8 0 0 1-11.8 7L3 21l2-5.6A8 8 0 1 1 21 12z"/>',
    "trend": '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
}


def svg_icon(name: str, color_: str, size: int = 20) -> str:
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color_}" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>'
    )


def nav_slot(i: int) -> tuple[int, int, int, int]:
    return (10, 96 + i * 64, 44, 52)


def background_html(page: dict) -> str:
    rail = []
    for i, (name, label, icon) in enumerate(NAV):
        x, y, w, h = nav_slot(i)
        active = name == page["name"]
        style = f"left:{x}px;top:{y}px;width:{w}px;height:{h}px;" + (
            "background:#2A3163;border:1px solid #3B4380;box-shadow:0 6px 18px rgba(0,0,0,.35);" if active else ""
        )
        ink = "#FFFFFF" if active else INK_FAINT
        rail.append(
            f'<div class="nav" style="{style}">{svg_icon(icon, ink)}<span style="color:{ink}">{label}</span></div>'
        )
    tiles_html = []
    for t in page["tiles"]:
        x, y, w, h = t["pos"]
        a, b = TILE[t["grad"]]
        tiles_html.append(
            f'<div class="tile" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;'
            f'background:linear-gradient(135deg,{a} 0%,{b} 100%);">'
            f'<div class="tl">{t["label"]}</div><div class="glow"></div></div>'
        )
    panels_html = []
    for p in page["panels"]:
        x, y, w, h = p["pos"]
        panels_html.append(
            f'<div class="panel" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;">'
            f'<div class="pt"><i></i>{p["title"]}</div></div>'
        )
    slicer_boxes = "".join(
        f'<div class="slot" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;"></div>'
        for x, y, w, h in slicer_positions(page)
    )
    head, _, tail = page["title"].partition(" ")
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:{W}px;height:{H}px;overflow:hidden;font-family:'Segoe UI','Inter','Helvetica Neue',Arial,sans-serif;
  background:radial-gradient(900px 420px at 92% -10%,rgba(110,116,170,.16),transparent 60%),
             radial-gradient(700px 380px at 10% 110%,rgba(110,116,170,.10),transparent 60%),{BG};position:relative}}
.rail{{position:absolute;left:0;top:0;width:64px;height:{H}px;background:#0F1328;border-right:1px solid {PANEL_LINE}}}
.logo{{position:absolute;left:14px;top:16px;width:36px;height:36px;border-radius:10px;
  background:#252B4D;border:1px solid #3B4380;color:#fff;font:700 13px/36px 'Segoe UI',sans-serif;
  text-align:center;letter-spacing:.5px}}
.nav{{position:absolute;border-radius:12px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px}}
.nav span{{font-size:8px;font-weight:600;letter-spacing:.3px}}
.h1{{position:absolute;left:80px;top:12px;color:{INK};font-size:22px;font-weight:700;letter-spacing:-.3px}}
.h1 b{{color:#C9CDE8;font-weight:500}}
.sub{{position:absolute;left:80px;top:42px;width:820px;color:{INK_FAINT};font-size:10px;white-space:nowrap;
  overflow:hidden;text-overflow:ellipsis}}
.tile{{position:absolute;border-radius:14px;overflow:hidden;box-shadow:0 8px 24px rgba(0,0,0,.35)}}
.tile .tl{{position:absolute;left:0;right:0;top:10px;text-align:center;color:rgba(255,255,255,.86);font-size:10px;
  font-weight:700;letter-spacing:1.2px;text-transform:uppercase}}
.tile .glow{{position:absolute;right:-30px;top:-40px;width:140px;height:140px;border-radius:50%;
  background:rgba(255,255,255,.10)}}
.panel{{position:absolute;border-radius:14px;background:{PANEL};border:1px solid {PANEL_LINE};
  box-shadow:0 8px 24px rgba(0,0,0,.25)}}
.pt{{position:absolute;left:16px;top:11px;color:{INK};font-size:12px;font-weight:600;display:flex;align-items:center;gap:8px}}
.pt i{{display:inline-block;width:6px;height:14px;border-radius:3px;background:#4A5180}}
.slot{{position:absolute;border-radius:10px;background:{PANEL};border:1px solid {PANEL_LINE}}}
.foot{{position:absolute;right:14px;bottom:3px;color:#4A5078;font-size:8px}}
</style></head><body>
<div class="rail"><div class="logo">RA</div>{"".join(rail)}</div>
<div class="h1">{head} <b>{tail}</b></div>
<div class="sub">{page["subtitle"]}</div>
{slicer_boxes}{"".join(tiles_html)}{"".join(panels_html)}
<div class="foot">Retail AI Lakehouse · Snowflake + Microsoft Fabric · built as code</div>
</body></html>"""


def slicer_positions(page: dict) -> list[tuple[int, int, int, int]]:
    n = len(page["slicers"])
    w, gap, right = 150, 10, 1268
    return [(right - (n - i) * w - (n - 1 - i) * gap, 10, w, 52) for i in range(n)]


def render_backgrounds(target: Path) -> None:
    from playwright.sync_api import sync_playwright  # noqa: PLC0415 (only for rendering)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=2)
        for spec in PAGES:
            page.set_content(background_html(spec))
            page.wait_for_timeout(200)
            page.screenshot(path=str(target / f"bg_{spec['name']}.png"))
        browser.close()


# ── PBIR files ───────────────────────────────────────────────────────────────────────────────────────────────────


def page_visuals(spec: dict) -> list[dict]:
    out = []
    for i, (name, _label, _icon) in enumerate(NAV):
        out.append(container("nav", nav_slot(i), nav_button(name)))
    for (field, default), pos in zip(spec["slicers"], slicer_positions(spec), strict=True):
        v = container("slc", pos, slicer(field))
        if default:
            prop = field["Column"]["Property"]
            entity = field["Column"]["Expression"]["SourceRef"]["Entity"]
            f = in_filter("default", entity, prop, [f"{d}L" for d in default])["filter"]
            v["visual"]["objects"]["general"] = [{"properties": {"filter": {"filter": f}}}]
        out.append(v)
    for t in spec["tiles"]:
        x, y, w, h = t["pos"]
        out.append(container("kpi", (x + 8, y + 24, w - 16, 42), card(t["value"], 22)))
        out.append(container("sub", (x + 8, y + 62, w - 16, 24), card(t["sub"], 9, "#F1EEFF")))
    for p in spec["panels"]:
        x, y, w, h = p["pos"]
        out.append(container("viz", (x + 10, y + 34, w - 20, h - 42), p["visual"], p["filters"]))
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
    write(resources / "RetailDark.json", theme())

    write(
        OUT / ".platform",
        {
            "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
            "metadata": {
                "type": "Report",
                "displayName": "Retail Lakehouse",
                "description": "Sales, loyalty (entity resolution), review intelligence and demand forecast",
            },
            "config": {"version": "2.0", "logicalId": "6f1b2c3d-4e5f-4a60-8b71-9c0d1e2f3a05"},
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
    items.append({"name": "RetailDark.json", "path": "RetailDark.json", "type": "CustomTheme"})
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
                    "name": "RetailDark.json",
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
    for spec in PAGES:
        bg = f"bg_{spec['name']}.png"
        page = {
            "$schema": f"{SCHEMA}/page/2.0.0/schema.json",
            "name": spec["name"],
            "displayName": spec["title"],
            "displayOption": "FitToPage",
            "height": H,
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
        for v in page_visuals(spec):
            write(d / "pages" / spec["name"] / "visuals" / v["name"] / "visual.json", v)
    n = sum(len(page_visuals(p)) for p in PAGES)
    print(f"report written: {len(PAGES)} pages, {n} visuals, {len(PAGES)} backgrounds")


if __name__ == "__main__":
    main()
