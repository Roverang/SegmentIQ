import pandas as pd
import pytest

from segmentiq.rfm import SEGMENTS, customer_rfm, render_rfm_report, score_fifths, summarize_rfm
from segmentiq.transactions import classify_transactions, read_workbook


def test_scores_split_distinct_values_into_fifths():
    assert score_fifths(pd.Series(range(10))).tolist() == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]
    recency = score_fifths(pd.Series(range(10)), high_is_good=False)
    assert recency.tolist() == [5, 5, 4, 4, 3, 3, 2, 2, 1, 1]


def test_equal_values_share_a_score():
    scores = score_fifths(pd.Series([1, 1, 1, 1, 2, 2, 3, 4, 5, 9]))
    assert scores.tolist() == [1, 1, 1, 1, 3, 3, 4, 4, 5, 5]
    assert score_fifths(pd.Series([7, 7, 7])).tolist() == [1, 1, 1]


@pytest.fixture
def classified(write_workbook, row):
    rows = [
        row(invoice=500001, quantity=10, price=2.0, date="2010-01-05 10:00"),
        row(invoice="C500002", quantity=-4, price=2.0, date="2010-01-20 10:00"),
        row(invoice=500003, quantity=1, price=2.0, date="2010-03-01 18:00"),
        row(invoice=500004, customer_id=14000, date="2010-03-10 23:00"),
        row(
            invoice=500004,
            customer_id=14000,
            stock_code="POST",
            price=99.0,
            date="2010-03-10 23:00",
        ),
        row(invoice=500005, customer_id=None, price=500.0, date="2010-03-10 10:00"),
        row(invoice="C500006", customer_id=16000, quantity=-1, date="2010-03-10 10:00"),
    ]
    return classify_transactions(read_workbook(write_workbook(rows, [])))


def test_metrics_net_returns_and_skip_fees_and_anonymous_rows(classified):
    rfm = customer_rfm(classified)

    assert rfm.index.tolist() == ["13085", "14000"]  # 16000 has a reversal but no order
    assert rfm["frequency"].tolist() == [2, 1]
    assert rfm["monetary"].tolist() == [14.0, 3.0]
    assert rfm["gross_product_sales"].tolist() == [22.0, 3.0]
    assert rfm["recency_days"].tolist() == [10, 1]  # the snapshot is 2010-03-11


def test_report_covers_every_customer(classified):
    summary = summarize_rfm(classified, customer_rfm(classified))
    assert summary["snapshot"] == "2010-03-11"
    assert summary["customers_without_order"] == 1
    assert sum(s["customers"] for s in summary["segments"].values()) == summary["customers"] == 2
    assert all(name in render_rfm_report(summary) for name in SEGMENTS)


def test_segments_follow_the_rules():
    """Ten customers with rising frequency, value and recency hit the expected segments."""
    lines = []
    for i in range(10):
        for k in range(i + 1):
            lines.append((f"c{i}", pd.Timestamp("2010-01-01") + pd.Timedelta(days=30 * i - k), i))
    df = pd.DataFrame(lines, columns=["customer_id", "invoice_date", "i"])
    df["invoice"] = [str(n) for n in range(len(df))]
    df["line_total"] = 1.0 + df["i"]
    df["record_class"], df["value_component"] = "customer_sale", "gross_product_sale"
    rfm = customer_rfm(df)

    assert rfm.loc["c0", "segment"] == "One-time"
    assert rfm.loc[["c1", "c2", "c3"], "segment"].tolist() == ["Hibernating"] * 3
    assert rfm.loc[["c4", "c5"], "segment"].tolist() == ["Developing"] * 2
    assert rfm.loc[["c6", "c9"], "segment"].tolist() == ["Champions"] * 2
