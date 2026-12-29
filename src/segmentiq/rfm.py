"""RFM segmentation of identified customers."""

from typing import Any

import numpy as np
import pandas as pd

from segmentiq.markdown import count, money, percent, table
from segmentiq.profiling import customer_orders
from segmentiq.transactions import REVERSAL_COMPONENTS

# Segment: (rule, what it means, suggested action), most valuable first
SEGMENTS = {
    "Champions": (
        "R 4-5, F 4-5 and M 4-5",
        "Buy often, bought recently and spend the most",
        "Protect the relationship: early access to new ranges, a named contact, stock priority. "
        "Avoid blanket discounts.",
    ),
    "Loyal": (
        "R 3-5 and F 4-5, not Champions",
        "Regular buyers with a slightly older last order or lower spend",
        "Raise order value with bundles and volume price breaks. Remind them at their usual "
        "reorder time.",
    ),
    "At risk": (
        "R 1-2 and F 4-5",
        "Used to buy often but have stopped",
        "First priority for win-back: personal contact with the highest-value accounts, and ask "
        "why they stopped.",
    ),
    "Developing": (
        "R 3-5 and F below 4, more than one order",
        "Bought again and are still fairly recent",
        "Encourage the next order with recommendations based on earlier purchases.",
    ),
    "New": (
        "One order, R 4-5",
        "A recent first order in the data",
        "Welcome series and a time-limited reason to place a second order.",
    ),
    "Hibernating": (
        "R 1-2 and F below 4, more than one order",
        "A few orders, long ago",
        "Low-cost seasonal reactivation only, for example before Christmas.",
    ),
    "One-time": (
        "One order, R 1-3",
        "One order and no return",
        "Do not spend on individual contact. Include in broad campaigns.",
    ),
}


def score_fifths(values: pd.Series, *, high_is_good: bool = True) -> pd.Series:
    """Score 1 to 5 by rank. Equal values always share a score, so fifths can differ in size."""
    rank = values.rank(method="min", ascending=high_is_good).astype("int64")
    return 1 + 5 * (rank - 1) // len(values)


def customer_rfm(df: pd.DataFrame) -> pd.DataFrame:
    """Return one row per customer with at least one order. Rows without an ID are left out."""
    snapshot = df["invoice_date"].max().normalize() + pd.Timedelta(days=1)
    rfm = (
        customer_orders(df)
        .groupby("customer_id")
        .agg(
            first_order_date=("ordered_at", "min"),
            last_order_date=("ordered_at", "max"),
            frequency=("invoice", "size"),
            gross_product_sales=("value", "sum"),
        )
    )
    for column in ("first_order_date", "last_order_date"):
        rfm[column] = rfm[column].dt.normalize()
    product = df[df["value_component"].isin(["gross_product_sale", *REVERSAL_COMPONENTS])]
    net = product.groupby("customer_id")["line_total"].sum()
    # Prices have three decimals. Rounding removes float noise, which would break ties.
    rfm["monetary"] = net.reindex(rfm.index).round(3)
    rfm["gross_product_sales"] = rfm["gross_product_sales"].round(3)
    rfm["recency_days"] = (snapshot - rfm["last_order_date"]).dt.days

    rfm["r_score"] = score_fifths(rfm["recency_days"], high_is_good=False)
    rfm["f_score"] = score_fifths(rfm["frequency"])
    rfm["m_score"] = score_fifths(rfm["monetary"])
    r, f, m, once = rfm["r_score"], rfm["f_score"], rfm["m_score"], rfm["frequency"] == 1
    rfm["segment"] = np.select(
        [
            once & (r >= 4),
            once,
            (r >= 4) & (f >= 4) & (m >= 4),
            (r >= 3) & (f >= 4),
            f >= 4,
            r >= 3,
        ],
        ["New", "One-time", "Champions", "Loyal", "At risk", "Developing"],
        default="Hibernating",
    )
    return rfm.sort_index()


def summarize_rfm(df: pd.DataFrame, rfm: pd.DataFrame) -> dict[str, Any]:
    segments = {}
    for name in SEGMENTS:
        part = rfm[rfm["segment"] == name]
        segments[name] = {
            "customers": len(part),
            "customer_share": len(part) / len(rfm),
            "median_recency_days": float(part["recency_days"].median()) if len(part) else None,
            "median_orders": float(part["frequency"].median()) if len(part) else None,
            "median_net_sales": float(part["monetary"].median()) if len(part) else None,
            "net_sales": float(part["monetary"].sum()),
            "net_sales_share": float(part["monetary"].sum() / rfm["monetary"].sum()),
        }
    bounds = {
        column: [
            (int(score), float(group.min()), float(group.max()), len(group))
            for score, group in rfm.groupby(score)[column]
        ]
        for column, score in (
            ("recency_days", "r_score"),
            ("frequency", "f_score"),
            ("monetary", "m_score"),
        )
    }
    gross_score = score_fifths(rfm["gross_product_sales"])
    known = df.loc[~df["is_missing_customer"] & ~df["is_sheet_overlap"], "customer_id"].nunique()
    return {
        "snapshot": (rfm["last_order_date"] + pd.to_timedelta(rfm["recency_days"], unit="D"))
        .max()
        .date()
        .isoformat(),
        "customers": len(rfm),
        "customers_without_order": int(known - len(rfm)),
        "net_sales": float(rfm["monetary"].sum()),
        "non_positive_net": int((rfm["monetary"] <= 0).sum()),
        "score_changed_by_netting": int((gross_score != rfm["m_score"]).sum()),
        "segments": segments,
        "bounds": bounds,
    }


def render_rfm_report(summary: dict[str, Any]) -> str:
    segments = summary["segments"]
    top, risk = segments["Champions"], segments["At risk"]
    bounds = summary["bounds"]
    score_rows = [
        [
            score,
            *(
                next(
                    (
                        f"{fmt(low)} to {fmt(high)} ({count(n)})"
                        for s, low, high, n in bounds[column]
                        if s == score
                    ),
                    "none",
                )
                for column, fmt in (
                    ("recency_days", count),
                    ("frequency", count),
                    ("monetary", money),
                )
            ),
        ]
        for score in range(5, 0, -1)
    ]
    return f"""# RFM customer segmentation

Generated by `segmentiq-data segment`. Do not edit by hand.

Snapshot date: {summary["snapshot"]}, the day after the last transaction. The same metrics are
calculated in SQL (`analytics.customer_rfm`) and in Python (`segmentiq.rfm`), and the command fails if
any customer differs.

## Key results

- {count(summary["customers"])} customers are segmented. Champions are
  {percent(top["customer_share"])} of them and bring in {
        percent(top["net_sales_share"])
    } of net product
  sales from identified customers.
- {
        count(risk["customers"])
    } customers are At risk: they ordered often, but not recently. They account for
  {money(risk["net_sales"])} of past net sales ({percent(risk["net_sales_share"])}).
- {
        percent(segments["New"]["customer_share"] + segments["One-time"]["customer_share"])
    } of customers have
  a single order.

## Segment profiles

{
        table(
            [
                "Segment",
                "Customers",
                "Share",
                "Median recency (days)",
                "Median orders",
                "Median net sales",
                "Net sales",
                "Share of net sales",
            ],
            [
                [
                    name,
                    count(s["customers"]),
                    percent(s["customer_share"]),
                    count(s["median_recency_days"]),
                    count(s["median_orders"]),
                    money(s["median_net_sales"]),
                    money(s["net_sales"]),
                    percent(s["net_sales_share"]),
                ]
                for name, s in segments.items()
            ],
        )
    }

## Rules and recommendations

Every customer is in exactly one segment. R, F and M are the scores below.

{
        table(
            ["Segment", "Rule", "Meaning", "Suggested action"],
            [[name, *text] for name, text in SEGMENTS.items()],
        )
    }

The actions are suggestions based on past behavior. Nothing here shows that they would work, so test
them on part of a segment against a control group first.

## Method

- **Recency:** days from the last order to the snapshot date.
- **Frequency:** number of orders. An order that was later cancelled still counts.
- **Monetary:** net product sales, so cancellations and returns are subtracted.
  {
        count(summary["non_positive_net"])
    } customers have a net value of zero or less, and using gross sales
  instead would change the M score of {count(summary["score_changed_by_netting"])} customers.
- **Missing customer IDs:** rows without an ID cannot be segmented and are left out.
  {
        count(summary["customers_without_order"])
    } more customers have an ID but no product order, for example
  only cancellations or fees, and are also left out.
- **Ties:** scores come from ranks, and equal values always get the same score. Groups are therefore not
  exactly one fifth each, which matters most for frequency.

{
        table(
            ["Score", "Recency, days (customers)", "Orders (customers)", "Net sales (customers)"],
            score_rows,
        )
    }

## Limitations

- Scores are relative to these customers and this date. They are not fixed targets.
- Many customers are wholesalers, so high spend does not mean many individual shoppers.
- The data starts in December 2009. A customer with one order here may have bought before that.
- The snapshot is in the Christmas season, when more customers than usual have a recent order.
"""
