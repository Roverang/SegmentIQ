"""Governed data products: contract checks, snapshots, and virtual against persisted access."""

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

from segmentiq.analytics import Check
from segmentiq.database import LOAD_LOCK
from segmentiq.markdown import count, money, table

VIRTUAL = "data_product"
PERSISTED = "data_product_snapshot"
DEMO_INVOICE = "999999"
DEMO_VALUE = Decimal("100.000")

# Totals taken straight from core in one scan, without the analytics views behind the products.
CORE_TOTALS = """
    WITH line AS MATERIALIZED (
        SELECT l.invoice_no, l.line_at, l.line_total, l.value_component, i.customer_id,
            l.value_component = 'gross_product_sale' AS is_sale
        FROM core.invoice_line AS l JOIN core.invoice AS i USING (invoice_no)
    ),
    acquired AS (
        SELECT min(line_at) AS first_at FROM line
        WHERE is_sale AND customer_id IS NOT NULL GROUP BY customer_id
    )
    SELECT
        count(DISTINCT customer_id) FILTER (WHERE is_sale) AS customers,
        count(DISTINCT invoice_no) FILTER (WHERE is_sale) AS orders,
        count(DISTINCT invoice_no) FILTER (WHERE is_sale AND customer_id IS NOT NULL)
            AS customer_orders,
        sum(line_total) FILTER (WHERE is_sale AND customer_id IS NOT NULL) AS customer_gross,
        sum(line_total) FILTER (WHERE value_component <> 'no_value') AS all_value,
        sum(line_total) FILTER (WHERE is_sale) AS gross,
        sum(line_total) FILTER (WHERE value_component = 'product_cancellation') AS cancellations,
        sum(line_total) FILTER (WHERE value_component = 'product_return') AS returns,
        sum(line_total) FILTER (WHERE value_component = 'product_reversal_unlinked') AS unlinked,
        count(*) FILTER (WHERE value_component IN (
            'product_cancellation', 'product_return', 'product_reversal_unlinked'
        )) AS reversal_lines,
        (SELECT count(*) FROM acquired WHERE first_at < (
            SELECT date_trunc('month', max(line_at)::date + 1) FROM line
        )) AS cohort_customers
    FROM line
"""
COMPONENT_TOTALS = {
    "sum(gross_product_sales)": "gross",
    "sum(inferred_cancellations)": "cancellations",
    "sum(inferred_returns)": "returns",
    "sum(unlinked_reversals)": "unlinked",
}
# Product -> {total in the product: the same total in CORE_TOTALS}
RECONCILIATION = {
    "sales_daily": {
        **COMPONENT_TOTALS,
        "sum(orders)": "orders",
        "sum(net_product_sales + non_product_charges + accounting_adjustments)": "all_value",
    },
    "customer_360": {
        "count(*)": "customers",
        "sum(orders)": "customer_orders",
        "sum(gross_product_sales)": "customer_gross",
    },
    "retention_monthly": {
        "sum(cohort_size) FILTER (WHERE month_number = 0)": "cohort_customers",
    },
    "returns_monthly": {**COMPONENT_TOTALS, "sum(reversal_lines)": "reversal_lines"},
}


@dataclass(frozen=True)
class Access:
    """How one snapshot compares with its view."""

    product: str
    view_rows: int
    snapshot_rows: int
    only_in_view: int
    only_in_snapshot: int
    table_bytes: int
    index_bytes: int

    @property
    def consistent(self) -> bool:
        return self.only_in_view == self.only_in_snapshot == 0


@dataclass(frozen=True)
class Stage:
    """The state of both access paths at one point of the source-change test."""

    name: str
    view_net_sales: Decimal
    snapshot_net_sales: Decimal
    different_rows: dict[str, int]
    is_stale: bool


def read_contracts(sql_dir: Path) -> dict[str, Any]:
    return json.loads((sql_dir / "data_product_contracts.json").read_text(encoding="utf-8"))


def apply_data_products(conn: psycopg.Connection, sql_dir: Path) -> None:
    with conn.transaction():
        conn.execute((sql_dir / "data_products.sql").read_text(encoding="utf-8"))


def is_stale(conn: psycopg.Connection) -> bool:
    row = conn.execute(f"SELECT is_stale FROM {VIRTUAL}.snapshot_status").fetchone()
    if row is None:
        raise RuntimeError("The database holds no load. Run the load step first.")
    return row[0]


def _refresh_all(conn: psycopg.Connection, products: list[str]) -> None:
    for name in products:
        conn.execute(
            sql.SQL("REFRESH MATERIALIZED VIEW {}").format(sql.Identifier(PERSISTED, name))
        )
    conn.execute(
        f"INSERT INTO {PERSISTED}.refresh_run (load_run_id) "
        "SELECT max(load_run_id) FROM staging.load_run"
    )


def refresh_snapshots(conn: psycopg.Connection, products: list[str]) -> None:
    """Rebuild every snapshot from one state of the data. An error keeps all the old snapshots."""
    # The lock is taken before the transaction, so that its snapshot of the data is not older than a
    # load that the lock had to wait for.
    conn.execute("SELECT pg_advisory_lock(%s)", (LOAD_LOCK,))
    previous = conn.isolation_level
    try:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        with conn.transaction():
            _refresh_all(conn, products)
    finally:
        conn.isolation_level = previous
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOAD_LOCK,))
    # Fresh statistics for queries, and no unused pages in the measured sizes
    for name in products:
        conn.execute(sql.SQL("VACUUM (ANALYZE) {}").format(sql.Identifier(PERSISTED, name)))


def core_totals(conn: psycopg.Connection) -> dict[str, Any]:
    cursor = conn.execute(CORE_TOTALS)
    return dict(zip([column.name for column in cursor.description], cursor.fetchone(), strict=True))


def check_products(
    conn: psycopg.Connection,
    contracts: dict[str, Any],
    core: dict[str, Any],
    schema: str = VIRTUAL,
) -> list[Check]:
    """Check schema, keys, missing values and rules, and reconcile totals with core_totals()."""
    checks: list[Check] = []

    def add(name: str, expected: Any, actual: Any) -> None:
        checks.append(Check(name, Decimal(expected or 0), Decimal(actual or 0)))

    for name, contract in contracts["products"].items():
        relation = sql.Identifier(schema, name)
        found = conn.execute(sql.SQL("SELECT * FROM {} LIMIT 0").format(relation)).description
        actual = [(column.name, column.type_display) for column in found]
        expected = [(key, column["type"]) for key, column in contract["columns"].items()]
        differences = len(set(actual) ^ set(expected)) or int(actual != expected)
        add(f"{name}: columns that differ from the contract", 0, differences)
        if differences:
            continue  # the other checks need these columns
        broken_rows = "count(*) FILTER (WHERE ({}) IS NOT TRUE)"
        measures = {
            f"{name}: rows with a repeated key": (
                f"count(*) - count(DISTINCT ({', '.join(contract['key'])}))",
                0,
            ),
            f"{name}: rows with a missing value": (
                broken_rows.format(f"num_nulls({', '.join(contract['columns'])}) = 0"),
                0,
            ),
            **{
                f'{name}: rows that break "{rule}"': (broken_rows.format(condition), 0)
                for rule, condition in contract["checks"].items()
            },
            **{
                f"{name}: {total} same as core": (total, core[source])
                for total, source in RECONCILIATION[name].items()
            },
        }
        # One query per product, so that a view is calculated once.
        expressions = sql.SQL(", ".join(expression for expression, _ in measures.values()))
        row = conn.execute(sql.SQL("SELECT {} FROM {}").format(expressions, relation)).fetchone()
        for (label, (_, value)), result in zip(measures.items(), row, strict=True):
            add(label, value, result)
    return checks


def compare_access(conn: psycopg.Connection, products: list[str]) -> list[Access]:
    """Compare every row of each snapshot with its view, and measure the storage."""
    results = []
    for name in products:
        row = conn.execute(
            sql.SQL(
                """
                WITH v AS MATERIALIZED (SELECT * FROM {view}),
                s AS MATERIALIZED (SELECT * FROM {snapshot})
                SELECT (SELECT count(*) FROM v), (SELECT count(*) FROM s),
                    (SELECT count(*) FROM (SELECT * FROM v EXCEPT ALL SELECT * FROM s) AS a),
                    (SELECT count(*) FROM (SELECT * FROM s EXCEPT ALL SELECT * FROM v) AS b),
                    pg_table_size({name}::regclass), pg_indexes_size({name}::regclass)
                """
            ).format(
                view=sql.Identifier(VIRTUAL, name),
                snapshot=sql.Identifier(PERSISTED, name),
                name=sql.Literal(f"{PERSISTED}.{name}"),
            )
        ).fetchone()
        results.append(Access(name, *row))
    return results


def _stage(conn: psycopg.Connection, name: str, products: list[str]) -> Stage:
    totals = [
        conn.execute(f"SELECT sum(net_product_sales) FROM {schema}.sales_daily").fetchone()[0]
        for schema in (VIRTUAL, PERSISTED)
    ]
    different = {a.product: a.only_in_view for a in compare_access(conn, products)}
    return Stage(name, *totals, different, is_stale(conn))


def _add_order(conn: psycopg.Connection) -> None:
    """Add one order of 100.00 GBP on the last day, for the customer with the lowest ID."""
    conn.execute(
        """
        WITH last AS (
            SELECT l.*, (SELECT max(line_at) FROM core.invoice_line) AS day, i.country,
                (SELECT min(customer_id) FROM core.customer) AS customer
            FROM core.invoice_line AS l JOIN core.invoice AS i USING (invoice_no)
            WHERE l.value_component = 'gross_product_sale'
            ORDER BY l.invoice_line_id DESC LIMIT 1
        ),
        staged AS (
            INSERT INTO staging.transaction_line
            SELECT source_file_id, source_sheet, 99999999, %(invoice)s, stock_code, description, 1,
                day, %(value)s, customer, country FROM last
        ),
        invoiced AS (
            INSERT INTO core.invoice (invoice_no, customer_id, country, invoiced_at)
            SELECT %(invoice)s, customer, country, day FROM last
        )
        INSERT INTO core.invoice_line (
            invoice_no, stock_code, description, quantity, unit_price, line_at, record_class,
            value_component, is_repeated_line, source_file_id, source_sheet, source_row
        )
        SELECT %(invoice)s, stock_code, description, 1, %(value)s, day, 'customer_sale',
            'gross_product_sale', false, source_file_id, source_sheet, 99999999 FROM last
        """,
        {"invoice": DEMO_INVOICE, "value": DEMO_VALUE},
    )
    conn.execute(
        """
        INSERT INTO staging.load_run
            (source_file_id, processed_sha256, source_rows, overlap_rows, core_rows)
        SELECT source_file_id, processed_sha256, source_rows + 1, overlap_rows, core_rows + 1
        FROM staging.load_run ORDER BY load_run_id DESC LIMIT 1
        """
    )


def try_source_change(conn: psycopg.Connection, products: list[str]) -> list[Stage]:
    """Add an order, look at both access paths, refresh, and look again. Then undo everything."""
    with conn.transaction(force_rollback=True):
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOAD_LOCK,))
        stages = [_stage(conn, "Before the change", products)]
        _add_order(conn)
        stages.append(_stage(conn, "After the change", products))
        _refresh_all(conn, products)
        stages.append(_stage(conn, "After the refresh", products))
    return stages


def _size(size: int) -> str:
    return f"{size / 1024:,.0f} kB"


def render_report(
    contracts: dict[str, Any],
    checks: dict[str, list[Check]],
    access: list[Access],
    stages: list[Stage],
) -> str:
    """Write the catalog and the measured results. Call it only with checks that match."""
    products = contracts["products"]
    lines = [
        "# Data products: catalog and measured results",
        "",
        "Generated by `segmentiq-data products`. Do not edit. The catalog comes from",
        "`sql/data_product_contracts.json`, and the numbers from the loaded PostgreSQL database.",
        "For the design, see [governed data products](../docs/data_products.md).",
        "",
        "## Results",
        "",
        "Each check ran on the virtual views and on the persisted snapshots.",
        "",
        table(
            ["Access", "Checks", "Failed"],
            [
                [name, len(found), sum(not check.matches for check in found)]
                for name, found in checks.items()
            ],
        ),
        "",
        "### Reconciliation with the core tables",
        "",
        table(
            ["Total", "Core and both access paths"],
            [
                [f"`{check.name.removesuffix(' same as core')}`", f"{check.actual.normalize():,f}"]
                for check in next(iter(checks.values()))
                if check.name.endswith(" same as core")
            ],
        ),
        "",
        "### Snapshots compared with views",
        "",
        "Every row was compared. A view stores no rows, so its size is zero.",
        "",
        table(
            ["Product", "Rows", "Rows that differ", "Snapshot data", "Snapshot index"],
            [
                [
                    f"`{a.product}`",
                    count(a.view_rows),
                    a.only_in_view + a.only_in_snapshot,
                    _size(a.table_bytes),
                    _size(a.index_bytes),
                ]
                for a in access
            ],
        ),
        "",
        "### Before and after a source change",
        "",
        f"One order of {money(DEMO_VALUE)} was added to the source tables together with a new load",
        "record, and everything was rolled back afterwards. The last columns count the rows of",
        "each view that the snapshot does not hold.",
        "",
        table(
            ["State", "Net sales, view", "Net sales, snapshot", "Reported stale"]
            + [f"`{name}`" for name in products],
            [
                [
                    stage.name,
                    money(stage.view_net_sales),
                    money(stage.snapshot_net_sales),
                    "yes" if stage.is_stale else "no",
                    *(count(stage.different_rows[name]) for name in products),
                ]
                for stage in stages
            ],
        ),
        "",
        "## Catalog",
        "",
        f"- Contract version: {contracts['version']}",
        f"- Owner: {contracts['owner']}",
        f"- Source: {contracts['source']}",
        f"- Refresh of views: {contracts['refresh_policy']['virtual']}",
        f"- Refresh of snapshots: {contracts['refresh_policy']['persisted']}",
    ]
    for name, contract in products.items():
        lines += [
            "",
            f"### {contract['title']}",
            "",
            f"`{VIRTUAL}.{name}` (view) and `{PERSISTED}.{name}` (snapshot)",
            "",
            contract["description"],
            "",
            f"- One row per: {', '.join(f'`{key}`' for key in contract['key'])}",
            f"- Built from: {', '.join(f'`{source}`' for source in contract['lineage'])}",
            f"- Rules checked: {'; '.join(contract['checks'])}",
            "",
            table(
                ["Column", "Type", "Definition"],
                [
                    [f"`{key}`", column["type"], column["description"]]
                    for key, column in contract["columns"].items()
                ],
            ),
        ]
    return "\n".join(lines) + "\n"
