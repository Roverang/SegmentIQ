"""Tests against a real PostgreSQL server.

They run when SEGMENTIQ_TEST_DATABASE_URL points to a server where databases can be created. Each
test session uses its own temporary database, so no existing data is touched.
"""

import json
import os
import uuid
from decimal import Decimal
from pathlib import Path

import pandas as pd
import psycopg
import pytest
from psycopg import sql

from segmentiq.analytics import (
    compare_cohorts,
    compare_rfm,
    reconcile,
    render_analytics_report,
    run_queries,
)
from segmentiq.bi import expected_values, export_tables
from segmentiq.cohorts import cohort_retention
from segmentiq.database import LoadError, load_transactions
from segmentiq.profiling import build_profile, customer_orders
from segmentiq.rfm import customer_rfm
from segmentiq.transactions import classify_transactions, read_workbook

SERVER = os.environ.get("SEGMENTIQ_TEST_DATABASE_URL")
SQL_DIR = Path(__file__).parents[1] / "sql"
TABLES = (
    "staging.transaction_line",
    "core.customer",
    "core.product",
    "core.invoice",
    "core.invoice_line",
)

pytestmark = pytest.mark.skipif(not SERVER, reason="SEGMENTIQ_TEST_DATABASE_URL is not set")


@pytest.fixture(scope="module")
def database():
    name = f"segmentiq_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(SERVER, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            yield psycopg.conninfo.make_conninfo(SERVER, dbname=name)
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture
def conn(database):
    with psycopg.connect(database, autocommit=True) as connection:
        connection.execute("DROP SCHEMA IF EXISTS analytics, core, staging CASCADE")
        yield connection


@pytest.fixture
def load(conn, write_workbook, tmp_path):
    """Run rows through the real pipeline and load them. Returns the result and the profile."""

    def run(first, second=(), *, force=False):
        df = classify_transactions(read_workbook(write_workbook(first, list(second))))
        processed = tmp_path / "transactions.parquet"
        df.to_parquet(processed, index=False)
        provenance = tmp_path / "provenance.json"
        provenance.write_text(
            json.dumps(
                {
                    "download_url": "https://example.org/data.zip",
                    "doi": "doi",
                    "license": "CC BY 4.0",
                    "citation": "citation",
                    "retrieved_at_utc": "2026-12-29T00:00:00+00:00",
                    "workbook": {"name": "workbook.xlsx", "bytes": 1, "sha256": "a" * 64},
                }
            ),
            encoding="utf-8",
        )
        return load_transactions(conn, processed, provenance, SQL_DIR, force=force), df

    return run


@pytest.fixture
def sample(row):
    """A small dataset with one or more cases of every kind."""
    first = [
        row(invoice=500001, quantity=10, price=2.0, date="2010-01-05 10:00"),
        row(invoice=500001, quantity=10, price=2.0, date="2010-01-05 10:00"),  # repeated line
        row(invoice=500001, stock_code="POST", quantity=1, price=18.0, date="2010-01-05 10:00"),
        row(invoice="C500002", quantity=-4, price=2.0, date="2010-01-05 12:00"),  # same day
        row(invoice="C500003", quantity=-1, price=2.0, date="2010-02-07 10:00"),  # later
        row(invoice="C500004", quantity=-1, price=9.0, date="2010-02-08 10:00"),  # no match
        row(invoice=500005, customer_id=None, price=5.0, date="2010-02-09 10:00"),
        row(invoice=500006, quantity=-3, price=0.0, customer_id=None, date="2010-02-10 10:00"),
        row(invoice="A500007", stock_code="B", quantity=1, price=-7.5, customer_id=None),
        row(invoice=500008, date="2010-12-02 10:00"),
    ]
    second = [
        row(invoice=500008, date="2010-12-02 10:00"),  # overlap
        row(invoice=500009, customer_id=14000, country="France", date="2011-11-30 10:00"),
    ]
    return first, second


def dump(conn):
    return {name: conn.execute(f"SELECT * FROM {name} ORDER BY 1, 2, 3" if name not in
            ("core.customer",) else f"SELECT * FROM {name} ORDER BY 1").fetchall()
            for name in TABLES}  # fmt: skip


def scalar(conn, query):
    return conn.execute(query).fetchone()[0]


def test_loading_the_same_file_twice_changes_nothing(conn, load, sample):
    first, _ = load(*sample)
    before = dump(conn)
    second, _ = load(*sample)

    assert (first.loaded, second.loaded) == (True, False)
    assert (second.source_rows, second.overlap_rows, second.core_rows) == (12, 1, 11)
    assert dump(conn) == before
    assert scalar(conn, "SELECT count(*) FROM staging.load_run") == 1


def test_forced_reload_gives_identical_tables(conn, load, sample):
    load(*sample)
    before = dump(conn)
    result, _ = load(*sample, force=True)

    assert result.loaded
    assert dump(conn) == before
    assert scalar(conn, "SELECT count(*) FROM staging.source_file") == 1


def test_new_data_replaces_the_old(conn, load, row):
    load([row(invoice=500001), row(invoice=500002)])
    load([row(invoice=500003)])
    assert conn.execute("SELECT invoice_no FROM core.invoice").fetchall() == [("500003",)]


def test_failed_load_keeps_the_previous_data(conn, load, sample, row):
    load(*sample)
    before = dump(conn)
    with pytest.raises(LoadError, match="several customers or countries"):
        load([row(), row(stock_code=21931, customer_id=14000)])
    assert dump(conn) == before
    assert scalar(conn, "SELECT count(*) FROM staging.load_run") == 1


def test_overlap_is_staged_but_counted_once(conn, load, sample):
    load(*sample)
    assert scalar(conn, "SELECT count(*) FROM staging.transaction_line WHERE invoice='500008'") == 2
    assert scalar(conn, "SELECT count(*) FROM core.invoice_line WHERE invoice_no='500008'") == 1
    assert conn.execute("SELECT source_sheet, invoice FROM staging.sheet_overlap").fetchall() == [
        ("Year 2010-2011", "500008")
    ]


def test_repeated_lines_are_kept_and_flagged(conn, load, sample):
    load(*sample)
    query = """SELECT is_repeated_line FROM core.invoice_line
        WHERE invoice_no = '500001' AND stock_code = '85048' ORDER BY source_row"""
    assert conn.execute(query).fetchall() == [(False,), (True,)]


def test_missing_customers_count_for_revenue_only(conn, load, sample):
    load(*sample)
    results = run_queries(conn, SQL_DIR)

    segments = {r[0]: r[1] for r in results["01_sales_summary"].rows}
    assert segments == {
        "with customer ID": Decimal("46.000"),
        "without customer ID": Decimal("10.000"),
        "all": Decimal("56.000"),
    }
    summary = dict(zip(*[results["04_customer_summary"].columns,
                         results["04_customer_summary"].rows[0]], strict=True))  # fmt: skip
    assert (summary["unique_customers"], summary["orders"]) == (2, 3)
    assert summary["returning_customers"] == 1
    february = [r for r in results["05_monthly_customers"].rows if r[0].isoformat() == "2010-02-01"]
    assert february == []


def test_missing_values_stay_null(conn, load, row):
    load([row(description=None, customer_id=None)])
    query = """SELECT s.description, s.customer_id, l.description, i.customer_id, p.description
        FROM staging.transaction_line s, core.invoice_line l, core.invoice i, core.product p"""
    assert conn.execute(query).fetchall() == [(None,) * 5]


def test_money_is_exact(conn, load, row):
    """0.1 and 0.001 have no exact binary form, so float arithmetic would drift here."""
    rows = [row(invoice=500001 + i, quantity=1, price=0.1) for i in range(30)]
    rows.append(row(invoice=500100, quantity=80995, price=38970.123))
    rows.append(row(invoice=500101, quantity=3, price=0.001))
    load(rows)

    assert scalar(conn, "SELECT sum(line_total) FROM core.invoice_line WHERE unit_price = 0.1") == (
        Decimal("3.000")
    )
    query = "SELECT line_total FROM core.invoice_line WHERE invoice_no = '{}'"
    assert scalar(conn, query.format(500100)) == 80995 * Decimal("38970.123")
    assert scalar(conn, query.format(500101)) == Decimal("0.003")


def test_price_with_too_many_decimals_is_refused_not_rounded(conn, load, row):
    with pytest.raises(psycopg.errors.CheckViolation):
        load([row(price=1.2345)])


def test_kpi_queries_match_hand_calculated_values(conn, load, sample):
    load(*sample)
    results = run_queries(conn, SQL_DIR)

    # Gross 20 + 20 + 10 + 3 + 3; reversals 8 (same day), 2 (later) and 9 (no matching sale)
    everything = results["01_sales_summary"].rows[-1]
    assert everything == (
        "all",
        *(Decimal(v) for v in ("56", "-8", "-2", "-9", "37", "18", "-7.5")),
    )
    orders = {r[0]: r[1:] for r in results["03_average_order_value"].rows}
    assert orders["all"] == (4, Decimal(56), Decimal("14.00"), Decimal(3))

    rates = {r[0]: r for r in results["08_reversal_rates"].rows}
    assert rates["cancellation (inferred)"][5:] == (Decimal(8), Decimal("0.1429"))
    assert rates["return (inferred)"][5:] == (Decimal(2), Decimal("0.0357"))
    assert rates["all reversals"][3:] == (3, Decimal("0.7500"), Decimal(19), Decimal("0.3393"))

    countries = {r[0]: r[1:5] for r in results["07_country_performance"].rows}
    assert countries["France"] == (1, 1, Decimal(3), Decimal(3))
    assert countries["United Kingdom"] == (3, 1, Decimal(53), Decimal(34))
    assert [r[0] for r in results["06_product_performance"].rows] == ["85048"]


def test_monthly_change_needs_complete_neighbouring_months(conn, load, row):
    load(
        [
            row(invoice=500001, quantity=2, price=5.0, date="2010-01-10 10:00"),
            row(invoice=500002, quantity=3, price=5.0, date="2010-02-10 10:00"),
            row(invoice=500003, quantity=3, price=5.0, date="2010-04-10 10:00"),
            row(invoice=500004, quantity=9, price=5.0, date="2010-05-09 10:00"),
        ]
    )
    rows = run_queries(conn, SQL_DIR)["02_monthly_revenue"].rows
    assert [(r[0].month, r[4], r[6]) for r in rows] == [
        (1, None, True),
        (2, Decimal("0.5000"), True),
        (4, None, True),  # March has no data
        (5, None, False),  # the data ends on 9 May
    ]


def test_reconciliation_passes_and_detects_changes(conn, load, sample):
    _, df = load(*sample)
    profile = build_profile(df)
    checks = reconcile(conn, profile)
    assert [c.name for c in checks if not c.matches] == []
    assert "checks match exactly" in render_analytics_report(
        run_queries(conn, SQL_DIR), checks, "18"
    )

    conn.execute("UPDATE core.invoice_line SET unit_price = 2.01 WHERE source_row = 2")
    failed = {c.name for c in reconcile(conn, profile) if not c.matches}
    assert {"Gross product sales", "Net product sales", "2010-01: value"} <= failed


def test_rfm_in_sql_matches_python(conn, load, sample, row):
    first, second = sample
    for i in range(12):  # ties in every metric, and prices with three decimals
        first.append(
            row(
                invoice=510000 + i,
                customer_id=15000 + i % 7,
                quantity=1 + i % 3,
                price=0.125,
                date=f"2010-0{1 + i % 4}-15 10:00",
            )
        )
    _, df = load(first, second)
    rfm = customer_rfm(df)
    assert len(rfm) == 9
    assert compare_rfm(conn, rfm) == []

    rfm.loc["13085", "monetary"] += 0.001
    assert compare_rfm(conn, rfm) == ["13085"]


@pytest.mark.parametrize("last", ["2010-06-30 09:00", "2010-06-29 09:00"])
def test_cohorts_in_sql_match_python(conn, load, row, last):
    dates = ["2010-01-31 23:59", "2010-02-01 00:00", "2010-04-10 10:00", last]
    rows = [
        row(invoice=500000 + 10 * i + c, customer_id=14000 + c, date=date)
        for i, date in enumerate(dates)
        for c in range(i % 3, 4)
    ]
    rows.append(row(invoice=500999, customer_id=None, date="2010-03-10 10:00"))
    _, df = load(rows)
    retention = cohort_retention(customer_orders(df), df["invoice_date"].max().normalize())
    assert compare_cohorts(conn, retention)
    assert retention["month_number"].max() == (5 if last.startswith("2010-06-30") else 4)


def test_power_bi_export_is_a_consistent_star(conn, load, sample, tmp_path):
    load(*sample)
    scores = pd.DataFrame(
        {"churn_probability": [0.25], "is_flagged": [False]},
        index=pd.Index(["14000"], name="customer_id"),
    )
    counts = export_tables(conn, scores, tmp_path / "bi")
    customers = pd.read_csv(tmp_path / "bi" / "dim_customer.csv", dtype=str, index_col=0)
    fact = pd.read_csv(tmp_path / "bi" / "fact_sales.csv")

    assert counts["dim_customer"] == 3
    assert customers["segment"]["Unknown"] == "No customer ID"
    assert customers["churn_probability"]["14000"] == "0.25"
    assert fact.loc[fact["value_component"] == "gross_product_sale", "amount"].sum() == 56
    assert expected_values(conn)["Net Product Sales"] == 37
    assert expected_values(conn)["Orders"] == 4


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO core.customer VALUES ('123')",
        "UPDATE core.invoice SET customer_id = '99999'",
        "UPDATE core.invoice_line SET quantity = 0",
        "UPDATE core.invoice_line SET unit_price = 0 WHERE record_class = 'customer_sale'",
        "UPDATE core.invoice_line SET value_component = 'product_return'"
        " WHERE record_class = 'customer_sale'",
        "INSERT INTO core.invoice_line (invoice_no, stock_code, quantity, unit_price, line_at,"
        " record_class, value_component, is_repeated_line, source_file_id, source_sheet,"
        " source_row)"
        " SELECT invoice_no, stock_code, quantity, unit_price, line_at, record_class,"
        " value_component, is_repeated_line, source_file_id, source_sheet, source_row"
        " FROM core.invoice_line",
    ],
)
def test_constraints_reject_invalid_rows(conn, load, sample, statement):
    load(*sample)
    with pytest.raises(psycopg.errors.IntegrityError):
        conn.execute(statement)
