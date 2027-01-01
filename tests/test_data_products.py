"""Data products against a real PostgreSQL server, on the hand-calculated sample."""

from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from segmentiq.data_products import (
    DEMO_VALUE,
    PERSISTED,
    VIRTUAL,
    apply_data_products,
    check_products,
    compare_access,
    core_totals,
    is_stale,
    read_contracts,
    refresh_snapshots,
    render_report,
    try_source_change,
)

SQL_DIR = Path(__file__).parents[1] / "sql"
CONTRACTS = read_contracts(SQL_DIR)
NAMES = list(CONTRACTS["products"])


@pytest.fixture
def published(conn, load, sample):
    load(*sample)
    apply_data_products(conn, SQL_DIR)
    refresh_snapshots(conn, NAMES)
    return conn


def one(conn, query):
    return conn.execute(query).fetchone()


def failures(conn, schema=VIRTUAL):
    return [
        check.name
        for check in check_products(conn, CONTRACTS, core_totals(conn), schema)
        if not check.matches
    ]


def consistent(conn):
    return all(access.consistent for access in compare_access(conn, NAMES))


@pytest.mark.parametrize("schema", [VIRTUAL, PERSISTED])
def test_products_match_hand_calculated_values(published, schema):
    sales = one(
        published,
        f"""SELECT sum(orders), sum(gross_product_sales), sum(net_product_sales),
            sum(non_product_charges), sum(accounting_adjustments) FROM {schema}.sales_daily""",
    )
    assert sales == (4, 56, 37, 18, Decimal("-7.5"))
    assert one(
        published,
        f"""SELECT latest_country, orders, net_product_sales, is_returning, cohort_month::text
            FROM {schema}.customer_360 WHERE customer_id = '14000'""",
    ) == ("France", 1, 3, False, "2011-11-01")
    assert one(published, f"SELECT count(*) FROM {schema}.customer_360") == (2,)
    reversals = one(
        published,
        f"""SELECT sum(reversal_lines), sum(units_reversed), sum(inferred_cancellations),
            sum(inferred_returns), sum(unlinked_reversals) FROM {schema}.returns_monthly""",
    )
    assert reversals == (3, 6, -8, -2, -9)
    assert one(
        published,
        f"""SELECT cohort_size, active_customers, retention_rate, may_include_older_customers
            FROM {schema}.retention_monthly
            WHERE cohort_month = '2010-01-01' AND month_number = 11""",
    ) == (1, 1, 1, True)


@pytest.mark.parametrize("schema", [VIRTUAL, PERSISTED])
def test_contracts_hold(published, schema):
    checks = check_products(published, CONTRACTS, core_totals(published), schema)
    assert len(checks) == 40
    assert failures(published, schema) == []


def test_checks_detect_broken_products(published):
    published.execute(
        """
        CREATE OR REPLACE VIEW data_product.customer_360 AS
        SELECT customer_id, NULL::text AS latest_country, first_order_date, last_order_date,
            cohort_month, recency_days, orders, gross_product_sales, net_product_sales,
            is_returning, 9 AS r_score, f_score, m_score, segment
        FROM data_product_snapshot.customer_360
        UNION ALL SELECT * FROM data_product_snapshot.customer_360
        """
    )
    found = failures(published)
    assert "customer_360: rows with a repeated key" in found
    assert "customer_360: rows with a missing value" in found
    assert 'customer_360: rows that break "Scores are between 1 and 5"' in found
    assert "customer_360: sum(orders) same as core" in found
    assert failures(published, PERSISTED) == []


def test_a_changed_column_breaks_the_contract(published):
    published.execute("ALTER VIEW data_product.sales_daily RENAME COLUMN orders TO order_count")
    assert failures(published) == ["sales_daily: columns that differ from the contract"]


def test_view_follows_a_new_load_and_snapshot_waits_for_refresh(published, load, sample, row):
    first, second = sample
    load(first, [*second, row(invoice=500010, quantity=1, price=4.0, date="2011-11-30 11:00")])
    apply_data_products(published, SQL_DIR)
    net = "SELECT sum(net_product_sales) FROM {}.sales_daily"

    assert one(published, net.format(VIRTUAL)) == (41,)
    assert one(published, net.format(PERSISTED)) == (37,)
    assert is_stale(published)
    assert not consistent(published)
    assert failures(published) == []
    assert "sales_daily: sum(gross_product_sales) same as core" in failures(published, PERSISTED)

    refresh_snapshots(published, NAMES)
    assert one(published, net.format(PERSISTED)) == (41,)
    assert not is_stale(published)
    assert consistent(published)
    assert failures(published, PERSISTED) == []


def test_failed_refresh_keeps_every_snapshot(published, load, sample, row):
    first, second = sample
    load(first, [*second, row(invoice=500010, date="2011-11-30 11:00")])
    before = one(published, f"SELECT sum(orders) FROM {PERSISTED}.sales_daily")
    with pytest.raises(psycopg.errors.UndefinedTable):
        refresh_snapshots(published, ["sales_daily", "missing"])

    assert one(published, f"SELECT sum(orders) FROM {PERSISTED}.sales_daily") == before
    assert is_stale(published)
    refresh_snapshots(published, NAMES)  # the lock and the connection are usable again
    assert not is_stale(published)


def test_direct_change_is_found_by_comparison_but_not_by_load_status(published):
    published.execute(
        "UPDATE core.invoice_line SET unit_price = unit_price + 1 WHERE invoice_no = '500009'"
    )
    assert not is_stale(published)
    assert not consistent(published)


def test_source_change_trial_leaves_no_trace(published):
    before, changed, refreshed = try_source_change(published, NAMES)

    assert before.view_net_sales == before.snapshot_net_sales == 37
    assert not before.is_stale and not any(before.different_rows.values())
    assert changed.view_net_sales == 37 + DEMO_VALUE and changed.snapshot_net_sales == 37
    assert changed.is_stale and changed.different_rows["sales_daily"] == 1
    assert refreshed.view_net_sales == refreshed.snapshot_net_sales == 37 + DEMO_VALUE
    assert not refreshed.is_stale and not any(refreshed.different_rows.values())

    assert one(published, "SELECT count(*) FROM core.invoice_line") == (11,)
    assert one(published, "SELECT count(*) FROM staging.load_run") == (1,)
    assert consistent(published) and not is_stale(published)


def test_report_describes_every_column(published):
    checks = {"Views": check_products(published, CONTRACTS, core_totals(published))}
    stages = try_source_change(published, NAMES)
    text = render_report(CONTRACTS, checks, compare_access(published, NAMES), stages)
    for name, contract in CONTRACTS["products"].items():
        assert f"`{VIRTUAL}.{name}`" in text
        for column in contract["columns"].values():
            assert column["description"] in text
