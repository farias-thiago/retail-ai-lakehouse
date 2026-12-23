"""Generate the Power BI report (PBIR format) in fabric/workspace/Retail Lakehouse.Report from a short spec.

The report is code: pages and visuals are declared below, and the generated files are committed so a diff shows
what changed. fabric-cicd rebinds the byPath dataset reference to the deployed semantic model.

    python fabric/report_builder.py
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

OUT = Path(__file__).parent / "workspace" / "Retail Lakehouse.Report"
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition"
W, H = 1280, 720


def measure(entity: str, name: str) -> dict:
    return {"Measure": {"Expression": {"SourceRef": {"Entity": entity}}, "Property": name}}


def column(entity: str, name: str) -> dict:
    return {"Column": {"Expression": {"SourceRef": {"Entity": entity}}, "Property": name}}


def projection(field: dict) -> dict:
    kind = "Measure" if "Measure" in field else "Column"
    entity = field[kind]["Expression"]["SourceRef"]["Entity"]
    prop = field[kind]["Property"]
    return {"field": field, "queryRef": f"{entity}.{prop}", "nativeQueryRef": prop}


def literal(text: str) -> dict:
    return {"expr": {"Literal": {"Value": "'" + text.replace("'", "''") + "'"}}}


def visual(
    name: str,
    kind: str,
    pos: tuple[int, int, int, int],
    roles: dict[str, list[dict]],
    title: str | None,
    sort: dict | None = None,
    exclude_blank: tuple[str, str] | None = None,
) -> dict:
    x, y, w, h = pos
    query = {"queryState": {role: {"projections": [projection(f) for f in fields]} for role, fields in roles.items()}}
    if sort:
        query["sortDefinition"] = {"sort": [{"field": sort["field"], "direction": sort.get("direction", "Descending")}]}
    v = {
        "$schema": f"{SCHEMA}/visualContainer/2.0.0/schema.json",
        "name": name,
        "position": {"x": x, "y": y, "z": 0, "width": w, "height": h},
        "visual": {"visualType": kind, "query": query, "drillFilterOtherVisuals": True},
    }
    if title:
        v["visual"]["visualContainerObjects"] = {
            "title": [{"properties": {"show": {"expr": {"Literal": {"Value": "true"}}}, "text": literal(title)}}]
        }
    if exclude_blank:
        entity, prop = exclude_blank
        v["filterConfig"] = {
            "filters": [
                {
                    "name": f"{name}_no_blank",
                    "field": column(entity, prop),
                    "type": "Advanced",
                    "filter": {
                        "Version": 2,
                        "From": [{"Name": "t", "Entity": entity, "Type": 0}],
                        "Where": [
                            {
                                "Condition": {
                                    "Not": {
                                        "Expression": {
                                            "In": {
                                                "Expressions": [
                                                    {
                                                        "Column": {
                                                            "Expression": {"SourceRef": {"Source": "t"}},
                                                            "Property": prop,
                                                        }
                                                    }
                                                ],
                                                "Values": [[{"Literal": {"Value": "null"}}]],
                                            }
                                        }
                                    }
                                }
                            }
                        ],
                    },
                }
            ]
        }
    return v


def textbox(name: str, pos: tuple[int, int, int, int], text: str, size: int = 20, bold: bool = True) -> dict:
    x, y, w, h = pos
    return {
        "$schema": f"{SCHEMA}/visualContainer/2.0.0/schema.json",
        "name": name,
        "position": {"x": x, "y": y, "z": 0, "width": w, "height": h},
        "visual": {
            "visualType": "textbox",
            "objects": {
                "general": [
                    {
                        "properties": {
                            "paragraphs": [
                                {
                                    "textRuns": [
                                        {
                                            "value": text,
                                            "textStyle": {
                                                "fontSize": f"{size}pt",
                                                "fontWeight": "bold" if bold else "normal",
                                            },
                                        }
                                    ]
                                }
                            ]
                        }
                    }
                ]
            },
        },
    }


def year_filter(year: int) -> dict:
    return {
        "filters": [
            {
                "name": f"year_{year}",
                "field": column("Date", "Year"),
                "type": "Categorical",
                "filter": {
                    "Version": 2,
                    "From": [{"Name": "d", "Entity": "Date", "Type": 0}],
                    "Where": [
                        {
                            "Condition": {
                                "In": {
                                    "Expressions": [
                                        {"Column": {"Expression": {"SourceRef": {"Source": "d"}}, "Property": "Year"}}
                                    ],
                                    "Values": [[{"Literal": {"Value": f"{year}L"}}]],
                                }
                            }
                        }
                    ],
                },
            }
        ]
    }


def cards(prefix: str, items: list[tuple[str, str]], y: int = 70) -> list[dict]:
    w = (W - 40 - 20 * (len(items) - 1)) // len(items)
    return [
        visual(f"{prefix}card{i}", "card", (20 + i * (w + 20), y, w, 110), {"Values": [measure(e, m)]}, None)
        for i, (e, m) in enumerate(items)
    ]


PAGES = [
    {
        "name": "sales",
        "title": "Sales",
        "subtitle": "Contoso order lines from Snowflake, mirrored to OneLake; each line points at the customer, "
        "product and store versions valid on its order date",
        "visuals": cards(
            "s",
            [("Sales", "Net Sales"), ("Sales", "Orders"), ("Sales", "Gross Margin %"), ("Sales", "Avg Order Value")],
        )
        + [
            visual(
                "s_trend",
                "clusteredColumnChart",
                (20, 200, 760, 250),
                {"Category": [column("Date", "Year")], "Y": [measure("Sales", "Net Sales")]},
                "Net sales by year (2024 through April 20)",
            ),
            visual(
                "s_country",
                "clusteredBarChart",
                (800, 200, 460, 250),
                {"Category": [column("Store", "Store Country")], "Y": [measure("Sales", "Net Sales")]},
                "Net sales by store country",
                {"field": measure("Sales", "Net Sales")},
            ),
            visual(
                "s_category",
                "clusteredBarChart",
                (20, 470, 620, 230),
                {"Category": [column("Product", "Category")], "Y": [measure("Sales", "Net Sales")]},
                "Net sales by category",
                {"field": measure("Sales", "Net Sales")},
            ),
            visual(
                "s_age",
                "clusteredColumnChart",
                (660, 470, 600, 230),
                {"Category": [column("Customer", "Age Band")], "Y": [measure("Sales", "Customers")]},
                "Customers by age band (birth dates stay in Snowflake)",
            ),
        ],
    },
    {
        "name": "loyalty",
        "title": "Customers and loyalty (2024)",
        "subtitle": "Loyalty sign-ups resolved to customers with Snowflake Cortex (embeddings + LLM judge); enrollment "
        "is a tracked change in the customer SCD2, so sales before and after it fall on different versions",
        "filters": year_filter(2024),
        "visuals": cards(
            "l",
            [
                ("Customer", "Golden Customers from Sign-ups"),
                ("Sales", "Loyalty Member Sales %"),
                ("Sales", "Customers"),
                ("Customer", "Customer Versions"),
            ],
        )
        + [
            visual(
                "l_trend",
                "clusteredColumnChart",
                (20, 200, 760, 500),
                {
                    "Category": [column("Date", "Year Month")],
                    "Series": [column("Customer", "Loyalty Member")],
                    "Y": [measure("Sales", "Net Sales")],
                },
                "Net sales by month, split by loyalty membership on the order date",
            ),
            visual(
                "l_source",
                "tableEx",
                (800, 200, 460, 500),
                {"Values": [column("Customer", "Change Source"), measure("Customer", "Customer Versions")]},
                "Customer versions by what opened them",
            ),
        ],
    },
    {
        "name": "reviews",
        "title": "Review intelligence",
        "subtitle": "Reviews in English, Spanish, French and German; aspects, sentiment, order number and product "
        "extracted by an LLM, kept only when the evidence appears in the text",
        "visuals": cards(
            "r",
            [
                ("Reviews", "Review Count"),
                ("Reviews", "Avg Rating"),
                ("Review Aspects", "Net Sentiment"),
                ("Reviews", "Product Match %"),
            ],
        )
        + [
            visual(
                "r_aspect",
                "clusteredBarChart",
                (20, 200, 600, 250),
                {"Category": [column("Review Aspects", "Aspect")], "Y": [measure("Review Aspects", "Net Sentiment")]},
                "Net sentiment by aspect",
                {"field": measure("Review Aspects", "Net Sentiment"), "direction": "Ascending"},
            ),
            visual(
                "r_matrix",
                "pivotTable",
                (640, 200, 620, 250),
                {
                    "Rows": [column("Review Aspects", "Aspect")],
                    "Columns": [column("Reviews", "Language")],
                    "Values": [measure("Review Aspects", "Net Sentiment")],
                },
                "Net sentiment by aspect and language",
            ),
            visual(
                "r_neg",
                "clusteredBarChart",
                (20, 470, 600, 230),
                {"Category": [column("Product", "Category")], "Y": [measure("Review Aspects", "Negative Mentions")]},
                "Negative mentions by product category (reviews tied to a product)",
                {"field": measure("Review Aspects", "Negative Mentions")},
                exclude_blank=("Product", "Category"),
            ),
            visual(
                "r_method",
                "clusteredBarChart",
                (640, 470, 620, 230),
                {"Category": [column("Reviews", "Match Method")], "Y": [measure("Reviews", "Review Count")]},
                "How each review was tied to an order line",
                {"field": measure("Reviews", "Review Count")},
            ),
        ],
    },
    {
        "name": "forecast",
        "title": "Demand forecast",
        "subtitle": "Weekly units per store region x category, eight weeks ahead; LightGBM against a seasonal naive on "
        "a 26-week out-of-time holdout (Fabric notebook)",
        "visuals": cards(
            "f",
            [
                ("Forecast Backtest", "WAPE LightGBM"),
                ("Forecast Backtest", "WAPE Seasonal Naive"),
                ("Demand Forecast", "Forecast Units Next 8 Weeks"),
            ],
        )
        + [
            visual(
                "f_backtest",
                "lineChart",
                (20, 200, 1240, 270),
                {
                    "Category": [column("Forecast Backtest", "Week")],
                    "Y": [
                        measure("Forecast Backtest", "Backtest Actual"),
                        measure("Forecast Backtest", "Backtest LightGBM"),
                        measure("Forecast Backtest", "Backtest Seasonal Naive"),
                    ],
                },
                "Holdout weeks: actual units vs eight-week-ahead forecasts",
            ),
            visual(
                "f_region",
                "pivotTable",
                (20, 490, 600, 210),
                {
                    "Rows": [column("Forecast Backtest", "Region")],
                    "Values": [
                        measure("Forecast Backtest", "WAPE LightGBM"),
                        measure("Forecast Backtest", "WAPE Seasonal Naive"),
                    ],
                },
                "Backtest error by region",
            ),
            visual(
                "f_next",
                "clusteredColumnChart",
                (640, 490, 620, 210),
                {
                    "Category": [column("Demand Forecast", "Week")],
                    "Series": [column("Demand Forecast", "Region")],
                    "Y": [measure("Demand Forecast", "Forecast Units Next 8 Weeks")],
                },
                "Forecast units, next eight weeks",
            ),
        ],
    },
]


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    d = OUT / "definition"
    (d / "pages").mkdir(parents=True)

    def write(path: Path, obj: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")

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
    write(
        d / "report.json",
        {
            "$schema": f"{SCHEMA}/report/3.0.0/schema.json",
            "themeCollection": {
                "baseTheme": {
                    "name": "CY24SU10",
                    "reportVersionAtImport": {"visual": "2.0.0", "report": "3.0.0", "page": "2.0.0"},
                    "type": "SharedResources",
                }
            },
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
    for p in PAGES:
        page = {
            "$schema": f"{SCHEMA}/page/2.0.0/schema.json",
            "name": p["name"],
            "displayName": p["title"],
            "displayOption": "FitToPage",
            "height": H,
            "width": W,
        }
        if "filters" in p:
            page["filterConfig"] = p["filters"]
        write(d / "pages" / p["name"] / "page.json", page)
        visuals = [
            textbox(f"{p['name']}_title", (20, 2, 1240, 46), p["title"], 18),
            textbox(f"{p['name']}_sub", (20, 40, 1240, 26), p["subtitle"], 10, False),
            *p["visuals"],
        ]
        for v in visuals:
            write(d / "pages" / p["name"] / "visuals" / v["name"] / "visual.json", v)
    print(f"report written: {sum(len(p['visuals']) for p in PAGES)} visuals on {len(PAGES)} pages")


if __name__ == "__main__":
    main()
