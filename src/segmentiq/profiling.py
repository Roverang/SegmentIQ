"""Compute the data quality and customer behavior metrics used in the report."""

from typing import Any

import pandas as pd

from segmentiq.transactions import (
    RECORD_CLASSES,
    REVERSAL_COMPONENTS,
    SHEETS,
    SOURCE_FIELDS,
    VALUE_COMPONENTS,
)

CHURN_LOOKBACK_DAYS = 365
CHURN_PRIMARY_HORIZON = 90
CHURN_SENSITIVITY_HORIZON = 180
CHURN_HORIZONS = (30, 60, CHURN_PRIMARY_HORIZON, CHURN_SENSITIVITY_HORIZON)
CHURN_CUTOFFS = ("2010-12-01", "2011-03-01", "2011-06-01", "2011-09-01")
COHORT_OFFSETS = (1, 2, 3, 6, 9, 12)
QUANTILES = (0.1, 0.25, 0.5, 0.75, 0.9, 0.95)


def _share(part: float, whole: float) -> float | None:
    return round(float(part) / float(whole), 4) if whole else None


def _quantiles(values: pd.Series) -> dict[str, float]:
    if values.empty:
        return {}
    return {f"p{int(q * 100)}": round(float(values.quantile(q)), 2) for q in QUANTILES}


def _iso(value: pd.Timestamp) -> str:
    return value.isoformat(sep=" ")


def customer_orders(df: pd.DataFrame) -> pd.DataFrame:
    """Return one row per invoice with at least one identified product sale."""
    sales = df[df["record_class"] == "customer_sale"]
    return (
        sales.groupby("invoice")
        .agg(
            customer_id=("customer_id", "first"),
            ordered_at=("invoice_date", "min"),
            value=("line_total", "sum"),
        )
        .reset_index()
    )


def purchase_days(orders: pd.DataFrame) -> pd.DataFrame:
    """Return distinct purchase dates per customer with the days since the previous one."""
    days = (
        orders.assign(day=orders["ordered_at"].dt.normalize())[["customer_id", "day"]]
        .drop_duplicates()
        .sort_values(["customer_id", "day"], ignore_index=True)
    )
    days["interval"] = days.groupby("customer_id")["day"].diff().dt.days
    return days


def check_overlap(df: pd.DataFrame) -> dict[str, Any]:
    """Prove that invoices in both worksheets are counted exactly once, or raise an error.

    For every shared invoice, the rows kept from the first sheet and the rows flagged in the
    second must agree in number, units and value. No other row may be flagged.
    """
    first = df[df["source_sheet"] == SHEETS[0]]
    second = df[df["source_sheet"] == SHEETS[1]]
    shared = set(first["invoice"]) & set(second["invoice"])
    totals = [
        part[part["invoice"].isin(shared)]
        .groupby("invoice")
        .agg(rows=("quantity", "size"), units=("quantity", "sum"), value=("line_total", "sum"))
        .round(2)
        for part in (first, second)
    ]
    flagged = df["is_sheet_overlap"]
    expected = (df["source_sheet"] == SHEETS[1]) & df["invoice"].isin(shared)
    if not totals[0].equals(totals[1]) or not flagged.equals(expected):
        raise ValueError("Invoices shared by both worksheets are not identical in each")

    product_sale = (
        ~df["is_cancellation"]
        & ~df["is_accounting_adjustment"]
        & ~df["is_non_product"]
        & (df["quantity"] > 0)
        & (df["price"] > 0)
    )
    stacked = df.loc[product_sale, "line_total"].sum()
    counted_once = df.loc[product_sale & ~flagged, "line_total"].sum()
    return {
        "shared_invoices": len(shared),
        "stacked_gross_product_sales": round(float(stacked), 2),
        "gross_product_sales": round(float(counted_once), 2),
        "double_count_avoided": round(float(stacked - counted_once), 2),
    }


def _sales_totals(u: pd.DataFrame) -> dict[str, float]:
    value = u.groupby("value_component")["line_total"].sum()
    gross = float(value.get("gross_product_sale", 0.0))
    reversals = float(sum(value.get(name, 0.0) for name in REVERSAL_COMPONENTS))
    return {
        "gross_product_sales": round(gross, 2),
        "product_reversals": round(reversals, 2),
        "net_product_sales": round(gross + reversals, 2),
    }


def profile_sales(df: pd.DataFrame) -> dict[str, Any]:
    """Separate product sales, reversals and non-product charges."""
    grouped = df.groupby("value_component")["line_total"].agg(["size", "sum"])
    charges = df[df["value_component"] == "non_product_charge"]
    by_type = charges.assign(
        charged=charges["line_total"].where(~charges["is_cancellation"], 0.0),
        reversed=charges["line_total"].where(charges["is_cancellation"], 0.0),
    ).groupby("non_product_type")
    unique = df[~df["is_sheet_overlap"]]
    return {
        "components": {
            name: {
                "rows": int(grouped["size"].get(name, 0)),
                "value": round(float(grouped["sum"].get(name, 0.0)), 2),
            }
            for name in VALUE_COMPONENTS
        },
        **_sales_totals(unique),
        "all_unique_rows_value": round(float(unique["line_total"].sum()), 2),
        "non_product_types": {
            str(name): {
                "rows": len(part),
                "charged": round(float(part["charged"].sum()), 2),
                "reversed": round(float(part["reversed"].sum()), 2),
                "net": round(float(part["line_total"].sum()), 2),
            }
            for name, part in by_type
        },
    }


def deduplication_policies(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """Compare sales under different treatments of identical lines within a worksheet."""
    fields = df[SOURCE_FIELDS].astype(object).where(df[SOURCE_FIELDS].notna(), "")
    repeated = df.index[df["is_repeated_line"]]
    previous = fields.reindex(repeated - 1).to_numpy()
    adjacent = pd.Series(False, index=df.index)
    adjacent.loc[repeated] = (fields.loc[repeated].to_numpy() == previous).all(axis=1)

    unique = ~df["is_sheet_overlap"]
    kept = {
        "keep_all": unique,
        "remove_adjacent": unique & ~adjacent,
        "remove_all": unique & ~df["is_repeated_line"],
    }
    base = _sales_totals(df[unique])
    policies = {}
    for name, mask in kept.items():
        totals = _sales_totals(df[mask])
        change = totals["net_product_sales"] - base["net_product_sales"]
        policies[name] = {
            "rows_removed": int(unique.sum() - mask.sum()),
            **totals,
            "net_change": round(change, 2),
            "net_change_share": round(change / base["net_product_sales"], 5)
            if base["net_product_sales"]
            else None,
            "orders": len(customer_orders(df[mask])),
        }
    return policies


def profile_sources(df: pd.DataFrame) -> dict[str, Any]:
    overlap = df[df["is_sheet_overlap"]]
    first = df[df["source_sheet"] == SHEETS[0]]
    second = df[df["source_sheet"] == SHEETS[1]]
    end = first["invoice_date"].max()
    start = second["invoice_date"].min()
    return {
        "sheets": {
            name: {
                "rows": len(part),
                "invoices": int(part["invoice"].nunique()),
                "from": _iso(part["invoice_date"].min()),
                "to": _iso(part["invoice_date"].max()),
            }
            for name, part in ((SHEETS[0], first), (SHEETS[1], second))
        },
        "total_rows": len(df),
        "overlap": {
            "rows_flagged": len(overlap),
            "invoices": int(overlap["invoice"].nunique()),
            "window_from": _iso(start),
            "window_to": _iso(end),
            "first_sheet_rows_in_window": int((first["invoice_date"] >= start).sum()),
            "second_sheet_rows_in_window": int((second["invoice_date"] <= end).sum()),
            **check_overlap(df),
        },
        "rows_after_overlap": int((~df["is_sheet_overlap"]).sum()),
    }


def profile_quality(df: pd.DataFrame) -> dict[str, Any]:
    """Audit the combined data, with the worksheet overlap counted once."""
    u = df[~df["is_sheet_overlap"]]
    n = len(u)
    cancelled = u[u["is_cancellation"]]
    negative = u[(u["quantity"] < 0) & ~u["is_cancellation"]]
    zero_price = u[u["price"] == 0]
    invoices = u.groupby("invoice")
    identified = u[~u["is_missing_customer"]]
    gross = u[u["record_class"].isin(["customer_sale", "anonymous_sale"])]
    repeated = u[u["is_repeated_line"]]

    return {
        "missing": {
            c: {"rows": int(u[c].isna().sum()), "share": _share(u[c].isna().sum(), n)}
            for c in SOURCE_FIELDS
        },
        "repeated_lines": {
            "rows": len(repeated),
            "share": _share(len(repeated), n),
            "customer_sale_rows": int((repeated["record_class"] == "customer_sale").sum()),
            "sales_value": round(
                float(gross.loc[gross["is_repeated_line"], "line_total"].sum()), 2
            ),
        },
        "cancellations": {
            "rows": len(cancelled),
            "share": _share(len(cancelled), n),
            "invoices": int(cancelled["invoice"].nunique()),
            "value": round(float(cancelled["line_total"].sum()), 2),
            "positive_quantity_rows": int((cancelled["quantity"] > 0).sum()),
            "missing_customer_rows": int(cancelled["is_missing_customer"].sum()),
            **match_counts(u),
        },
        "quantity": {
            "zero_rows": int((u["quantity"] == 0).sum()),
            "negative_rows": int((u["quantity"] < 0).sum()),
            "negative_not_cancelled_rows": len(negative),
            "negative_not_cancelled_zero_price": int((negative["price"] == 0).sum()),
            "negative_not_cancelled_missing_customer": int(negative["is_missing_customer"].sum()),
            "min": int(u["quantity"].min()),
            "max": int(u["quantity"].max()),
        },
        "price": {
            "zero_rows": len(zero_price),
            "zero_rows_positive_quantity": int((zero_price["quantity"] > 0).sum()),
            "zero_rows_with_customer": int((~zero_price["is_missing_customer"]).sum()),
            "negative_rows": int((u["price"] < 0).sum()),
            "min": float(u["price"].min()),
            "max": float(u["price"].max()),
            "max_decimals": int(
                u["price"].drop_duplicates().map(lambda p: len(repr(float(p)).split(".")[1])).max()
            ),
        },
        "customer_id": {
            "missing_rows": int(u["is_missing_customer"].sum()),
            "missing_share": _share(u["is_missing_customer"].sum(), n),
            "malformed_rows": int((~identified["customer_id"].str.fullmatch(r"\d{5}")).sum()),
            "distinct": int(identified["customer_id"].nunique()),
            "in_multiple_countries": int(
                (identified.groupby("customer_id")["country"].nunique() > 1).sum()
            ),
            "invoices_with_several_customers": int((invoices["customer_id"].nunique() > 1).sum()),
            "anonymous_sales_value_share": _share(
                gross.loc[gross["is_missing_customer"], "line_total"].sum(),
                gross["line_total"].sum(),
            ),
        },
        "other": {
            "invoices": int(u["invoice"].nunique()),
            "malformed_invoice_rows": int((~u["invoice"].str.fullmatch(r"[AC]?\d{6}")).sum()),
            "invoices_with_several_timestamps": int((invoices["invoice_date"].nunique() > 1).sum()),
            "stock_codes_raw": int(u["stock_code_raw"].nunique()),
            "stock_codes": int(u["stock_code"].nunique()),
            "stock_codes_with_several_descriptions": int(
                (u.groupby("stock_code")["description_clean"].nunique() > 1).sum()
            ),
            "countries": int(u["country"].nunique()),
            "unspecified_country_rows": int((u["country"] == "Unspecified").sum()),
            "uk_row_share": _share((u["country"] == "United Kingdom").sum(), n),
        },
    }


def match_counts(u: pd.DataFrame) -> dict[str, Any]:
    """Count product cancellations with a customer, and those with a plausible earlier sale."""
    reversals = u[u["value_component"].isin(REVERSAL_COMPONENTS) & ~u["is_missing_customer"]]
    matched = int((reversals["value_component"] != "product_reversal_unlinked").sum())
    return {
        "matchable_rows": len(reversals),
        "matched_rows": matched,
        "matched_share": _share(matched, len(reversals)),
    }


def profile_classes(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    grouped = df.groupby("record_class")["line_total"].agg(["size", "sum"])
    return {
        name: {
            "rows": int(grouped["size"].get(name, 0)),
            "share": _share(grouped["size"].get(name, 0), len(df)),
            "value": round(float(grouped["sum"].get(name, 0.0)), 2),
        }
        for name in RECORD_CLASSES
    }


def profile_repeat_purchases(orders: pd.DataFrame) -> dict[str, Any]:
    days = purchase_days(orders)
    order_counts = orders.groupby("customer_id").size()
    day_counts = days.groupby("customer_id").size()
    intervals = days["interval"].dropna()
    return {
        "customers": len(order_counts),
        "orders": len(orders),
        "customers_with_repeat_order": int((order_counts > 1).sum()),
        "repeat_order_share": _share((order_counts > 1).sum(), len(order_counts)),
        "customers_with_repeat_day": int((day_counts > 1).sum()),
        "repeat_day_share": _share((day_counts > 1).sum(), len(day_counts)),
        "orders_per_customer": _quantiles(order_counts),
        "max_orders": int(order_counts.max()),
        "intervals": len(intervals),
        "interval_days": _quantiles(intervals),
        "interval_share_within_days": {
            str(h): _share((intervals <= h).sum(), len(intervals)) for h in CHURN_HORIZONS
        },
        "interval_mean_days": round(float(intervals.mean()), 2) if len(intervals) else None,
        "median_customer_interval_days": _quantiles(
            days.dropna().groupby("customer_id")["interval"].median()
        ),
    }


def churn_labels(orders: pd.DataFrame, cutoff: pd.Timestamp, horizon_days: int) -> pd.Series:
    """Label customers at a cutoff: True means no order in the prediction window.

    The observation window is ``[cutoff - 365 days, cutoff)`` and decides who is labelled. The
    prediction window is ``[cutoff, cutoff + horizon)`` and is used for the label only. Raises an
    error when either window is not fully covered by the data.
    """
    start = cutoff - pd.Timedelta(days=CHURN_LOOKBACK_DAYS)
    end = cutoff + pd.Timedelta(days=horizon_days)
    if start < orders["ordered_at"].min().normalize():
        raise ValueError(f"The observation window for {cutoff.date()} starts before the data")
    if end > orders["ordered_at"].max():
        raise ValueError(f"The {horizon_days}-day window after {cutoff.date()} is right-censored")

    observed = orders["ordered_at"].between(start, cutoff, inclusive="left")
    predicted = orders["ordered_at"].between(cutoff, end, inclusive="left")
    customers = pd.Index(sorted(orders.loc[observed, "customer_id"].unique()), name="customer_id")
    returned = customers.isin(orders.loc[predicted, "customer_id"])
    return pd.Series(~returned, index=customers, name="churned")


def churn_windows(orders: pd.DataFrame) -> dict[str, Any]:
    """Return the cutoffs that the data can support, and the customers that are censored."""
    first = orders["ordered_at"].min().normalize()
    last = orders["ordered_at"].max()
    last_order = orders.groupby("customer_id")["ordered_at"].max()
    return {
        "observed_from": _iso(orders["ordered_at"].min()),
        "observed_to": _iso(last),
        "lookback_days": CHURN_LOOKBACK_DAYS,
        "primary_horizon_days": CHURN_PRIMARY_HORIZON,
        "sensitivity_horizon_days": CHURN_SENSITIVITY_HORIZON,
        "earliest_cutoff": (first + pd.Timedelta(days=CHURN_LOOKBACK_DAYS)).date().isoformat(),
        "horizons": {
            str(h): {
                "latest_cutoff": (last - pd.Timedelta(days=h)).date().isoformat(),
                "customers_unresolved_at_end": int(
                    (last_order > last - pd.Timedelta(days=h)).sum()
                ),
            }
            for h in (CHURN_PRIMARY_HORIZON, CHURN_SENSITIVITY_HORIZON)
        },
    }


def churn_feasibility(orders: pd.DataFrame) -> list[dict[str, Any]]:
    """Return the inactive share by cutoff and horizon. This describes labels, not a model.

    Windows that the data does not fully cover are left out.
    """
    results = []
    for text in CHURN_CUTOFFS:
        for horizon in CHURN_HORIZONS:
            try:
                labels = churn_labels(orders, pd.Timestamp(text), horizon)
            except ValueError:
                continue
            results.append(
                {
                    "cutoff": text,
                    "horizon_days": horizon,
                    "customers": len(labels),
                    "inactive": int(labels.sum()),
                    "inactive_share": _share(labels.sum(), len(labels)),
                }
            )
    return results


def rfm_feasibility(orders: pd.DataFrame) -> dict[str, Any]:
    snapshot = orders["ordered_at"].max().normalize() + pd.Timedelta(days=1)
    rfm = orders.groupby("customer_id").agg(
        last=("ordered_at", "max"), frequency=("invoice", "size"), monetary=("value", "sum")
    )
    recency = (snapshot - rfm["last"].dt.normalize()).dt.days
    monetary = rfm["monetary"].sort_values(ascending=False)
    fifths = [i / 5 for i in range(1, 5)]
    top = {
        f"top_{p}_percent_value_share": _share(
            monetary.head(max(1, round(len(monetary) * p / 100))).sum(), monetary.sum()
        )
        for p in (1, 10, 20)
    }
    return {
        "snapshot": snapshot.date().isoformat(),
        "customers": len(rfm),
        "recency_days": _quantiles(recency),
        "frequency": _quantiles(rfm["frequency"]),
        "monetary": _quantiles(rfm["monetary"]),
        "quintile_edges": {
            "recency": [float(v) for v in recency.quantile(fifths)],
            "frequency": [float(v) for v in rfm["frequency"].quantile(fifths)],
            "monetary": [round(float(v), 2) for v in rfm["monetary"].quantile(fifths)],
        },
        "single_order_share": _share((rfm["frequency"] == 1).sum(), len(rfm)),
        **top,
    }


def cohort_feasibility(orders: pd.DataFrame) -> list[dict[str, Any]]:
    """Return monthly first-purchase cohorts and the share active in later months.

    The last calendar month is left out as an outcome when the data ends before it does.
    """
    month = orders["ordered_at"].dt.year * 12 + orders["ordered_at"].dt.month - 1
    active = pd.DataFrame({"customer_id": orders["customer_id"], "month": month}).drop_duplicates()
    active["cohort"] = active.groupby("customer_id")["month"].transform("min")
    counts = active.groupby(["cohort", "month"]).size()

    last_day = orders["ordered_at"].max().normalize()
    last_complete = int(month.max()) - (0 if last_day.is_month_end else 1)
    cohorts = []
    for cohort in sorted(active["cohort"].unique()):
        size = int(counts[(cohort, cohort)])
        cohorts.append(
            {
                "cohort": f"{cohort // 12}-{cohort % 12 + 1:02d}",
                "customers": size,
                "retention": {
                    str(k): _share(counts.get((cohort, cohort + k), 0), size)
                    if cohort + k <= last_complete
                    else None
                    for k in COHORT_OFFSETS
                },
            }
        )
    return cohorts


def monthly_sales(df: pd.DataFrame) -> list[dict[str, Any]]:
    sales = df[df["record_class"].isin(["customer_sale", "anonymous_sale"])]
    grouped = sales.groupby(sales["invoice_date"].dt.strftime("%Y-%m")).agg(
        invoices=("invoice", "nunique"),
        customers=("customer_id", "nunique"),
        value=("line_total", "sum"),
        missing=("is_missing_customer", "mean"),
    )
    return [
        {
            "month": str(month),
            "invoices": int(row["invoices"]),
            "customers": int(row["customers"]),
            "value": round(float(row["value"]), 2),
            "missing_customer_line_share": round(float(row["missing"]), 4),
        }
        for month, row in grouped.iterrows()
    ]


def build_profile(df: pd.DataFrame) -> dict[str, Any]:
    orders = customer_orders(df)
    return {
        "sources": profile_sources(df),
        "record_classes": profile_classes(df),
        "sales": profile_sales(df),
        "deduplication": deduplication_policies(df),
        "quality": profile_quality(df),
        "repeat_purchases": profile_repeat_purchases(orders),
        "churn_windows": churn_windows(orders),
        "churn": churn_feasibility(orders),
        "rfm": rfm_feasibility(orders),
        "cohorts": cohort_feasibility(orders),
        "monthly_sales": monthly_sales(df),
    }
