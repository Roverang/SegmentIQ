"""Monthly acquisition cohorts, retention and repeat purchase rates."""

from pathlib import Path
from typing import Any

import pandas as pd

from segmentiq import charts
from segmentiq.markdown import count, percent, table

REPEAT_WINDOWS = (30, 60, 90, 180, 365)
REPORT_MONTHS = (1, 2, 3, 6, 9, 12, 18)


def last_complete_month(last_day: pd.Timestamp) -> pd.Period:
    month = last_day.to_period("M")
    return month if last_day.is_month_end else month - 1


def cohort_retention(orders: pd.DataFrame, last_day: pd.Timestamp) -> pd.DataFrame:
    """Return one row per cohort and month since acquisition, for fully observed months only."""
    active = pd.DataFrame(
        {"customer_id": orders["customer_id"], "month": orders["ordered_at"].dt.to_period("M")}
    ).drop_duplicates()
    active["cohort"] = active.groupby("customer_id")["month"].transform("min")
    counts = active.groupby(["cohort", "month"]).size()
    end = last_complete_month(last_day)
    rows = []
    for cohort in sorted(active["cohort"].unique()):
        size = int(counts[(cohort, cohort)])
        for number in range((end - cohort).n + 1):
            here = int(counts.get((cohort, cohort + number), 0))
            rows.append((str(cohort), number, size, here, here / size))
    columns = ["cohort", "month_number", "cohort_size", "active_customers", "retention_rate"]
    return pd.DataFrame(rows, columns=columns)


def average_retention(retention: pd.DataFrame) -> pd.DataFrame:
    """Pool the cohorts observed at each month number, without the left-censored first cohort."""
    known = retention[retention["cohort"] > retention["cohort"].min()]
    pooled = known.groupby("month_number").agg(
        cohorts=("cohort", "size"),
        customers=("cohort_size", "sum"),
        active_customers=("active_customers", "sum"),
    )
    pooled["retention_rate"] = pooled["active_customers"] / pooled["customers"]
    return pooled


def repeat_purchase(orders: pd.DataFrame, last_day: pd.Timestamp) -> pd.DataFrame:
    """Return first purchase day and days to the second purchase day, per customer."""
    days = pd.DataFrame(
        {"customer_id": orders["customer_id"], "day": orders["ordered_at"].dt.normalize()}
    ).drop_duplicates()
    first = days.groupby("customer_id")["day"].min()
    later = days[days["day"] > days["customer_id"].map(first)]
    second = later.groupby("customer_id")["day"].min().reindex(first.index)
    return pd.DataFrame(
        {
            "first_day": first,
            "cohort": first.dt.to_period("M").astype(str),
            "days_to_second": (second - first).dt.days,
            # The last day is only partly recorded, so it does not count as observed.
            "days_observed": (last_day - pd.Timedelta(days=1) - first).dt.days,
        }
    )


def repeat_rates(repeat: pd.DataFrame) -> list[dict[str, Any]]:
    """Share of customers who bought again within each window, if the whole window is observed."""
    known = repeat[repeat["cohort"] > repeat["cohort"].min()]
    rates = []
    for window in REPEAT_WINDOWS:
        eligible = known[known["days_observed"] >= window]
        repeated = int((eligible["days_to_second"] <= window).sum())
        rates.append(
            {
                "window": window,
                "eligible": len(eligible),
                "not_yet_observed": len(known) - len(eligible),
                "repeated": repeated,
                "rate": repeated / len(eligible) if len(eligible) else None,
            }
        )
    return rates


def cohort_repeat_rates(repeat: pd.DataFrame) -> dict[str, list[float | None]]:
    """Repeat rates per cohort. A rate is None unless every customer in the cohort is observed."""
    result = {}
    for cohort, group in repeat.groupby("cohort"):
        result[str(cohort)] = [
            float((group["days_to_second"] <= window).mean())
            if group["days_observed"].min() >= window
            else None
            for window in REPEAT_WINDOWS
        ]
    return result


def retention_matrix(retention: pd.DataFrame) -> pd.DataFrame:
    return retention.pivot(index="cohort", columns="month_number", values="retention_rate")


def write_charts(retention: pd.DataFrame, rates: list[dict[str, Any]], folder: Path) -> None:
    matrix = retention_matrix(retention).drop(columns=0).dropna(how="all")
    charts.heatmap(
        folder / "cohort_retention_heatmap.png",
        matrix.to_numpy(),
        list(matrix.index),
        title="Share of each cohort that ordered again, by month",
        subtitle="Percent of customers. Blank cells are not fully observed.",
        xlabel="Months since the first order",
    )
    average = average_retention(retention).drop(index=0)
    charts.share_line(
        folder / "average_retention.png",
        list(average.index),
        list(average["retention_rate"]),
        title="Average monthly retention",
        subtitle="Cohorts from January 2010, weighted by size. Later months rest on fewer cohorts.",
        xlabel="Months since the first order",
    )
    shown = [r for r in rates if r["rate"] is not None]
    charts.share_columns(
        folder / "repeat_purchase_rates.png",
        [f"{r['window']} days" for r in shown],
        [r["rate"] for r in shown],
        title="Customers who bought again within a period",
        subtitle="Cohorts from January 2010. Only customers observed for the whole period.",
    )


def render_cohort_report(
    retention: pd.DataFrame, repeat: pd.DataFrame, last_day: pd.Timestamp
) -> str:
    average = average_retention(retention)
    rates = repeat_rates(repeat)
    by_cohort = cohort_repeat_rates(repeat)
    matrix = retention_matrix(retention)
    sizes = retention.drop_duplicates("cohort").set_index("cohort")["cohort_size"]
    by_window = {r["window"]: r for r in rates}
    first = matrix.index[0]

    def cell(cohort: str, month: int) -> str:
        value = matrix.loc[cohort].get(month)
        return "" if value is None or pd.isna(value) else percent(value)

    return f"""# Cohort and retention analysis

Generated by `segmentiq-data cohorts`. Do not edit by hand.

A cohort is all customers whose first order in the data falls in the same month. The retention table is
calculated in SQL (`analytics.cohort_retention`) and in Python (`segmentiq.cohorts`), and the command
fails if they differ.

## Key results

- {percent(by_window[90]["rate"])} of new customers bought again within 90 days, and
  {percent(by_window[365]["rate"])} within a year.
- On average {
        percent(average["retention_rate"].get(1))
    } of a cohort ordered in the month after their
  first order, {percent(average["retention_rate"].get(6))} in month 6 and
  {percent(average["retention_rate"].get(12))} in month 12.
- Customers do not leave steadily. Many skip months and return, often before Christmas, so a customer
  missing for one month has not necessarily been lost.

## Repeat purchase rate

Share of customers who bought on a later day within a number of days after their first purchase. Only
customers observed for the whole period count, so recent customers do not lower the rate. Cohort {
        first
    }
is left out here, because the data starts in that month and it mixes new and existing customers.

{
        table(
            ["Within", "Customers observed", "Bought again", "Rate", "Not yet observable"],
            [
                [
                    f"{r['window']} days",
                    count(r["eligible"]),
                    count(r["repeated"]),
                    percent(r["rate"]),
                    count(r["not_yet_observed"]),
                ]
                for r in rates
            ],
        )
    }

![Repeat purchase rates](figures/repeat_purchase_rates.png)

## Average retention

{
        table(
            ["Month", "Cohorts", "Customers", "Active", "Retention"],
            [
                [
                    m,
                    count(r.cohorts),
                    count(r.customers),
                    count(r.active_customers),
                    percent(r.retention_rate),
                ]
                for m, r in average.iterrows()
                if m > 0
            ],
        )
    }

![Average retention](figures/average_retention.png)

Each row uses only the cohorts observed that long, so the mix of cohorts changes from row to row. The
last rows rest on few customers.

## Retention matrix

Share of each cohort that ordered in a given month after acquisition. Blank cells are not fully
observed. The complete matrix is in [cohort_retention_matrix.csv](cohort_retention_matrix.csv).

{
        table(
            ["Cohort", "Customers", *(f"Month {m}" for m in REPORT_MONTHS)],
            [[c, count(sizes[c]), *(cell(c, m) for m in REPORT_MONTHS)] for c in matrix.index],
        )
    }

![Retention heatmap](figures/cohort_retention_heatmap.png)

## Repeat purchase rate by cohort

A rate is shown only when every customer of the cohort was observed for the whole period.

{
        table(
            ["Cohort", *(f"{w} days" for w in REPEAT_WINDOWS)],
            [
                [c, *("" if v is None else percent(v) for v in values)]
                for c, values in by_cohort.items()
                if any(v is not None for v in values)
            ],
        )
    }

## How incomplete periods are handled

- The data ends on {last_day.date()}, during the day. {
        last_day.strftime("%B %Y")
    } is therefore left out
  as a cohort and as an outcome month in the retention tables.
- Months without an order count as zero when they are fully observed, and stay blank when they are not.
- Repeat rates need the full number of days after the first purchase.
- The data has no history before {
        first
    }. That cohort is shown in the matrix but left out of averages.
  Later cohorts can also contain customers who last bought before the data starts, though fewer.

## Limitations

- Season and customer age are mixed: month 12 of any cohort falls in the same season as its first order.
- Differences between cohorts are descriptive. They do not show what caused them.
- Only orders with a customer ID can be used.
"""
