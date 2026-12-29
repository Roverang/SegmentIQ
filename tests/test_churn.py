import numpy as np
import pandas as pd
import pytest

from segmentiq import churn
from segmentiq.profiling import CHURN_PRIMARY_HORIZON

CUTOFF = pd.Timestamp("2010-12-01")


def lines(*rows):
    """Build processed rows from (customer, invoice, date, value, extra) tuples."""
    df = pd.DataFrame(rows, columns=["customer_id", "invoice", "invoice_date", "line_total"])
    df["invoice_date"] = pd.to_datetime(df["invoice_date"], format="ISO8601")
    df["value_component"] = np.where(df["line_total"] > 0, "gross_product_sale", "product_return")
    df["record_class"] = np.where(df["line_total"] > 0, "customer_sale", "cancellation")
    df["is_missing_customer"] = df["customer_id"].isna()
    df["stock_code"] = "P" + df["invoice"].str[-1]
    df["country"] = "United Kingdom"
    return df


PAST = [
    ("a", "500001", "2010-06-01 10:00", 100.0),
    ("a", "500002", "2010-10-02 10:00", 50.0),
    ("a", "C500003", "2010-11-01 10:00", -30.0),
    ("b", "500004", "2010-11-30 23:59", 20.0),
    ("z", "500005", "2009-12-01 00:00", 10.0),
    ("old", "500006", "2009-11-30 10:00", 10.0),
    (None, "500007", "2010-11-01 10:00", 999.0),
]
FUTURE = [
    ("a", "500010", "2010-12-01 00:00", 5000.0),
    ("a", "C500011", "2010-12-02 10:00", -100.0),
    ("new", "500012", "2010-12-05 10:00", 70.0),
]


def test_feature_values():
    x = churn.build_features(lines(*PAST), CUTOFF)

    assert x.index.tolist() == ["a", "b", "z"]
    a = x.loc["a"]
    assert (a["recency_days"], a["orders"], a["orders_last_90"]) == (60, 2, 1)
    assert (a["tenure_days"], a["mean_gap_days"]) == (183, 123)
    assert a["overdue_ratio"] == pytest.approx(60 / 123)
    assert (a["net_sales"], a["average_order_value"]) == (120, 75)
    assert a["reversal_share"] == pytest.approx(0.2)
    assert a["distinct_products"] == 2
    assert (x.loc["b", "recency_days"], x.loc["b", "mean_gap_days"]) == (1, 365)
    assert not x.isna().any().any()


def test_features_do_not_change_when_the_future_changes():
    with_future = churn.build_features(lines(*PAST, *FUTURE), CUTOFF)
    pd.testing.assert_frame_equal(with_future, churn.build_features(lines(*PAST), CUTOFF))


def test_splits_leave_no_label_window_past_the_next_cutoff():
    churn.require_separate_windows(churn.TRAIN_CUTOFFS, churn.VALIDATION_CUTOFF)
    churn.require_separate_windows((churn.VALIDATION_CUTOFF,), churn.TEST_CUTOFF)
    with pytest.raises(ValueError, match="ends after"):
        churn.require_separate_windows(("2011-03-04",), "2011-06-01", CHURN_PRIMARY_HORIZON)


def test_tree_model_must_be_clearly_better():
    scores = {"Logistic regression": 0.80, "Random forest": 0.805, "Gradient boosting": 0.79}
    assert churn.choose_family(scores) == "Logistic regression"
    assert churn.choose_family(scores | {"Random forest": 0.82}) == "Random forest"


def test_threshold_gives_the_highest_recall_with_enough_precision():
    y = np.array([1, 1, 1, 1, 0, 1, 0, 0])
    score = np.array([0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2])
    threshold = churn.choose_threshold(y, score)

    assert threshold == 0.4  # 5 of 6 flagged customers churn: 83% precision, full recall
    result = churn.decision_metrics(y, score, threshold)
    assert (result["precision"], result["recall"]) == (pytest.approx(5 / 6), 1)
    with pytest.raises(ValueError, match="No threshold"):
        churn.choose_threshold(np.array([1, 0, 0]), np.array([0.1, 0.5, 0.9]))


def test_calibration_error_is_zero_only_when_rates_match():
    y = np.array([0, 1] * 50)
    good = churn.calibration_metrics(y, np.full(100, 0.5))
    bad = churn.calibration_metrics(y, np.full(100, 0.8))
    assert good["expected_calibration_error"] == pytest.approx(0)
    assert bad["expected_calibration_error"] == pytest.approx(0.3)
    assert bad["brier"] > good["brier"] == good["brier_of_base_rate"]


@pytest.fixture(scope="module")
def simulated():
    """Customers who buy at their own regular pace, and some who stop."""
    rng = np.random.default_rng(1)
    rows, invoice = [], 500000
    for i in range(260):
        gap = rng.integers(10, 120)
        stop = 738 if rng.random() < 0.6 else rng.integers(100, 738)
        day = rng.integers(0, 200)
        while day < stop:
            invoice += 1
            date = pd.Timestamp("2009-12-01 10:00") + pd.Timedelta(days=int(day))
            rows.append((f"c{i}", str(invoice), str(date), float(rng.integers(5, 500))))
            day += max(1, int(rng.normal(gap, gap / 4)))
    return lines(
        *rows,
        ("c0", "599998", "2009-12-01 08:00", 10.0),
        ("c0", "599999", "2011-12-09 12:00", 10.0),
    )


@pytest.fixture
def quick(monkeypatch):
    """One setting per model family and few bootstrap samples, to keep the tests fast."""
    small = {k: v[:1] for k, v in churn.candidates().items()}
    small["Random forest"][0].set_params(n_estimators=30)
    monkeypatch.setattr(churn, "candidates", lambda: small)
    monkeypatch.setattr(churn, "BOOTSTRAPS", 20)


def test_test_data_cannot_influence_model_or_threshold(simulated, quick):
    """Changing everything after the validation window must not change any choice."""
    one = churn.train_and_evaluate(simulated).metrics

    end = pd.Timestamp(churn.VALIDATION_CUTOFF) + pd.Timedelta(days=CHURN_PRIMARY_HORIZON)
    changed = simulated.copy()
    late = changed["invoice_date"] >= end
    changed.loc[late, "customer_id"] = changed.loc[late, "customer_id"].to_numpy()[::-1]
    changed.loc[late, "line_total"] *= 7
    two = churn.train_and_evaluate(changed).metrics

    for key in ("candidates", "selected", "validation", "heuristic_validation", "importance"):
        assert one[key] == two[key], key
    assert one["test"] != two["test"]


def test_scores_cover_recent_customers(simulated, quick):
    result = churn.train_and_evaluate(simulated)
    assert result.scores["churn_probability"].between(0, 1).all()
    assert (result.scores["scored_on"] == pd.Timestamp("2011-12-10")).all()
    assert result.scores["recency_days"].max() <= 365
    assert result.metrics["test"]["selected"]["roc_auc"] > 0.6
