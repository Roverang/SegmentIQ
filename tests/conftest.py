import json
import os
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pandas as pd
import psycopg
import pytest
from openpyxl import Workbook
from psycopg import sql

from segmentiq.database import load_transactions
from segmentiq.transactions import COLUMNS, SHEETS, classify_transactions, read_workbook

Row = list[object]
SERVER = os.environ.get("SEGMENTIQ_TEST_DATABASE_URL")
SQL_DIR = Path(__file__).parents[1] / "sql"


def make_row(
    invoice: object = 500001,
    stock_code: object = 85048,
    quantity: int = 2,
    date: str = "2010-01-05 10:00",
    price: float = 1.5,
    customer_id: object = 13085,
    description: object = "GLASS BALL",
    country: str = "United Kingdom",
) -> Row:
    when = datetime.fromisoformat(date)
    return [invoice, stock_code, description, quantity, when, price, customer_id, country]


@pytest.fixture
def row() -> Callable[..., Row]:
    return make_row


@pytest.fixture
def write_workbook(tmp_path: Path) -> Callable[..., Path]:
    def write(first: list[Row], second: list[Row], header: list[str] | None = None) -> Path:
        book = Workbook()
        book.remove(book.active)
        for name, rows in zip(SHEETS, (first, second), strict=True):
            sheet = book.create_sheet(name)
            sheet.append(header or list(COLUMNS))
            for values in rows:
                sheet.append(values)
        path = tmp_path / "workbook.xlsx"
        book.save(path)
        return path

    return write


@pytest.fixture
def make_orders() -> Callable[..., pd.DataFrame]:
    """Build an orders table from (customer, date) pairs."""

    def build(*pairs: tuple[str, str]) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "invoice": [str(500000 + i) for i in range(len(pairs))],
                "customer_id": [customer for customer, _ in pairs],
                "ordered_at": pd.to_datetime([date for _, date in pairs], format="ISO8601"),
                "value": 10.0,
            }
        )

    return build


@pytest.fixture(scope="module")
def database():
    """A temporary database, so no existing data is touched."""
    if not SERVER:
        pytest.skip("SEGMENTIQ_TEST_DATABASE_URL is not set")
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
        connection.execute(
            "DROP SCHEMA IF EXISTS data_product, data_product_snapshot, analytics, core, staging "
            "CASCADE"
        )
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
