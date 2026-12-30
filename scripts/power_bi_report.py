"""Build and check the pages of the Power BI project (PBIR files).

    python scripts/power_bi_report.py build   write pages, visuals and theme
    python scripts/power_bi_report.py check   validate them with Microsoft's schemas (online)

Close Power BI Desktop first. "build" replaces the generated files, including any change made to them
in Desktop. The semantic model is only read, never written.
"""

import json
import re
import sys
import urllib.parse
import urllib.request
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "SegmentIQ.Report"
MODEL = ROOT / "SegmentIQ.SemanticModel" / "definition" / "tables"
SCHEMAS = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/"
THEME_SCHEMA = (
    "https://raw.githubusercontent.com/microsoft/powerbi-desktop-samples/main/"
    "Report%20Theme%20JSON%20Schema/reportThemeSchema-2.161.json"
)
# Desktop 2.161 writes report/3.5.0, which is not published. The closest published one is used.
UNPUBLISHED = {"report/3.5.0": "report/3.3.0"}
THEME = "SegmentIQ_Theme.json"
WIDTH, HEIGHT, MARGIN, GAP = 1280, 720, 24, 12
INK, MUTED, BLUE = "#1B2A41", "#5A6675", "#1F5FA8"
CREDIT = (
    "Data: Chen, D. (2012), Online Retail II, UCI Machine Learning Repository, CC BY 4.0. Adapted."
)
NOT_RFM = ["No customer ID", "No product order"]


# Expressions
def literal(value):
    if isinstance(value, bool):
        text = str(value).lower()
    elif isinstance(value, int):
        text = f"{value}L"
    elif isinstance(value, float):
        text = f"{value:g}D"
    elif value.startswith("datetime'"):
        text = value
    else:
        text = "'" + value.replace("'", "''") + "'"
    return {"Literal": {"Value": text}}


def props(**values):
    return {name: {"expr": literal(value)} for name, value in values.items()}


def color(value):
    return {"solid": {"color": {"expr": literal(value)}}}


def field(name, source=None):
    """'table[column]' or '[measure]' as a query expression."""
    table, prop = re.fullmatch(r"(\w*)\[(.+)\]", name).groups()
    reference = {"SourceRef": {"Source": source} if source else {"Entity": table or "fact_sales"}}
    return {"Column" if table else "Measure": {"Expression": reference, "Property": prop}}


def ref(name):
    table, prop = re.fullmatch(r"(\w*)\[(.+)\]", name).groups()
    return f"{table or 'fact_sales'}.{prop}"


def projection(name, label=None, fmt=None, active=False):
    item = {"field": field(name), "queryRef": ref(name), "nativeQueryRef": ref(name).split(".")[1]}
    if label:
        item["displayName"] = label
    if fmt:
        item["format"] = fmt
    if active:
        item["active"] = True
    return item


# Filters
def entity(name):
    return name.split("[")[0]


def container(key, name, kind, sources, condition, **extra):
    query = {"Version": 2, "From": sources, "Where": [{"Condition": condition}]}
    return {
        "name": key,
        "field": field(name),
        "type": kind,
        "filter": query,
        "howCreated": "User",
        **extra,
    }


def one_of(key, name, values, exclude=False):
    condition = {
        "In": {"Expressions": [field(name, "t")], "Values": [[literal(v)] for v in values]}
    }
    extra = {}
    if exclude:
        condition = {"Not": {"Expression": condition}}
        extra = {"objects": {"general": [{"properties": props(isInvertedSelectionMode=True)}]}}
    source = [{"Name": "t", "Entity": entity(name), "Type": 0}]
    return container(key, name, "Categorical", source, condition, **extra)


def at_least(key, name, low, high=None):
    def compare(kind, value):
        return {
            "Comparison": {
                "ComparisonKind": kind,
                "Left": field(name, "t"),
                "Right": literal(value),
            }
        }

    condition = compare(2, low)
    if high is not None:
        condition = {"And": {"Left": condition, "Right": compare(4, high)}}
    source = [{"Name": "t", "Entity": entity(name), "Type": 0}]
    return container(key, name, "Advanced", source, condition)


def top_n(key, name, measure, count):
    source = {"Name": "t", "Entity": entity(name), "Type": 0}
    query = {
        "Version": 2,
        "From": [source, {"Name": "m", "Entity": "fact_sales", "Type": 0}],
        "Select": [{**field(name, "t"), "Name": "field"}],
        "OrderBy": [{"Direction": 2, "Expression": field(measure, "m")}],
        "Top": count,
    }
    subquery = {"Name": "subquery", "Expression": {"Subquery": {"Query": query}}, "Type": 2}
    condition = {
        "In": {
            "Expressions": [field(name, "t")],
            "Table": {"SourceRef": {"Source": "subquery"}},
        }
    }
    return container(key, name, "TopN", [subquery, source], condition)


RFM_ONLY = one_of("rfm_segments", "dim_customer[segment]", NOT_RFM, exclude=True)
NEW_COHORTS = at_least("new_cohorts", "fact_cohort[cohort_month]", "datetime'2010-01-01T00:00:00'")


# Visuals
def visual(name, kind, box, roles, *, title=None, subtitle=None, alt, objects=None, sort=None,
           filters=()):  # fmt: skip
    header = {"general": [{"properties": props(altText=alt)}]}
    if title:
        header["title"] = [{"properties": props(show=True, text=title)}]
        header["subTitle"] = [{"properties": props(show=bool(subtitle), text=subtitle or "")}]
    body = {"visualType": kind}
    if roles:
        body["query"] = {"queryState": {r: {"projections": p} for r, p in roles.items()}}
        if sort:
            name_, direction = sort
            body["query"]["sortDefinition"] = {
                "sort": [{"field": field(name_), "direction": direction}],
                "isDefaultSort": False,
            }
    body |= {"objects": objects or {}, "visualContainerObjects": header}
    body["drillFilterOtherVisuals"] = True
    x, y, width, height = box
    result = {
        "$schema": SCHEMAS + "visualContainer/2.13.0/schema.json",
        "name": name,
        "position": {"x": x, "y": y, "z": 0, "height": height, "width": width, "tabOrder": 0},
        "visual": body,
    }
    if filters:
        result["filterConfig"] = {"filters": list(filters)}
    return result


def text(name, box, paragraphs, alt):
    runs = [
        {
            "textRuns": [
                {
                    "value": value,
                    "textStyle": {
                        "fontFamily": "Segoe UI Semibold" if bold else "Segoe UI",
                        "fontSize": f"{size}pt",
                        "color": INK if bold else MUTED,
                    },
                }
            ]
        }
        for value, size, bold in paragraphs
    ]
    return visual(
        name, "textbox", box, {}, alt=alt, objects={"general": [{"properties": {"paragraphs": runs}}]}
    )  # fmt: skip


def slicer(name, box, column, label, mode="Dropdown"):
    objects = {
        "data": [{"properties": props(mode=mode)}],
        "header": [{"properties": props(show=True, text=label)}],
    }
    if mode == "Dropdown":
        objects["selection"] = [{"properties": props(singleSelect=False)}]
    return visual(
        name, "slicer", box, {"Values": [projection(column, label, active=True)]},
        alt=f"Slicer: {label}", objects=objects,
    )  # fmt: skip


def cards(items):
    """A row of equal cards. Each item: name, measure, label, display units, decimals, filters."""
    width = (WIDTH - 2 * MARGIN - GAP * (len(items) - 1)) / len(items)
    row = []
    for i, (name, measure, label, units, decimals, filters) in enumerate(items):
        value = props(labelDisplayUnits=units)
        if decimals is not None:
            value |= props(labelPrecision=decimals)
        item = measure if isinstance(measure, dict) else projection(measure, label)
        row.append(
            visual(
                name, "cardVisual", (MARGIN + i * (width + GAP), 84, width, 84), {"Data": [item]},
                alt=f"Card: {label}", filters=filters,
                objects={"value": [{"properties": value, "selector": {"id": "default"}}]},
            )
        )  # fmt: skip
    return row


def bars(name, box, category, measure, title, subtitle, *, units=0.0, decimals=None, filters=()):
    labels = props(show=True, labelDisplayUnits=units)
    if decimals is not None:
        labels |= props(labelPrecision=decimals)
    return visual(
        name, "clusteredBarChart", box,
        {"Category": [projection(category, active=True)], "Y": [projection(measure)]},
        title=title, subtitle=subtitle, alt=f"Bar chart: {title}", sort=(measure, "Descending"),
        filters=filters,
        objects={
            "valueAxis": [{"properties": props(show=False, gridlineShow=False)}],
            "legend": [{"properties": props(show=False)}],
            "labels": [{"properties": labels}],
        },
    )  # fmt: skip


def line(name, box, category, measure, title, subtitle, *, filters=(), axis=None, fmt=None):
    return visual(
        name, "lineChart", box,
        {"Category": [projection(category, fmt=fmt, active=True)], "Y": [projection(measure)]},
        title=title, subtitle=subtitle, alt=f"Line chart: {title}", sort=(category, "Ascending"),
        filters=filters,
        objects={
            "categoryAxis": [{"properties": props(axisType="Scalar", **(axis or {}))}],
            "valueAxis": [{"properties": props(start=0.0)}],
            "legend": [{"properties": props(show=False)}],
        },
    )  # fmt: skip


def shade(measure):
    """Light to mid blue cell background, so that dark text stays readable."""
    rule = {
        "linearGradient2": {
            "min": {"color": literal("#F2F7FC")},
            "max": {"color": literal("#6FA8DC")},
            "nullColoringStrategy": {"strategy": literal("noColor")},
        }
    }
    expression = {"FillRule": {"Input": field(measure), "FillRule": rule}}
    return {
        "properties": {"backColor": {"solid": {"color": {"expr": expression}}}},
        "selector": {
            "data": [{"dataViewWildcard": {"matchingOption": 1}}],
            "metadata": ref(measure),
        },
    }


def matrix(name, box, rows, columns, measure, title, subtitle, *, order, filters=()):
    return visual(
        name, "pivotTable", box,
        {"Rows": [{**rows, "active": True}], "Columns": [{**columns, "active": True}],
         "Values": [projection(measure)]},
        title=title, subtitle=subtitle, alt=f"Matrix: {title}", sort=order, filters=filters,
        objects={
            "values": [shade(measure)],
            "subTotals": [{"properties": props(rowSubtotals=False, columnSubtotals=False)}],
            "grid": [{"properties": props(rowPadding=0.0)}],
        },
    )  # fmt: skip


def table(
    name, box, columns, title, subtitle, *, sort, bar, total, units=1.0, shaded=None, filters=()
):
    data_bar = {
        "positiveColor": color("#A9CBEA"),
        "negativeColor": color("#E8A0A0"),
        "axisColor": color("#FFFFFF"),
        **props(reverseDirection=False, hideText=False),
    }
    objects = {
        "total": [{"properties": props(totals=total)}],
        "columnFormatting": [
            {
                "properties": {
                    "dataBars": data_bar,
                    **props(labelDisplayUnits=units, labelPrecision=0),
                },
                "selector": {"metadata": ref(bar)},
            }
        ],
    }
    if shaded:
        objects["values"] = [shade(shaded)]
    return visual(
        name, "tableEx", box, {"Values": columns}, title=title, subtitle=subtitle,
        alt=f"Table: {title}", sort=(sort, "Descending"), filters=filters, objects=objects,
    )  # fmt: skip


def heading(title, subtitle, width):
    paragraphs = [(title, 18, True), (subtitle, 10, False)]
    return text("heading", (MARGIN, 4, width, 78), paragraphs, title)


def footer(note):
    paragraphs = [(note, 8, False), (CREDIT, 8, False)]
    return text("footer", (MARGIN, 666, 1232, 52), paragraphs, "Notes and data source")


def sales_slicers():
    return [
        slicer("slicer_date", (692, 4, 240, 78), "dim_date[date]", "Order date", "Between"),
        slicer("slicer_country", (944, 4, 150, 78), "dim_country[country]", "Country"),
        slicer("slicer_segment", (1106, 4, 150, 78), "dim_customer[segment]", "Segment"),
    ]


def pages():
    """(page name, display name, page filters, interactions, visuals)"""
    net, customers = "[Net Product Sales]", "[Customers]"
    flagged_sales, score = "[Past Net Sales of Flagged Customers]", "[Average Churn Probability]"
    segment = "dim_customer[segment]"
    inferred = "Reversals are cancellations and returns, inferred from the data. "
    as_of = "Segments are as of 10 December 2011 and do not change with the order date. "

    revenue = [
        heading("Revenue Overview", "Product sales, December 2009 to 9 December 2011", 650),
        *sales_slicers(),
        *cards(
            [
                ("card_net", net, "Net product sales", 0.0, 2, ()),
                ("card_gross", "[Gross Product Sales]", "Gross product sales", 0.0, 2, ()),
                ("card_orders", "[Orders]", "Orders", 1.0, None, ()),
                ("card_aov", "[Average Order Value]", "Average order value", 1.0, 2, ()),
                ("card_reversals", "[Reversal Rate]", "Reversal rate", 1.0, 1, ()),
            ]
        ),
        line(
            "net_sales_by_month", (24, 180, 760, 236), "dim_date[month_start]", net,
            "Net product sales by month", "Complete months only. December 2011 is left out.",
            fmt="MMM yyyy",
            filters=[one_of("complete", "dim_date[is_complete_month]", [True])],
        ),
        table(
            "top_products", (24, 428, 760, 232),
            [
                projection("dim_product[stock_code]", "Code"),
                projection("dim_product[description]", "Product"),
                projection("[Orders]"),
                projection(net, "Net sales", "£#,##0"),
                projection("[Reversal Rate]", "Reversal rate"),
            ],
            "Top 20 products", "By net product sales", sort=net, bar=net, total=False, units=1000.0,
            filters=[top_n("top_20", "dim_product[stock_code]", net, 20)],
        ),
        bars(
            "sales_by_country", (796, 180, 460, 480), "dim_country[country]", net,
            "Net product sales outside the United Kingdom",
            "Scroll for more countries. The country slicer does not change this chart.",
            units=1000.0, decimals=0,
            filters=[one_of("not_uk", "dim_country[country]", ["United Kingdom"], exclude=True)],
        ),
        footer(inferred + as_of),
    ]  # fmt: skip

    segments = [
        heading("Customer Segmentation", "RFM segments of customers with an ID", 650),
        *sales_slicers(),
        *cards(
            [
                ("card_customers", customers, "Customers", 1.0, None, ()),
                ("card_returning", "[Returning Customer Share]", "Ordered more than once", 1.0, 1, ()),
                ("card_orders", "[Orders]", "Orders", 1.0, None, ()),
                ("card_net", net, "Net product sales", 0.0, 2, ()),
            ]
        ),
        bars(
            "customers_by_segment", (24, 180, 610, 226), segment, customers,
            "Customers by segment", None, units=1.0,
        ),
        bars(
            "sales_by_segment", (646, 180, 610, 226), segment, net,
            "Net product sales by segment", None, decimals=2,
        ),
        table(
            "segment_table", (24, 418, 760, 242),
            [
                projection(segment, "Segment"),
                projection(customers),
                projection("[Orders]"),
                projection("[Average Order Value]", "Average order", "£#,##0"),
                projection("[Returning Customer Share]", "Ordered more than once"),
                projection(net, "Net sales", "£#,##0"),
            ],
            "Segment profile", None, sort=net, bar=net, total=True, units=1000.0,
        ),
        matrix(
            "customers_by_score", (796, 418, 460, 242),
            projection("dim_customer[r_score]", "Recency score"),
            projection("dim_customer[f_score]", "Frequency score"), customers,
            "Customers by recency and frequency score", "Rows: recency. Columns: frequency. 5 is best.",
            order=("dim_customer[r_score]", "Descending"),
        ),
        footer(as_of + "Sales without a customer ID are not on this page."),
    ]  # fmt: skip

    def month(number):
        return [NEW_COHORTS, one_of("month", "fact_cohort[month_number]", [number])]

    month_number = "fact_cohort[month_number]"
    cohort_size = {
        "field": {"Aggregation": {"Expression": field("fact_cohort[cohort_size]"), "Function": 0}},
        "queryRef": "Sum(fact_cohort.cohort_size)",
        "nativeQueryRef": "Sum of cohort_size",
        "displayName": "New customers",
        "format": "#,##0",
    }
    retention = [
        heading("Cohort Retention", "Share of new customers who order again, by month", 900),
        slicer("slicer_cohort", (1016, 4, 240, 78), "fact_cohort[cohort_month]", "First order",
               "Between"),
        *cards(
            [
                ("card_new", cohort_size, "New customers", 1.0, None, month(0)),
                ("card_month_1", "[Retention Rate]", "Retention in month 1", 1.0, 1, month(1)),
                ("card_month_6", "[Retention Rate]", "Retention in month 6", 1.0, 1, month(6)),
                ("card_month_12", "[Retention Rate]", "Retention in month 12", 1.0, 1, month(12)),
            ]
        ),
        matrix(
            "cohort_matrix", (24, 180, 800, 480),
            projection("fact_cohort[cohort_month]", "First order", "MMM yyyy"),
            projection(month_number, "Month"), "[Retention Rate]",
            "Retention by first order month",
            "Columns: months 1 to 12 after the first order. Only complete months are shown.",
            order=("fact_cohort[cohort_month]", "Ascending"),
            filters=[at_least("months", month_number, 1, 12)],
        ),
        line(
            "retention_curve", (836, 180, 420, 300), month_number, "[Retention Rate]",
            "Average retention by month", "Months after the first order. Later months cover fewer customers.",
            filters=[NEW_COHORTS, at_least("months", month_number, 1)],
        ),
        text(
            "reading_notes", (836, 492, 420, 168),
            [
                ("How to read this page", 11, True),
                ("Retention is the share of a cohort that placed an order in that month. Customers "
                 "can skip a month and return.", 10, False),
                ("The data starts in December 2009, so that cohort also holds older customers. It is "
                 "in the matrix, but not in the cards or the line.", 10, False),
            ],
            "Notes on reading retention",
        ),
        footer("Customers with an ID and a product order. December 2011 is incomplete and left out."),
    ]  # fmt: skip

    churn = [
        heading("Churn Risk", "Predicted risk of no purchase in the 90 days from 10 December 2011", 900),
        slicer("slicer_segment", (1106, 4, 150, 78), segment, "Segment"),
        *cards(
            [
                ("card_scored", "[Scored Customers]", "Customers scored", 1.0, None, ()),
                ("card_flagged", "[Flagged Customers]", "Customers flagged", 1.0, None, ()),
                ("card_score", score, "Average churn score", 1.0, 1, ()),
                ("card_past_sales", flagged_sales, "Past net sales of flagged customers", 0.0, 2, ()),
            ]
        ),
        bars(
            "flagged_by_segment", (24, 180, 450, 238), segment, "[Flagged Customers]",
            "Flagged customers by segment", None, units=1.0,
        ),
        matrix(
            "score_by_rfm", (24, 430, 450, 230),
            projection("dim_customer[r_score]", "Recency score"),
            projection("dim_customer[f_score]", "Frequency score"), score,
            "Average churn score", "Rows: recency score. Columns: frequency score. 5 is best.",
            order=("dim_customer[r_score]", "Descending"),
        ),
        table(
            "flagged_customers", (486, 180, 770, 352),
            [
                projection("dim_customer[customer_id]", "Customer"),
                projection(segment, "Segment"),
                projection("dim_customer[recency_days]", "Days since last order"),
                projection(flagged_sales, "Past net sales", "£#,##0"),
                projection(score, "Churn score"),
            ],
            "Flagged customers", "Highest past net sales first", sort=flagged_sales,
            bar=flagged_sales, shaded=score, total=False,
            filters=[one_of("flagged", "dim_customer[is_flagged]", [True])],
        ),
        text(
            "model_limits", (486, 544, 770, 116),
            [
                ("Model limitations", 11, True),
                ("Use the score to rank customers, not as an exact probability. On the test period the "
                 "model predicted 67.6% churn and 50.5% was observed.", 10, False),
                ("Test precision was 66.2% and recall 83.8%, from one autumn period. Churn means 90 "
                 "days without a purchase, not a confirmed loss.", 10, False),
            ],
            "Limitations of the churn model",
        ),
        footer("Scores cover customers with an order in the 365 days before 10 December 2011. Their "
               "outcomes are not in the data."),
    ]  # fmt: skip

    country_only = [{"source": "slicer_country", "target": "sales_by_country", "type": "NoFilter"}]
    return [
        ("2c4e0e8990037a70b9ba", "Revenue Overview", [], country_only, revenue),
        ("customer_segmentation", "Customer Segmentation", [RFM_ONLY], [], segments),
        ("cohort_retention", "Cohort Retention", [], [], retention),
        ("churn_risk", "Churn Risk", [RFM_ONLY], [], churn),
    ]


def theme():
    def solid(value):
        return {"solid": {"color": value}}

    return {
        "name": "SegmentIQ",
        "dataColors": [BLUE, "#E07B39", "#2A9D8F", "#8E5EA2", "#C94C4C", "#6C7A89"],
        "foreground": INK,
        "foregroundNeutralSecondary": MUTED,
        "tableAccent": BLUE,
        "textClasses": {
            "title": {"fontSize": 11, "fontFace": "Segoe UI Semibold", "color": INK},
            "label": {"fontSize": 9, "fontFace": "Segoe UI", "color": INK},
            "callout": {"fontSize": 20, "fontFace": "Segoe UI Semibold", "color": INK},
        },
        "visualStyles": {
            "*": {
                "*": {
                    "subTitle": [{"fontSize": 9, "fontColor": solid(MUTED)}],
                    "padding": [{"left": 12, "top": 10, "right": 12, "bottom": 10}],
                    "spacing": [
                        {
                            "customizeSpacing": True,
                            "spaceBelowSubTitle": 6,
                            "spaceAbovePlotArea": 6,
                        }
                    ],
                    "categoryAxis": [{"fontSize": 9}],
                    "valueAxis": [{"fontSize": 9}],
                }
            },
            "page": {"*": {"background": [{"color": solid("#F5F7FA"), "transparency": 0}]}},
            "lineChart": {"*": {"lineStyles": [{"lineChartType": "linear", "strokeWidth": 2}]}},
            "cardVisual": {"*": {"label": [{"$id": "default", "fontSize": 10}]}},
        },
    }


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    text_ = json.dumps(content, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text_, encoding="utf-8", newline="\n")


def build():
    order = []
    for name, title, filters, interactions, visuals in pages():
        folder = REPORT / "definition" / "pages" / name
        page = {
            "$schema": SCHEMAS + "page/2.1.0/schema.json",
            "name": name,
            "displayName": title,
            "displayOption": "FitToPage",
            "height": HEIGHT,
            "width": WIDTH,
        }
        if filters:
            filters = [f | {"name": f"{name}_{f['name']}"} for f in filters]
            page["filterConfig"] = {"filters": filters}
        if interactions:
            page["visualInteractions"] = interactions
        write(folder / "page.json", page)
        for i, item in enumerate(visuals):
            item["position"] |= {"z": i * 1000, "tabOrder": i * 1000}
            if "filterConfig" in item:
                item["filterConfig"] = {
                    "filters": [
                        f | {"name": f"{item['name']}_{f['name']}"}
                        for f in item["filterConfig"]["filters"]
                    ]
                }
            write(folder / "visuals" / item["name"] / "visual.json", item)
        order.append(name)
    pages_file = REPORT / "definition" / "pages" / "pages.json"
    metadata = json.loads(pages_file.read_text(encoding="utf-8"))
    write(pages_file, metadata | {"pageOrder": order, "activePageName": order[0]})

    write(REPORT / "StaticResources" / "RegisteredResources" / THEME, theme())
    report_file = REPORT / "definition" / "report.json"
    report = json.loads(report_file.read_text(encoding="utf-8"))
    base = report["themeCollection"]["baseTheme"]
    report["themeCollection"]["customTheme"] = {
        "name": THEME,
        "reportVersionAtImport": base["reportVersionAtImport"],
        "type": "RegisteredResources",
    }
    item = {"name": THEME, "path": THEME, "type": "CustomTheme"}
    others = [p for p in report["resourcePackages"] if p["name"] != "RegisteredResources"]
    package = {"name": "RegisteredResources", "type": "RegisteredResources", "items": [item]}
    report["resourcePackages"] = [*others, package]
    write(report_file, report)
    print(f"Wrote {len(order)} pages")


# Checks
def walk(node):
    if isinstance(node, dict):
        yield node
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from walk(child)


def model_fields():
    fields = set()
    for path in MODEL.glob("*.tmdl"):
        content = path.read_text(encoding="utf-8")
        for kind, quoted, plain in re.findall(
            r"^\t(column|measure) (?:'([^']+)'|(\w+))", content, re.MULTILINE
        ):
            fields.add((kind, path.stem, quoted or plain))
    return fields


def structure_errors():
    """Problems that schemas cannot find: unknown fields, overlaps, positions outside the page."""
    errors, fields = [], model_fields()
    for page_file in sorted((REPORT / "definition" / "pages").glob("*/page.json")):
        page = json.loads(page_file.read_text(encoding="utf-8"))
        visuals = {
            path.parent.name: json.loads(path.read_text(encoding="utf-8"))
            for path in page_file.parent.glob("visuals/*/visual.json")
        }
        where = page["displayName"]
        for name, item in visuals.items():
            box = item["position"]
            if name != item["name"]:
                errors.append(f"{where}/{name}: folder and name differ")
            if (
                min(box["x"], box["y"]) < 0
                or box["x"] + box["width"] > page["width"] + 0.01
                or box["y"] + box["height"] > page["height"] + 0.01
            ):
                errors.append(f"{where}/{name}: outside the page")
        for (a, one), (b, two) in combinations(visuals.items(), 2):
            p, q = one["position"], two["position"]
            if (
                p["x"] + p["width"] > q["x"] + 0.01
                and q["x"] + q["width"] > p["x"] + 0.01
                and p["y"] + p["height"] > q["y"] + 0.01
                and q["y"] + q["height"] > p["y"] + 0.01
            ):
                errors.append(f"{where}: {a} overlaps {b}")
        for link in page.get("visualInteractions", []):
            errors += [f"{where}: no visual {v}" for v in (link["source"], link["target"])
                       if v not in visuals]  # fmt: skip
        for document in (page, *visuals.values()):
            aliases = {
                source["Name"]: source["Entity"]
                for node in walk(document)
                for source in node.get("From", [])
                if "Entity" in source
            }
            for node in walk(document):
                for kind in ("Column", "Measure"):
                    if "Property" not in node.get(kind, {}):
                        continue
                    source = node[kind]["Expression"]["SourceRef"]
                    table_ = source.get("Entity") or aliases[source["Source"]]
                    if (kind.lower(), table_, node[kind]["Property"]) not in fields:
                        errors.append(f"{where}: unknown field {table_}[{node[kind]['Property']}]")
    return errors


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as response:
        return json.loads(response.read().decode("utf-8-sig"))


def property_names(schema, node):
    """Property names under a theme schema node, following references and combinations."""
    while "$ref" in node:
        node = schema["definitions"][node["$ref"].split("/")[-1]]
    found = {}
    items = [node["items"]] if "items" in node else []
    for part in [*node.get("allOf", []), *node.get("anyOf", []), *items]:
        for name, children in property_names(schema, part).items():
            found.setdefault(name, []).extend(children)
    for name, child in node.get("properties", {}).items():
        found.setdefault(name, []).append(child)
    return found


def formatting_errors(theme_schema, visuals):
    """Visual formatting is free-form in PBIR, so check its names against the theme schema."""
    errors = []
    styles = property_names(theme_schema, theme_schema["properties"]["visualStyles"])
    for item in visuals:
        kind = item["visual"]["visualType"]
        if kind not in styles:
            errors.append(f"unknown visual type {kind}")
            continue
        objects = {}
        for style in property_names(theme_schema, styles[kind][0]).values():
            for node in style:
                for name, children in property_names(theme_schema, node).items():
                    objects.setdefault(name, []).extend(children)
        for name, entries in item["visual"]["objects"].items():
            allowed = {
                p for node in objects.get(name, []) for p in property_names(theme_schema, node)
            }
            for entry in entries:
                unknown = set(entry["properties"]) - allowed
                if unknown:
                    errors.append(f"{item['name']} ({kind}): unknown {name}.{sorted(unknown)}")
    return errors


def check():
    import jsonschema
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT7

    documents, queue = {}, []
    files = {
        path: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((REPORT / "definition").rglob("*.json"))
    }
    targets = {}
    for path, content in files.items():
        url = content["$schema"]
        for old, new in UNPUBLISHED.items():
            url = url.replace(old, new)
        targets[path] = url
        queue.append(url)
    while queue:
        url = queue.pop()
        if url not in documents:
            documents[url] = fetch(url)
            for node in walk(documents[url]):
                link = node.get("$ref")
                if isinstance(link, str) and not link.startswith("#"):
                    queue.append(urllib.parse.urljoin(url, link).split("#")[0])
    # Some published schemas state an $id that differs from their address, so use the address.
    contents = {url: {**d, "$id": url} for url, d in documents.items()}
    registry = Registry().with_resources(
        [(url, Resource(contents=d, specification=DRAFT7)) for url, d in contents.items()]
    )
    errors = structure_errors()
    for path, content in files.items():
        validator = jsonschema.Draft7Validator(contents[targets[path]], registry=registry)
        for error in validator.iter_errors({**content, "$schema": targets[path]}):
            errors.append(f"{path.relative_to(REPORT)}: {error.json_path}: {error.message[:300]}")
    theme_schema = fetch(THEME_SCHEMA)
    custom = json.loads(
        (REPORT / "StaticResources" / "RegisteredResources" / THEME).read_text(encoding="utf-8")
    )
    for error in jsonschema.Draft7Validator(theme_schema).iter_errors(custom):
        errors.append(f"theme: {error.json_path}: {error.message[:300]}")
    visuals = [content for path, content in files.items() if path.name == "visual.json"]
    errors += formatting_errors(theme_schema, visuals)
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"{len(files)} files and the theme are valid. {len(visuals)} visuals, no overlaps.")


if __name__ == "__main__":
    if sys.argv[1:] not in (["build"], ["check"]):
        raise SystemExit(__doc__)
    build() if sys.argv[1] == "build" else check()
