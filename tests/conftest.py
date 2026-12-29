from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook

from segmentiq.transactions import COLUMNS, SHEETS

Row = list[object]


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
