import pandas as pd
import pytest

from segmentiq.profiling import (
    build_profile,
    churn_feasibility,
    churn_labels,
    churn_windows,
    cohort_feasibility,
    customer_orders,
    deduplication_policies,
    profile_repeat_purchases,
    profile_sales,
    purchase_days,
    rfm_feasibility,
)
from segmentiq.transactions import classify_transactions, read_workbook


def test_intervals_collapse_orders_on_the_same_day(make_orders):
    orders = make_orders(
        ("1", "2010-01-01 09:00"),
        ("1", "2010-01-01 15:00"),
        ("1", "2010-01-11 08:00"),
        ("2", "2010-01-05 08:00"),
        ("2", "2010-01-05 18:00"),
    )
    assert purchase_days(orders)["interval"].dropna().tolist() == [10]

    result = profile_repeat_purchases(orders)
    assert result["customers_with_repeat_order"] == 2
    assert result["customers_with_repeat_day"] == 1


def test_churn_counts_customers_without_an_order_in_the_horizon(make_orders):
    orders = make_orders(
        ("early", "2009-12-01 08:00"),
        ("active", "2010-06-01 08:00"),
        ("active", "2010-12-10 08:00"),
        ("on_end", "2010-06-01 08:00"),
        ("on_end", "2010-12-31 00:00"),  # exactly 30 days after the cutoff: outside
        ("new", "2010-12-05 08:00"),  # no order before the cutoff: not in the population
    )
    results = churn_feasibility(orders)

    assert [(r["cutoff"], r["horizon_days"]) for r in results] == [("2010-12-01", 30)]
    assert results[0]["customers"] == 3
    assert results[0]["inactive"] == 2


def test_cohort_retention_leaves_out_the_incomplete_last_month(make_orders):
    orders = make_orders(
        ("1", "2010-01-10"),
        ("2", "2010-01-20"),
        ("1", "2010-02-10"),
        ("1", "2010-03-09"),
    )
    (cohort,) = cohort_feasibility(orders)

    assert cohort["cohort"] == "2010-01"
    assert cohort["customers"] == 2
    assert cohort["retention"]["1"] == 0.5
    assert cohort["retention"]["2"] is None


def test_cohort_retention_uses_a_complete_last_month(make_orders):
    orders = make_orders(("1", "2010-01-10"), ("2", "2010-01-20"), ("1", "2010-02-28"))
    assert cohort_feasibility(orders)[0]["retention"]["1"] == 0.5


def test_rfm_uses_the_day_after_the_last_order(make_orders):
    result = rfm_feasibility(make_orders(("1", "2010-01-01"), ("1", "2010-01-31 10:00")))
    assert result["snapshot"] == "2010-02-01"
    assert result["recency_days"]["p50"] == 1
    assert result["single_order_share"] == 0


@pytest.fixture
def classified(write_workbook, row) -> pd.DataFrame:
    first = [
        row(invoice=500001, quantity=10, date="2010-01-05 10:00"),
        row(invoice=500001, stock_code="POST", quantity=1, price=18.0, date="2010-01-05 10:00"),
        row(invoice="C500002", quantity=-4, date="2010-01-06 10:00"),
        row(invoice="C500003", quantity=-40, date="2010-01-07 10:00"),  # more than was sold
        row(invoice="C500000", quantity=-1, date="2010-01-04 10:00"),  # before the sale
        row(invoice=500004, customer_id=None, date="2010-01-08 10:00"),
        row(invoice=500005, date="2010-12-02 10:00"),
    ]
    second = [
        row(invoice=500005, date="2010-12-02 10:00"),
        row(invoice=500006, date="2011-01-02 10:00"),
    ]
    return classify_transactions(read_workbook(write_workbook(first, second)))


def test_orders_exclude_fees_overlap_and_cancellations(classified):
    orders = customer_orders(classified).set_index("invoice")
    assert orders.index.tolist() == ["500001", "500005", "500006"]
    assert orders.loc["500001", "value"] == 15.0
    assert orders.loc["500005", "value"] == 3.0


def test_profile_accounts_for_every_row(classified):
    profile = build_profile(classified)
    assert sum(c["rows"] for c in profile["record_classes"].values()) == len(classified)
    assert profile["sources"]["overlap"]["rows_flagged"] == 1
    assert profile["sources"]["rows_after_overlap"] == len(classified) - 1
    assert profile["quality"]["missing"]["customer_id"]["rows"] == 1


def test_cancellation_match_needs_an_earlier_sale_of_enough_units(classified):
    cancellations = build_profile(classified)["quality"]["cancellations"]
    assert cancellations["matchable_rows"] == 3
    assert cancellations["matched_rows"] == 1


def test_churn_label_ignores_everything_outside_its_windows(make_orders):
    cutoff = pd.Timestamp("2010-12-01")
    base = [("start", "2009-12-01"), ("a", "2010-06-01"), ("b", "2010-06-01"), ("a", "2010-12-01")]
    later = [("b", "2011-03-01"), ("b", "2011-06-01"), ("c", "2011-06-01")]
    labels = churn_labels(make_orders(*base, *later), cutoff, 90)

    # "a" bought at the exact cutoff; "b" at the exact end of the window, so too late.
    assert labels.to_dict() == {"a": False, "b": True, "start": True}


def test_churn_population_does_not_depend_on_future_orders(make_orders):
    cutoff = pd.Timestamp("2010-12-01")
    past = [("start", "2009-12-01"), ("a", "2010-06-01")]
    one = churn_labels(make_orders(*past, ("z", "2011-06-01")), cutoff, 90)
    two = churn_labels(make_orders(*past, ("y", "2010-12-02"), ("z", "2011-06-01")), cutoff, 90)
    assert one.equals(two)


@pytest.mark.parametrize("horizon", [90, 180])
def test_right_censored_window_is_refused(make_orders, horizon):
    orders = make_orders(("1", "2009-12-01"), ("1", "2011-12-09 12:50"))
    latest = pd.Timestamp(churn_windows(orders)["horizons"][str(horizon)]["latest_cutoff"])

    assert len(churn_labels(orders, latest, horizon)) == 0
    with pytest.raises(ValueError, match="right-censored"):
        churn_labels(orders, latest + pd.Timedelta(days=1), horizon)


def test_incomplete_observation_window_is_refused(make_orders):
    orders = make_orders(("1", "2009-12-01"), ("1", "2011-12-09"))
    with pytest.raises(ValueError, match="starts before the data"):
        churn_labels(orders, pd.Timestamp("2010-11-30"), 90)


def test_sales_measures_are_separate_and_reconcile(classified):
    sales = profile_sales(classified)

    assert sales["gross_product_sales"] == 24.0
    assert sales["product_reversals"] == -67.5
    assert sales["net_product_sales"] == -43.5
    assert sales["non_product_types"]["postage"]["net"] == 18.0
    unique = [v["value"] for k, v in sales["components"].items() if k != "sheet_overlap"]
    assert sum(unique) == sales["all_unique_rows_value"]
    assert sum(v["rows"] for v in sales["components"].values()) == len(classified)


def test_deduplication_policies(write_workbook, row):
    other = row(stock_code=21931)
    raw = read_workbook(write_workbook([row(), row(), other, row()], [row(invoice=500009)]))
    policies = deduplication_policies(classify_transactions(raw))

    assert {k: v["rows_removed"] for k, v in policies.items()} == {
        "keep_all": 0,
        "remove_adjacent": 1,
        "remove_all": 2,
    }
    assert policies["keep_all"]["net_product_sales"] == 15.0
    assert policies["remove_all"]["net_change"] == -6.0
    assert policies["remove_all"]["orders"] == policies["keep_all"]["orders"] == 2


def test_overlap_does_not_change_any_measure(write_workbook, row):
    """Repeating the shared days in the second sheet must leave every result the same."""
    early = [row(invoice=500001, date="2010-01-05 10:00")]
    shared = [
        row(invoice=500002, date="2010-12-02 10:00"),
        row(invoice=500002, date="2010-12-02 10:00"),
        row(invoice="C500003", quantity=-1, date="2010-12-03 10:00"),
        row(invoice=500004, stock_code="POST", date="2010-12-03 11:00"),
        row(invoice=500005, customer_id=None, date="2010-12-04 10:00"),
    ]
    late = [row(invoice=500006, date="2011-11-30 10:00")]

    def profile(second):
        raw = read_workbook(write_workbook(early + shared, second))
        return build_profile(classify_transactions(raw))

    with_overlap, without = profile(shared + late), profile(late)
    assert with_overlap["sources"]["overlap"]["rows_flagged"] == len(shared)
    assert with_overlap["sources"]["overlap"]["double_count_avoided"] == 9.0
    for section in set(without) - {"sources", "record_classes", "sales"}:
        assert with_overlap[section] == without[section], section
    for measure in ("gross_product_sales", "product_reversals", "net_product_sales"):
        assert with_overlap["sales"][measure] == without["sales"][measure]


def test_partly_shared_invoice_stops_the_profile(write_workbook, row):
    first = [row(), row(stock_code=21931)]
    raw = read_workbook(write_workbook(first, [row(), row(stock_code=21931, quantity=5)]))
    with pytest.raises(ValueError, match="not identical"):
        build_profile(classify_transactions(raw))
