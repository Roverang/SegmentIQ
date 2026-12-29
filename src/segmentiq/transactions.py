"""Read both worksheets, combine them and classify every row without dropping any."""

from pathlib import Path

import numpy as np
import pandas as pd
from python_calamine import CalamineWorkbook

SHEETS = ("Year 2009-2010", "Year 2010-2011")
COLUMNS = {
    "Invoice": "invoice",
    "StockCode": "stock_code_raw",
    "Description": "description",
    "Quantity": "quantity",
    "InvoiceDate": "invoice_date",
    "Price": "price",
    "Customer ID": "customer_id",
    "Country": "country",
}
SOURCE_FIELDS = list(COLUMNS.values())
TEXT_FIELDS = ["invoice", "stock_code_raw", "description", "customer_id", "country"]

# Codes that are not products, by type. UCI does not document these codes: the types are
# inferred from the descriptions in the data.
NON_PRODUCT_TYPES = {
    "POST": "postage",
    "DOT": "postage",
    "C2": "postage",
    "C3": "postage",
    "BANK CHARGES": "fee",
    "AMAZONFEE": "fee",
    "CRUK": "fee",
    "M": "manual",
    "ADJUST": "manual",
    "ADJUST2": "manual",
    "D": "discount",
    "S": "sample",
    "B": "bad_debt",
}
NON_PRODUCT_PREFIXES = {"GIFT": "voucher", "TEST": "test"}

# Every row gets exactly one class. The order is the order of precedence.
RECORD_CLASSES = (
    "sheet_overlap",
    "accounting_adjustment",
    "cancellation",
    "non_product",
    "non_positive_quantity",
    "non_positive_price",
    "anonymous_sale",
    "customer_sale",
)

# Every row also belongs to exactly one value component, so that amounts are never mixed.
VALUE_COMPONENTS = (
    "sheet_overlap",
    "accounting_adjustment",
    "non_product_charge",
    "product_cancellation",
    "product_return",
    "product_reversal_unlinked",
    "no_value",
    "gross_product_sale",
)
REVERSAL_COMPONENTS = ("product_cancellation", "product_return", "product_reversal_unlinked")


def _to_text(value: object) -> str | None:
    """Convert a cell to text. Excel stores identifiers such as 489434 as floats."""
    if value is None or value == "":
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def read_workbook(path: Path) -> pd.DataFrame:
    """Read both worksheets, keeping the sheet name and Excel row number of each record."""
    workbook = CalamineWorkbook.from_path(path)
    if tuple(workbook.sheet_names) != SHEETS:
        raise ValueError(f"Expected worksheets {SHEETS}, found {workbook.sheet_names}")

    frames = []
    for sheet in SHEETS:
        header, *rows = workbook.get_sheet_by_name(sheet).to_python(skip_empty_area=False)
        if header != list(COLUMNS):
            raise ValueError(f"Unexpected columns in {sheet!r}: {header}")
        frame = pd.DataFrame(rows, columns=SOURCE_FIELDS)
        for field in TEXT_FIELDS:
            frame[field] = pd.Series([_to_text(v) for v in frame[field]], dtype="str")
        frame["quantity"] = pd.to_numeric(frame["quantity"]).astype("float64")
        if (frame["quantity"] % 1 != 0).any():
            raise ValueError(f"Missing or fractional quantities in {sheet!r}")
        frame["quantity"] = frame["quantity"].astype("int64")
        frame["price"] = pd.to_numeric(frame["price"]).astype("float64")
        frame["invoice_date"] = pd.to_datetime(frame["invoice_date"])
        frame.insert(0, "source_sheet", sheet)
        frame.insert(1, "source_row", np.arange(2, len(frame) + 2))
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def infer_non_product_type(stock_code: pd.Series) -> pd.Series:
    """Return the inferred non-product type of each code, or null for a product."""
    inferred = stock_code.map(NON_PRODUCT_TYPES).astype("str")
    for prefix, name in NON_PRODUCT_PREFIXES.items():
        inferred = inferred.mask(stock_code.str.startswith(prefix), name)
    return inferred


def latest_matching_sale(df: pd.DataFrame) -> pd.Series:
    """Return the time of the latest plausible sale behind each cancelled product line.

    A match is a sale to the same customer of the same stock code at the same price, at or
    before the cancellation, for at least the cancelled quantity. The source holds no link
    between a cancellation and its sale, so a match is plausible and not proven.
    """
    keys = ["customer_id", "stock_code", "price"]
    cancelled = df[
        (df["record_class"] == "cancellation")
        & ~df["is_missing_customer"]
        & ~df["is_non_product"]
        & (df["quantity"] < 0)
    ]
    sales = df.loc[df["record_class"] == "customer_sale", [*keys, "quantity", "invoice_date"]]
    pairs = cancelled[[*keys, "quantity", "invoice_date"]].reset_index(names="line")
    pairs = pairs.merge(sales, on=keys, suffixes=("", "_sale"))
    pairs = pairs[
        (pairs["invoice_date_sale"] <= pairs["invoice_date"])
        & (pairs["quantity_sale"] >= -pairs["quantity"])
    ]
    return pairs.groupby("line")["invoice_date_sale"].max().reindex(df.index)


def assign_value_component(df: pd.DataFrame) -> np.ndarray:
    """Say what kind of value each row holds.

    UCI marks cancellations but does not separate voided orders from returned goods. The split
    is inferred from time: a reversal on the day of the matching sale is a cancellation, and a
    later one is a return. Reversals without a matching sale stay unlinked.
    """
    sale_time = latest_matching_sale(df)
    same_day = sale_time.dt.normalize() == df["invoice_date"].dt.normalize()
    return np.select(
        [
            df["is_sheet_overlap"],
            df["is_accounting_adjustment"],
            df["is_non_product"],
            df["is_cancellation"] & same_day,
            df["is_cancellation"] & sale_time.notna(),
            df["is_cancellation"],
            (df["quantity"] <= 0) | (df["price"] <= 0),
        ],
        VALUE_COMPONENTS[:-1],
        default=VALUE_COMPONENTS[-1],
    )


def classify_transactions(raw: pd.DataFrame) -> pd.DataFrame:
    """Add normalized identifiers, quality flags and one record class per row.

    A row is ``is_sheet_overlap`` when the same record, counted by occurrence, is already
    present in an earlier worksheet. ``is_repeated_line`` marks the second and later copies
    of an identical line within a worksheet. Those are flagged only, because the source has
    no line number that could tell an entry error from a genuine repeated line.
    """
    df = raw.copy()
    df["stock_code"] = df["stock_code_raw"].str.strip().str.upper()
    df["description_clean"] = df["description"].str.replace(r"\s+", " ", regex=True).str.strip()
    df["line_total"] = (df["quantity"] * df["price"]).round(4)

    record = df.groupby(SOURCE_FIELDS, dropna=False, sort=False).ngroup()
    occurrence = df.groupby([record, df["source_sheet"]], sort=False).cumcount()
    df["is_sheet_overlap"] = pd.DataFrame({"record": record, "n": occurrence}).duplicated()
    df["is_repeated_line"] = ~df["is_sheet_overlap"] & (occurrence > 0)

    df["is_cancellation"] = df["invoice"].str.startswith("C")
    df["is_accounting_adjustment"] = df["invoice"].str.startswith("A")
    df["is_missing_customer"] = df["customer_id"].isna()
    df["non_product_type"] = infer_non_product_type(df["stock_code"])
    df["is_non_product"] = df["non_product_type"].notna()

    df["record_class"] = np.select(
        [
            df["is_sheet_overlap"],
            df["is_accounting_adjustment"],
            df["is_cancellation"],
            df["is_non_product"],
            df["quantity"] <= 0,
            df["price"] <= 0,
            df["is_missing_customer"],
        ],
        RECORD_CLASSES[:-1],
        default=RECORD_CLASSES[-1],
    )
    df["value_component"] = assign_value_component(df)
    if len(df) != len(raw):
        raise AssertionError("Classification must keep every source row")
    return df
