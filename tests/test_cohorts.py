import pandas as pd
import pytest

from segmentiq.cohorts import (
    average_retention,
    cohort_repeat_rates,
    cohort_retention,
    last_complete_month,
    render_cohort_report,
    repeat_purchase,
    repeat_rates,
    retention_matrix,
    write_charts,
)


@pytest.mark.parametrize(
    ("day", "expected"),
    [("2011-12-09", "2011-11"), ("2011-11-30", "2011-11"), ("2012-02-28", "2012-01")],
)
def test_last_complete_month(day, expected):
    assert str(last_complete_month(pd.Timestamp(day))) == expected


@pytest.fixture
def orders(make_orders):
    return make_orders(
        ("a", "2010-01-05"),
        ("b", "2010-01-20"),
        ("a", "2010-02-10"),
        ("a", "2010-04-02"),
        ("c", "2010-02-15 09:00"),
        ("c", "2010-02-15 17:00"),
        ("d", "2010-02-20"),
        ("d", "2010-04-01"),
        ("e", "2010-04-05"),
    )


def test_matrix_has_zeros_when_observed_and_blanks_when_not(orders):
    matrix = retention_matrix(cohort_retention(orders, pd.Timestamp("2010-04-09")))

    assert matrix.index.tolist() == ["2010-01", "2010-02"]  # April is incomplete
    assert matrix.loc["2010-01"].tolist() == [1.0, 0.5, 0.0]
    assert matrix.loc["2010-02"].tolist()[:2] == [1.0, 0.0]
    assert pd.isna(matrix.loc["2010-02", 2])


def test_average_leaves_out_the_first_cohort_and_weights_by_size(orders):
    average = average_retention(cohort_retention(orders, pd.Timestamp("2010-04-30")))
    assert average["customers"].tolist() == [3, 2, 2]
    assert average["active_customers"].tolist() == [3, 0, 1]
    assert average["retention_rate"].iloc[2] == 0.5


def test_repeat_rate_needs_a_later_day_and_a_full_window(orders):
    repeat = repeat_purchase(orders, pd.Timestamp("2010-04-22"))
    assert repeat.loc["a", "days_to_second"] == 36
    assert pd.isna(repeat.loc["c", "days_to_second"])  # two orders on one day
    assert repeat.loc["d", "days_observed"] == 60

    rates = {r["window"]: r for r in repeat_rates(repeat)}
    assert (rates[30]["eligible"], rates[30]["repeated"]) == (2, 0)
    assert (rates[60]["eligible"], rates[60]["repeated"]) == (2, 1)
    assert (rates[90]["eligible"], rates[90]["rate"]) == (0, None)
    assert rates[60]["not_yet_observed"] == 1


def test_cohort_rate_is_hidden_until_everyone_is_observed(orders):
    repeat = repeat_purchase(orders, pd.Timestamp("2010-04-21"))  # "d" is observed for 59 days
    assert cohort_repeat_rates(repeat)["2010-02"][:2] == [0.0, None]


def test_report_and_charts_are_written(make_orders, tmp_path):
    pairs = [
        (f"c{i}", str(pd.Timestamp("2009-12-05") + pd.Timedelta(days=11 * i + gap)))
        for i in range(60)
        for gap in (0, 45, 200)
    ]
    orders = make_orders(*pairs)
    last_day = orders["ordered_at"].max()
    retention, repeat = cohort_retention(orders, last_day), repeat_purchase(orders, last_day)
    write_charts(retention, repeat_rates(repeat), tmp_path)

    assert len(list(tmp_path.glob("*.png"))) == 3
    assert "100.0% of new customers bought again within 90 days" in render_cohort_report(
        retention, repeat, last_day
    )
