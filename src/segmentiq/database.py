"""Load the classified transactions into PostgreSQL."""

import json
import os
from dataclasses import dataclass
from pathlib import Path

import psycopg
import pyarrow.parquet as pq
from psycopg import sql

from segmentiq.acquisition import sha256_of

BATCH_ROWS = 50_000
LOAD_LOCK = 502_2026  # any constant: it only has to be the same for every load

# Column in the processed file -> type in the temporary table
INCOMING = {
    "source_sheet": "text",
    "source_row": "integer",
    "invoice": "text",
    "stock_code_raw": "text",
    "stock_code": "text",
    "description": "text",
    "description_clean": "text",
    "quantity": "integer",
    "invoice_date": "timestamp",
    "price": "numeric",
    "customer_id": "text",
    "country": "text",
    "non_product_type": "text",
    "is_repeated_line": "boolean",
    "record_class": "text",
    "value_component": "text",
}


class LoadError(RuntimeError):
    """The data breaks a rule of the load. Nothing was changed."""


@dataclass(frozen=True)
class LoadResult:
    loaded: bool
    source_rows: int
    overlap_rows: int
    core_rows: int


def connect() -> psycopg.Connection:
    """Connect with DATABASE_URL, or with the standard PG* variables when it is not set."""
    return psycopg.connect(os.environ.get("DATABASE_URL", ""), autocommit=True)


def apply_schema(conn: psycopg.Connection, sql_dir: Path) -> None:
    for name in ("schema.sql", "views.sql"):
        conn.execute((sql_dir / name).read_text(encoding="utf-8"))


def _copy_incoming(conn: psycopg.Connection, processed: Path) -> None:
    columns = sql.SQL(", ").join(
        sql.SQL("{} {}").format(sql.Identifier(name), sql.SQL(kind))
        for name, kind in INCOMING.items()
    )
    conn.execute(sql.SQL("CREATE TEMP TABLE incoming ({}) ON COMMIT DROP").format(columns))
    # Read in batches to keep memory use low. Text COPY writes a float in its shortest exact form,
    # so 6.95 arrives as 6.95 and becomes an exact decimal.
    with conn.cursor() as cursor, cursor.copy("COPY incoming FROM STDIN") as copy:
        for batch in pq.ParquetFile(processed).iter_batches(BATCH_ROWS, columns=list(INCOMING)):
            for row in zip(*(batch.column(name).to_pylist() for name in INCOMING), strict=True):
                copy.write_row(row)
    conn.execute("ANALYZE incoming")


def _require_consistent_keys(conn: psycopg.Connection) -> None:
    """Refuse data where picking one value per invoice or product would hide a conflict."""
    checks = {
        "invoices with several customers or countries": """
            SELECT invoice FROM incoming WHERE record_class <> 'sheet_overlap' GROUP BY invoice
            HAVING count(DISTINCT country) > 1 OR count(DISTINCT customer_id) > 1
                OR count(customer_id) NOT IN (0, count(*))""",
        "stock codes with several non-product types": """
            SELECT stock_code FROM incoming GROUP BY stock_code
            HAVING count(DISTINCT coalesce(non_product_type, '')) > 1""",
    }
    for problem, query in checks.items():
        found = [row[0] for row in conn.execute(query + " LIMIT 5")]
        if found:
            raise LoadError(f"Found {problem}, for example {', '.join(found)}")


def _register_source(conn: psycopg.Connection, provenance: dict) -> int:
    workbook = provenance["workbook"]
    row = conn.execute(
        """
        INSERT INTO staging.source_file
            (file_name, sha256, byte_size, source_url, doi, license, citation, retrieved_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (sha256) DO UPDATE SET file_name = excluded.file_name
        RETURNING source_file_id
        """,
        (
            workbook["name"],
            workbook["sha256"],
            workbook["bytes"],
            provenance["download_url"],
            provenance["doi"],
            provenance["license"],
            provenance["citation"],
            provenance["retrieved_at_utc"],
        ),
    ).fetchone()
    return row[0]


def _replace_tables(conn: psycopg.Connection, source_file_id: int) -> None:
    conn.execute(
        """
        TRUNCATE core.invoice_line, core.invoice, core.product, core.customer,
            staging.transaction_line RESTART IDENTITY
        """
    )
    conn.execute(
        """
        INSERT INTO staging.transaction_line
        SELECT %s, source_sheet, source_row, invoice, stock_code_raw, description, quantity,
            invoice_date, price, customer_id, country
        FROM incoming
        """,
        (source_file_id,),
    )
    conn.execute("DELETE FROM incoming WHERE record_class = 'sheet_overlap'")
    conn.execute(
        """
        INSERT INTO core.customer
        SELECT DISTINCT customer_id FROM incoming WHERE customer_id IS NOT NULL
        """
    )
    # Prefer labels from sales, because other rows often hold stock notes such as "damaged".
    conn.execute(
        """
        INSERT INTO core.product (stock_code, description, non_product_type)
        SELECT DISTINCT ON (stock_code) stock_code, description_clean, non_product_type
        FROM (
            SELECT stock_code, description_clean, min(non_product_type) AS non_product_type,
                count(*) FILTER (WHERE value_component = 'gross_product_sale') AS sales,
                count(*) AS lines
            FROM incoming
            GROUP BY stock_code, description_clean
        ) AS label
        ORDER BY stock_code, (description_clean IS NULL), sales DESC, lines DESC,
            description_clean COLLATE "C"
        """
    )
    conn.execute(
        """
        INSERT INTO core.invoice (invoice_no, customer_id, country, invoiced_at)
        SELECT invoice, min(customer_id), min(country), min(invoice_date)
        FROM incoming
        GROUP BY invoice
        """
    )
    # The next insert checks three foreign keys per row. Without fresh statistics on the tables that
    # were just refilled, a reload of the full dataset takes hours instead of minutes.
    conn.execute("ANALYZE staging.transaction_line, core.customer, core.product, core.invoice")
    conn.execute(
        """
        INSERT INTO core.invoice_line (
            invoice_no, stock_code, description, quantity, unit_price, line_at, record_class,
            value_component, is_repeated_line, source_file_id, source_sheet, source_row
        )
        SELECT invoice, stock_code, description, quantity, price, invoice_date, record_class,
            value_component, is_repeated_line, %s, source_sheet, source_row
        FROM incoming
        ORDER BY source_sheet, source_row
        """,
        (source_file_id,),
    )


def load_transactions(
    conn: psycopg.Connection,
    processed: Path,
    provenance_file: Path,
    sql_dir: Path,
    *,
    force: bool = False,
) -> LoadResult:
    """Replace the database contents with the processed file, in one transaction.

    Loading the same file again changes nothing. Any error rolls everything back, so the previous
    contents stay in place.
    """
    fingerprint = sha256_of(processed)
    provenance = json.loads(provenance_file.read_text(encoding="utf-8"))
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOAD_LOCK,))
        apply_schema(conn, sql_dir)
        last = conn.execute(
            """
            SELECT processed_sha256, source_rows, overlap_rows, core_rows
            FROM staging.load_run ORDER BY load_run_id DESC LIMIT 1
            """
        ).fetchone()
        if last and last[0] == fingerprint and not force:
            return LoadResult(False, *last[1:])

        _copy_incoming(conn, processed)
        _require_consistent_keys(conn)
        source_file_id = _register_source(conn, provenance)
        source_rows, overlap_rows = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE record_class = 'sheet_overlap') FROM incoming"
        ).fetchone()
        _replace_tables(conn, source_file_id)
        staged, core_rows = conn.execute(
            """
            SELECT (SELECT count(*) FROM staging.transaction_line),
                (SELECT count(*) FROM core.invoice_line)
            """
        ).fetchone()
        expected = pq.ParquetFile(processed).metadata.num_rows
        if not expected == source_rows == staged == overlap_rows + core_rows:
            raise LoadError(
                f"Row counts differ: file {expected}, staging {staged}, "
                f"core {core_rows}, overlap {overlap_rows}"
            )
        conn.execute(
            """
            INSERT INTO staging.load_run
                (source_file_id, processed_sha256, source_rows, overlap_rows, core_rows)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (source_file_id, fingerprint, source_rows, overlap_rows, core_rows),
        )
    conn.execute(
        "ANALYZE staging.transaction_line, core.customer, core.product, core.invoice, "
        "core.invoice_line"
    )
    return LoadResult(True, source_rows, overlap_rows, core_rows)
