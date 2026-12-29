import pytest

from segmentiq.transactions import SHEETS, classify_transactions, read_workbook


@pytest.fixture
def classify(write_workbook):
    def run(first, second=()):
        return classify_transactions(read_workbook(write_workbook(first, list(second))))

    return run


def test_read_normalizes_identifiers_and_keeps_lineage(write_workbook, row):
    path = write_workbook([row(), row(invoice="C500002", customer_id=None)], [row(stock_code="M")])
    df = read_workbook(path)

    assert df["invoice"].tolist() == ["500001", "C500002", "500001"]
    assert df["stock_code_raw"].tolist() == ["85048", "85048", "M"]
    assert df["customer_id"].isna().tolist() == [False, True, False]
    assert df["customer_id"].iloc[0] == "13085"
    assert df["source_sheet"].tolist() == [SHEETS[0], SHEETS[0], SHEETS[1]]
    assert df["source_row"].tolist() == [2, 3, 2]


def test_read_rejects_unexpected_columns(write_workbook, row):
    header = ["Invoice", "Code", "Description", "Quantity", "InvoiceDate", "Price", "ID", "Country"]
    with pytest.raises(ValueError, match="Unexpected columns"):
        read_workbook(write_workbook([row()], [row()], header=header))


def test_read_rejects_fractional_quantity(write_workbook, row):
    with pytest.raises(ValueError, match="fractional"):
        read_workbook(write_workbook([row(quantity=1.5)], []))


def test_overlap_is_matched_by_occurrence(classify, row):
    """Two copies in the first sheet absorb two of three in the second."""
    df = classify([row(), row()], [row(), row(), row(), row(invoice=500009)])

    assert df["is_sheet_overlap"].tolist() == [False, False, True, True, False, False]
    assert df["is_repeated_line"].tolist() == [False, True, False, False, True, False]


def test_overlap_matches_rows_with_missing_values(classify, row):
    blank = row(customer_id=None, description=None)
    assert classify([blank], [blank])["is_sheet_overlap"].tolist() == [False, True]


def test_rows_differing_in_any_field_are_not_overlap(classify, row):
    df = classify([row()], [row(price=1.51), row(quantity=3), row(country="France")])
    assert not df["is_sheet_overlap"].any()
    assert not df["is_repeated_line"].any()


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, "customer_sale"),
        ({"customer_id": None}, "anonymous_sale"),
        ({"invoice": "C500001", "quantity": -2}, "cancellation"),
        ({"invoice": "C500001", "quantity": 1, "stock_code": "M"}, "cancellation"),
        ({"invoice": "A500001", "stock_code": "B", "price": -5.0}, "accounting_adjustment"),
        ({"stock_code": "POST"}, "non_product"),
        ({"stock_code": "m"}, "non_product"),
        ({"stock_code": "gift_0001_30"}, "non_product"),
        ({"stock_code": "TEST001"}, "non_product"),
        ({"stock_code": "DCGS0058"}, "customer_sale"),
        ({"quantity": -4, "price": 0.0, "customer_id": None}, "non_positive_quantity"),
        ({"price": 0.0}, "non_positive_price"),
    ],
)
def test_record_class(classify, row, changes, expected):
    assert classify([row(**changes)])["record_class"].tolist() == [expected]


def test_classification_keeps_rows_and_source_values(write_workbook, row):
    raw = read_workbook(
        write_workbook([row(), row(price=0.0)], [row(), row(stock_code=" 85123a ")])
    )
    df = classify_transactions(raw)

    assert df[raw.columns].equals(raw)
    assert df["stock_code"].iloc[3] == "85123A"
    assert df["record_class"].notna().all()


@pytest.mark.parametrize(
    ("code", "expected"),
    [("POST", "postage"), ("m", "manual"), ("gift_0001_30", "voucher"), ("TEST001", "test")],
)
def test_non_product_rows_are_kept_with_an_inferred_type(classify, row, code, expected):
    df = classify([row(stock_code=code), row(invoice="C500002", stock_code=code, quantity=-1)])
    assert df["non_product_type"].tolist() == [expected, expected]
    assert df["value_component"].tolist() == ["non_product_charge"] * 2


def test_products_have_no_non_product_type(classify, row):
    df = classify([row(), row(stock_code="PADS"), row(stock_code="DCGS0058")])
    assert df["non_product_type"].isna().all()
    assert not df["is_non_product"].any()


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"date": "2010-01-05 16:00"}, "product_cancellation"),
        ({"date": "2010-01-06 09:00"}, "product_return"),
        ({"date": "2010-01-05 09:00"}, "product_reversal_unlinked"),  # before the sale
        ({"quantity": -11}, "product_reversal_unlinked"),  # more than was sold
        ({"price": 1.6}, "product_reversal_unlinked"),
        ({"customer_id": 13086}, "product_reversal_unlinked"),
        ({"customer_id": None}, "product_reversal_unlinked"),
    ],
)
def test_reversal_component(classify, row, changes, expected):
    reversal = {"invoice": "C500002", "quantity": -4, "date": "2010-01-05 16:00"} | changes
    df = classify([row(quantity=10, date="2010-01-05 10:00"), row(**reversal)])
    assert df["value_component"].tolist() == ["gross_product_sale", expected]


def test_reversal_uses_the_latest_matching_sale(classify, row):
    df = classify(
        [
            row(invoice=500001, date="2010-01-05 10:00"),
            row(invoice=500002, date="2010-01-09 10:00"),
            row(invoice="C500003", quantity=-1, date="2010-01-09 11:00"),
        ]
    )
    assert df["value_component"].iloc[2] == "product_cancellation"


def test_overlap_copies_carry_no_value_component(classify, row):
    reversal = row(invoice="C500002", quantity=-1, date="2010-01-06 10:00")
    df = classify([row(), reversal], [row(), reversal])
    assert df["value_component"].tolist() == [
        "gross_product_sale",
        "product_return",
        "sheet_overlap",
        "sheet_overlap",
    ]
