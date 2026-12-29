"""Export a star schema for Power BI, with checks and expected measure values."""

from pathlib import Path

import pandas as pd
import psycopg

QUERIES = {
    "dim_date": """
        SELECT d::date AS date, extract(year FROM d)::int AS year,
            extract(month FROM d)::int AS month_number, to_char(d, 'Mon YYYY') AS month,
            to_char(d, 'YYYYMM')::int AS month_key, date_trunc('month', d)::date AS month_start,
            (date_trunc('month', d) + interval '1 month' - interval '1 day')::date
                <= (SELECT max(line_at)::date FROM core.invoice_line) AS is_complete_month
        FROM generate_series(date '2009-12-01', date '2011-12-31', interval '1 day') AS d
        ORDER BY d""",
    "dim_product": """
        SELECT stock_code, coalesce(description, '(no description)') AS description,
            coalesce(non_product_type, 'product') AS inferred_type
        FROM core.product ORDER BY stock_code""",
    "dim_country": "SELECT DISTINCT country FROM core.invoice ORDER BY country",
    "dim_customer": """
        SELECT c.customer_id, coalesce(r.segment, 'No product order') AS segment,
            r.recency_days, r.frequency, r.monetary, r.r_score, r.f_score, r.m_score,
            r.first_order_date, r.last_order_date,
            date_trunc('month', r.first_order_date)::date AS cohort_month
        FROM core.customer AS c LEFT JOIN analytics.customer_rfm AS r USING (customer_id)
        ORDER BY c.customer_id""",
    # One row per invoice, product, day and component keeps every measure exact at a smaller size.
    "fact_sales": """
        SELECT l.line_at::date AS date, l.invoice_no, coalesce(i.customer_id, 'Unknown')
                AS customer_id, i.country, l.stock_code, l.value_component,
            sum(l.quantity) AS quantity, sum(l.line_total) AS amount
        FROM core.invoice_line AS l JOIN core.invoice AS i USING (invoice_no)
        WHERE l.value_component <> 'no_value'
        GROUP BY 1, 2, 3, 4, 5, 6
        ORDER BY 1, 2, 5, 6""",
    "fact_cohort": """
        SELECT cohort_month, month_number, cohort_size, active_customers
        FROM analytics.cohort_retention ORDER BY 1, 2""",
}

# Values the DAX measures must show without filters. They come from PostgreSQL, not from Power BI.
EXPECTED = """
    SELECT
        (SELECT sum(gross_product_sales) FROM analytics.line_value) AS "Gross Product Sales",
        (SELECT sum(net_product_sales) FROM analytics.line_value) AS "Net Product Sales",
        (SELECT -sum(inferred_cancellations) FROM analytics.line_value)
            AS "Cancellations (inferred)",
        (SELECT -sum(inferred_returns) FROM analytics.line_value) AS "Returns (inferred)",
        (SELECT sum(non_product_charges) FROM analytics.line_value) AS "Non-product Charges",
        (SELECT count(*) FROM analytics.product_order) AS "Orders",
        (SELECT avg(gross_product_sales) FROM analytics.product_order) AS "Average Order Value",
        (SELECT count(DISTINCT customer_id) FROM analytics.product_order) AS "Customers",
        (SELECT count(*) FROM analytics.customer_rfm WHERE frequency > 1) AS "Returning Customers"
"""


def export_tables(conn: psycopg.Connection, scores: pd.DataFrame, folder: Path) -> dict[str, int]:
    """Write the CSV files and return their row counts. Raises if the tables do not fit together."""
    folder.mkdir(parents=True, exist_ok=True)
    counts = {}
    for name, query in QUERIES.items():
        statement = f"COPY ({query}) TO STDOUT (FORMAT csv, HEADER)"
        with (folder / f"{name}.csv").open("wb") as file, conn.cursor().copy(statement) as copy:
            for block in copy:
                file.write(block)
    customers = pd.read_csv(folder / "dim_customer.csv", dtype=str)
    churn = scores[["churn_probability", "is_flagged"]].round(4).astype(str)
    customers = customers.merge(churn, how="left", left_on="customer_id", right_index=True)
    # Sales without a customer ID need a row, or Power BI would show them as blank.
    unknown = pd.DataFrame([{"customer_id": "Unknown", "segment": "No customer ID"}])
    customers = pd.concat([customers, unknown], ignore_index=True)
    customers.to_csv(folder / "dim_customer.csv", index=False, lineterminator="\n")
    for name in QUERIES:
        with (folder / f"{name}.csv").open(encoding="utf-8", newline="") as file:
            counts[name] = len(pd.read_csv(file, usecols=[0], dtype=str))
    check_star(conn, folder)
    return counts


def check_star(conn: psycopg.Connection, folder: Path) -> None:
    """Check unique keys, matching keys and the exported totals."""
    usecols = ["date", "customer_id", "country", "stock_code", "value_component", "amount"]
    fact = pd.read_csv(
        folder / "fact_sales.csv", usecols=usecols, dtype=dict.fromkeys(usecols[:5], "category")
    )
    for table, key in (
        ("dim_date", "date"),
        ("dim_customer", "customer_id"),
        ("dim_country", "country"),
        ("dim_product", "stock_code"),
    ):
        keys = pd.read_csv(
            folder / f"{table}.csv", usecols=[key], dtype=str, keep_default_na=False
        )[key]
        if keys.duplicated().any():
            raise ValueError(f"{table} has duplicate keys")
        missing = set(fact[key].cat.categories) - set(keys)
        if missing:
            raise ValueError(f"fact_sales has keys missing from {table}: {sorted(missing)[:5]}")
    exported = fact.groupby("value_component", observed=True)["amount"].sum().round(2).to_dict()
    stored = {
        name: float(total)
        for name, total in conn.execute(
            "SELECT value_component, round(sum(line_total), 2) FROM core.invoice_line "
            "WHERE value_component <> 'no_value' GROUP BY 1"
        )
    }
    if exported != stored:
        raise ValueError(f"Exported totals {exported} differ from the database {stored}")


def expected_values(conn: psycopg.Connection) -> dict[str, float]:
    cursor = conn.execute(EXPECTED)
    names = [column.name for column in cursor.description]
    return {n: round(float(v), 2) for n, v in zip(names, cursor.fetchone(), strict=True)}
