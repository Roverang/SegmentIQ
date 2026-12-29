"""Run the KPI queries and reconcile the database with the Phase 01 profile."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg

QUERY_TITLES = {
    "01_sales_summary": "Gross and net product sales",
    "02_monthly_revenue": "Monthly revenue trends",
    "03_average_order_value": "Average order value",
    "04_customer_summary": "Unique and returning customers",
    "05_monthly_customers": "Customers by month",
    "06_product_performance": "Product performance (top 20 by net sales)",
    "07_country_performance": "Country performance",
    "08_reversal_rates": "Cancellation and return rates",
    "09_rfm_segments": "RFM segments",
    "10_cohort_retention": "Average cohort retention",
}

HEADLINE_CHECKS = {
    "Source rows",
    "Overlap rows left out",
    "Unique rows",
    "Rows without customer ID",
    "Gross product sales",
    "Product reversals",
    "Net product sales",
    "Value of all unique rows",
    "Customers with an order",
    "Orders with a customer",
    "Returning customers",
}

# Finds the overlap from the unchanged source rows alone, as a check on the loaded classification.
OVERLAP_FROM_SOURCE = """
    WITH numbered AS (
        SELECT source_sheet, invoice, stock_code, description, quantity, invoice_date, price,
            customer_id, country,
            row_number() OVER (
                PARTITION BY source_sheet, invoice, stock_code, description, quantity,
                    invoice_date, price, customer_id, country
            ) AS copy
        FROM staging.transaction_line
    )
    SELECT count(*) - count(DISTINCT (invoice, stock_code, description, quantity, invoice_date,
        price, customer_id, country, copy))
    FROM numbered
"""


@dataclass(frozen=True)
class QueryResult:
    name: str
    columns: list[str]
    rows: list[tuple[Any, ...]]


@dataclass(frozen=True)
class Check:
    name: str
    expected: Decimal
    actual: Decimal

    @property
    def matches(self) -> bool:
        return self.expected == self.actual


def run_queries(conn: psycopg.Connection, sql_dir: Path) -> dict[str, QueryResult]:
    results = {}
    for name in QUERY_TITLES:
        query = (sql_dir / "queries" / f"{name}.sql").read_text(encoding="utf-8")
        cursor = conn.execute(query)
        columns = [column.name for column in cursor.description]
        results[name] = QueryResult(name, columns, cursor.fetchall())
    return results


def reconcile(conn: psycopg.Connection, profile: dict[str, Any]) -> list[Check]:
    """Compare the database with the Phase 01 profile, exactly and to the penny."""
    checks: list[Check] = []

    def add(name: str, expected: float | None, actual: Any) -> None:
        # str() gives the decimal that was written to the profile, without float noise.
        checks.append(Check(name, Decimal(str(expected or 0)), Decimal(actual or 0)))

    def one(query: str) -> tuple[Any, ...]:
        return conn.execute(query).fetchone()

    sources, quality, sales = profile["sources"], profile["quality"], profile["sales"]

    add(
        "Source rows",
        sources["total_rows"],
        one("SELECT count(*) FROM staging.transaction_line")[0],
    )
    overlap = sources["overlap"]["rows_flagged"]
    add("Overlap rows left out", overlap, one("SELECT count(*) FROM staging.sheet_overlap")[0])
    add("Overlap rows found again from source rows", overlap, one(OVERLAP_FROM_SOURCE)[0])

    rows, value, missing, repeated, invoices, countries, first_missing = one(
        """
        SELECT count(*), round(sum(l.line_total), 2),
            count(*) FILTER (WHERE i.customer_id IS NULL),
            count(*) FILTER (WHERE l.is_repeated_line), count(DISTINCT l.invoice_no),
            count(DISTINCT i.country), count(*) FILTER (WHERE l.description IS NULL)
        FROM core.invoice_line AS l JOIN core.invoice AS i USING (invoice_no)
        """
    )
    add("Unique rows", sources["rows_after_overlap"], rows)
    add("Value of all unique rows", sales["all_unique_rows_value"], value)
    add("Rows without customer ID", quality["customer_id"]["missing_rows"], missing)
    add("Rows without description", quality["missing"]["description"]["rows"], first_missing)
    add("Repeated lines flagged", quality["repeated_lines"]["rows"], repeated)
    add("Invoices", quality["other"]["invoices"], invoices)
    add("Countries", quality["other"]["countries"], countries)
    add(
        "Customer IDs",
        quality["customer_id"]["distinct"],
        one("SELECT count(*) FROM core.customer")[0],
    )
    add("Stock codes", quality["other"]["stock_codes"], one("SELECT count(*) FROM core.product")[0])

    for column, section in (
        ("record_class", profile["record_classes"]),
        ("value_component", sales["components"]),
    ):
        found = {
            name: (count, total)
            for name, count, total in conn.execute(
                f"SELECT {column}, count(*), round(sum(line_total), 2) "
                f"FROM core.invoice_line GROUP BY {column}"
            )
        }
        for name, expected in section.items():
            if name == "sheet_overlap":
                continue
            count, total = found.get(name, (0, 0))
            add(f"{column} {name}: rows", expected["rows"], count)
            add(f"{column} {name}: value", expected["value"], total)

    for name, count, total in conn.execute(
        """
        SELECT p.non_product_type, count(*), round(sum(l.line_total), 2)
        FROM core.invoice_line AS l JOIN core.product AS p USING (stock_code)
        WHERE l.value_component = 'non_product_charge'
        GROUP BY p.non_product_type ORDER BY 1
        """
    ):
        expected = sales["non_product_types"].get(name, {"rows": 0, "net": 0})
        add(f"Non-product {name}: rows", expected["rows"], count)
        add(f"Non-product {name}: net value", expected["net"], total)

    gross, reversals, net = one(
        """
        SELECT round(sum(gross_product_sales), 2),
            round(sum(inferred_cancellations + inferred_returns + unlinked_reversals), 2),
            round(sum(net_product_sales), 2)
        FROM analytics.line_value
        """
    )
    add("Gross product sales", sales["gross_product_sales"], gross)
    add("Product reversals", sales["product_reversals"], reversals)
    add("Net product sales", sales["net_product_sales"], net)

    customers, orders, returning, several_days = one(
        """
        SELECT count(*), sum(orders), count(*) FILTER (WHERE orders > 1),
            count(*) FILTER (WHERE days > 1)
        FROM (
            SELECT count(*) AS orders, count(DISTINCT ordered_at::date) AS days
            FROM analytics.product_order WHERE customer_id IS NOT NULL GROUP BY customer_id
        ) AS per_customer
        """
    )
    repeat = profile["repeat_purchases"]
    add("Customers with an order", repeat["customers"], customers)
    add("Orders with a customer", repeat["orders"], orders)
    add("Returning customers", repeat["customers_with_repeat_order"], returning)
    add("Customers buying on several days", repeat["customers_with_repeat_day"], several_days)

    monthly = {
        month: values
        for month, *values in conn.execute(
            """
            SELECT to_char(line_at, 'YYYY-MM'), count(DISTINCT invoice_no),
                count(DISTINCT customer_id), round(sum(gross_product_sales), 2)
            FROM analytics.line_value WHERE value_component = 'gross_product_sale' GROUP BY 1
            """
        )
    }
    for expected in profile["monthly_sales"]:
        found = monthly.pop(expected["month"], (0, 0, 0))
        for label, actual in zip(("invoices", "customers", "value"), found, strict=True):
            add(f"{expected['month']}: {label}", expected[label], actual)
    add("Months missing from the profile", 0, len(monthly))
    return checks


def compare_rfm(conn: psycopg.Connection, rfm: pd.DataFrame) -> list[str]:
    """Return the customers whose RFM row differs between PostgreSQL and Python."""
    columns = [
        "first_order_date",
        "last_order_date",
        "recency_days",
        "frequency",
        "monetary",
        "gross_product_sales",
        "r_score",
        "f_score",
        "m_score",
        "segment",
    ]
    query = f"SELECT customer_id, {', '.join(columns)} FROM analytics.customer_rfm"
    in_sql = {row[0]: row[1:] for row in conn.execute(query)}
    in_python = {}
    for row in rfm[columns].itertuples():
        first, last, *numbers, segment = row[1:]
        # str() turns the rounded float back into the exact three-decimal amount.
        exact = [Decimal(str(value)) for value in numbers]
        in_python[row.Index] = (first.date(), last.date(), *exact, segment)
    customers = in_sql.keys() | in_python.keys()
    return sorted(c for c in customers if in_sql.get(c) != in_python.get(c))


def compare_cohorts(conn: psycopg.Connection, retention: pd.DataFrame) -> bool:
    """Return whether PostgreSQL and Python agree on every cell of the retention table."""
    in_sql = conn.execute(
        """
        SELECT to_char(cohort_month, 'YYYY-MM'), month_number, cohort_size, active_customers
        FROM analytics.cohort_retention ORDER BY 1, 2
        """
    ).fetchall()
    columns = ["cohort", "month_number", "cohort_size", "active_customers"]
    return in_sql == list(retention[columns].itertuples(index=False, name=None))


def _cell(column: str, value: Any) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if column.endswith(("_rate", "_share")):
        return f"{value:.1%}"
    if isinstance(value, Decimal):
        return f"{value:,.2f}"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, date):
        return value.isoformat()[:7]
    return str(value).replace("|", "\\|")


def _table(columns: list[str], rows: list[tuple[Any, ...]]) -> str:
    lines = [[name.replace("_", " ") for name in columns], ["---"] * len(columns)]
    lines += [[_cell(c, v) for c, v in zip(columns, row, strict=True)] for row in rows]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)


def render_analytics_report(
    results: dict[str, QueryResult], checks: list[Check], server_version: str
) -> str:
    failed = [check for check in checks if not check.matches]
    outcome = f"**{len(checks) - len(failed)} of {len(checks)} checks match exactly.**"
    shown = failed + [c for c in checks if c.matches and c.name in HEADLINE_CHECKS]
    sections = [
        f"""# SQL analytics report

Generated by `segmentiq-data analyze` from PostgreSQL {server_version}. Do not edit by hand.

Money is in pounds sterling. The definitions are in
[metric definitions](../docs/metric_definitions.md). **The split between cancellations and returns
is inferred from timing, not confirmed by the source.** Non-product codes are also inferred.""",
        f"""## Reconciliation with Phase 01

{outcome} Row counts must be equal, and values must be equal to the penny. The checks cover every
record class, value component, non-product type and month. The main ones are:

"""
        + _table(
            ["check", "phase_01", "postgresql", "matches"],
            [
                (c.name, *(int(v) if v == int(v) else v for v in (c.expected, c.actual)), c.matches)
                for c in shown
            ],
        ),
    ]
    for name, title in QUERY_TITLES.items():
        result = results[name]
        sections.append(
            f"## {title}\n\nQuery: [`{name}.sql`](../sql/queries/{name}.sql)\n\n"
            + _table(result.columns, result.rows)
        )
    return "\n\n".join(sections) + "\n"
