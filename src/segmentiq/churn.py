"""Leakage-safe churn prediction: no purchase in the 90 days after a cutoff.

The split, the model choice rule and the threshold rule are fixed here, before any test result is
seen. The test cutoff is evaluated once, after both choices have been made on validation data.
"""

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import ClassifierMixin, clone
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    log_loss,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

from segmentiq.profiling import (
    CHURN_LOOKBACK_DAYS,
    CHURN_PRIMARY_HORIZON,
    CHURN_SENSITIVITY_HORIZON,
    churn_labels,
    customer_orders,
)
from segmentiq.transactions import REVERSAL_COMPONENTS

TRAIN_CUTOFFS = ("2010-12-01", "2011-03-01")
VALIDATION_CUTOFF = "2011-06-01"
TEST_CUTOFF = "2011-09-01"
SENSITIVITY_CUTOFFS = ("2010-12-01", "2011-06-01")

MIN_TREE_GAIN = 0.01  # validation PR-AUC a tree model must add to replace logistic regression
MIN_PRECISION = 0.80  # validation precision the threshold must reach
SEED = 502
BOOTSTRAPS = 1000

FEATURES = {
    "recency_days": "Days since the last order",
    "orders": "Orders",
    "orders_last_90": "Orders in the last 90 days",
    "active_months": "Calendar months with an order",
    "tenure_days": "Days since the first order in the window",
    "mean_gap_days": "Average days between purchase days (365 if only one)",
    "overdue_ratio": "Recency divided by the average gap",
    "net_sales": "Net product sales",
    "average_order_value": "Gross sales per order",
    "distinct_products": "Different products bought",
    "reversal_share": "Reversed value as a share of gross sales",
    "is_uk": "Latest order from the United Kingdom",
}


@dataclass(frozen=True)
class Dataset:
    x: pd.DataFrame
    y: pd.Series


@dataclass(frozen=True)
class ChurnResult:
    metrics: dict[str, Any]
    scores: pd.DataFrame
    curves: dict[str, tuple[np.ndarray, np.ndarray]]


def build_features(df: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    """Describe each customer with an order in the 365 days before the cutoff.

    Rows are filtered to that window first, so nothing at or after the cutoff can affect a feature.
    The fixed window also keeps features comparable between cutoffs.
    """
    start = cutoff - pd.Timedelta(days=CHURN_LOOKBACK_DAYS)
    known = df[
        (df["invoice_date"] >= start) & (df["invoice_date"] < cutoff) & ~df["is_missing_customer"]
    ]
    sales = known[known["value_component"] == "gross_product_sale"]
    orders = sales.groupby("invoice").agg(
        customer_id=("customer_id", "first"),
        country=("country", "first"),
        ordered_at=("invoice_date", "min"),
        value=("line_total", "sum"),
    )
    orders["day"] = orders["ordered_at"].dt.normalize()
    orders["is_recent"] = orders["ordered_at"] >= cutoff - pd.Timedelta(days=90)
    orders["month"] = orders["ordered_at"].dt.to_period("M")
    by_customer = orders.sort_values("ordered_at").groupby("customer_id")

    x = pd.DataFrame(index=pd.Index(sorted(orders["customer_id"].unique()), name="customer_id"))
    first, last = by_customer["day"].min(), by_customer["day"].max()
    gross = by_customer["value"].sum()
    reversals = known[known["value_component"].isin(REVERSAL_COMPONENTS)]
    reversed_value = -reversals.groupby("customer_id")["line_total"].sum()
    reversed_value = reversed_value.reindex(x.index, fill_value=0.0)

    x["recency_days"] = (cutoff - last).dt.days
    x["orders"] = by_customer.size()
    x["orders_last_90"] = by_customer["is_recent"].sum()
    x["active_months"] = by_customer["month"].nunique()
    x["tenure_days"] = (cutoff - first).dt.days
    gaps = by_customer["day"].nunique() - 1
    x["mean_gap_days"] = ((last - first).dt.days / gaps.where(gaps > 0)).fillna(CHURN_LOOKBACK_DAYS)
    x["overdue_ratio"] = x["recency_days"] / x["mean_gap_days"]
    x["net_sales"] = gross - reversed_value
    x["average_order_value"] = gross / x["orders"]
    x["distinct_products"] = sales.groupby("customer_id")["stock_code"].nunique()
    x["reversal_share"] = reversed_value / gross
    x["is_uk"] = by_customer["country"].last() == "United Kingdom"
    return x[list(FEATURES)].astype("float64")


def build_dataset(df: pd.DataFrame, cutoffs: tuple[str, ...], horizon: int) -> Dataset:
    orders = customer_orders(df)
    xs, ys = [], []
    for text in cutoffs:
        cutoff = pd.Timestamp(text)
        x, y = build_features(df, cutoff), churn_labels(orders, cutoff, horizon)
        if not x.index.equals(y.index):
            raise ValueError(f"Features and labels cover different customers at {text}")
        xs.append(x)
        ys.append(y.astype(int))
    return Dataset(pd.concat(xs), pd.concat(ys))


def require_separate_windows(
    earlier: tuple[str, ...], later: str, horizon: int = CHURN_PRIMARY_HORIZON
) -> None:
    """Raise an error if a label window of the earlier split runs past the later cutoff."""
    for text in earlier:
        end = pd.Timestamp(text) + pd.Timedelta(days=horizon)
        if end > pd.Timestamp(later):
            raise ValueError(f"The label window of {text} ends after the cutoff {later}")


def signed_log(values: np.ndarray) -> np.ndarray:
    return np.sign(values) * np.log1p(np.abs(values))


def candidates() -> dict[str, list[ClassifierMixin]]:
    """A small grid per model family. Logistic regression is the baseline model."""
    return {
        "Logistic regression": [
            make_pipeline(
                FunctionTransformer(signed_log),
                StandardScaler(),
                LogisticRegression(alpha=alpha, max_iter=2000),
            )
            for alpha in (100.0, 10.0, 1.0)
        ],
        "Random forest": [
            RandomForestClassifier(
                300, min_samples_leaf=leaf, max_features=0.5, random_state=SEED, n_jobs=2
            )
            for leaf in (10, 30, 60)
        ],
        "Gradient boosting": [
            HistGradientBoostingClassifier(
                learning_rate=0.05,
                max_iter=rounds,
                max_leaf_nodes=leaves,
                min_samples_leaf=40,
                early_stopping=False,
                random_state=SEED,
            )
            for rounds in (60, 150)
            for leaves in (4, 12)
        ],
    }


def setting(model: ClassifierMixin) -> str:
    if isinstance(model, RandomForestClassifier):
        return f"min_samples_leaf={model.min_samples_leaf}"
    if isinstance(model, HistGradientBoostingClassifier):
        return f"max_iter={model.max_iter}, max_leaf_nodes={model.max_leaf_nodes}"
    return f"alpha={model[-1].alpha:g}"


def probability(model: ClassifierMixin, x: pd.DataFrame) -> np.ndarray:
    return model.predict_proba(x)[:, 1]


def choose_family(validation_pr_auc: dict[str, float]) -> str:
    """Keep logistic regression unless a tree model is clearly better on validation data."""
    baseline = "Logistic regression"
    best = max(validation_pr_auc, key=validation_pr_auc.get)
    gain = validation_pr_auc[best] - validation_pr_auc[baseline]
    return best if gain >= MIN_TREE_GAIN else baseline


def choose_threshold(y: np.ndarray, score: np.ndarray) -> float:
    """Return the threshold with the highest recall among those with enough precision."""
    precision, _, thresholds = precision_recall_curve(y, score)
    enough = np.flatnonzero(precision[:-1] >= MIN_PRECISION)
    if len(enough) == 0:
        raise ValueError(f"No threshold reaches a precision of {MIN_PRECISION}")
    return float(thresholds[enough[0]])


def ranking_metrics(y: np.ndarray, score: np.ndarray) -> dict[str, float]:
    return {
        "pr_auc": float(average_precision_score(y, score)),
        "roc_auc": float(roc_auc_score(y, score)),
    }


def decision_metrics(y: np.ndarray, score: np.ndarray, threshold: float) -> dict[str, float]:
    flagged = score >= threshold
    return {
        "threshold": threshold,
        "flagged": int(flagged.sum()),
        "flagged_share": float(flagged.mean()),
        "precision": float(precision_score(y, flagged, zero_division=0)),
        "recall": float(recall_score(y, flagged)),
    }


def calibration_bins(y: np.ndarray, p: np.ndarray, bins: int = 10) -> list[dict[str, float]]:
    """Compare predicted and observed churn in equal-sized groups of customers."""
    order = np.argsort(p, kind="stable")
    return [
        {"customers": len(i), "predicted": float(p[i].mean()), "observed": float(y[i].mean())}
        for i in np.array_split(order, bins)
        if len(i)
    ]


def calibration_metrics(y: np.ndarray, p: np.ndarray) -> dict[str, Any]:
    groups = calibration_bins(y, p)
    error = sum(g["customers"] * abs(g["predicted"] - g["observed"]) for g in groups) / len(y)
    return {
        "brier": float(brier_score_loss(y, p)),
        "brier_of_base_rate": float(y.mean() * (1 - y.mean())),
        "log_loss": float(log_loss(y, p)),
        "mean_predicted": float(p.mean()),
        "observed_rate": float(y.mean()),
        "expected_calibration_error": float(error),
        "bins": groups,
    }


def bootstrap_intervals(
    y: np.ndarray, score: np.ndarray, reference: np.ndarray
) -> dict[str, tuple[float, float]]:
    """95% intervals from resampling test customers, also for the gain over a reference score."""
    rng = np.random.default_rng(SEED)
    draws: dict[str, list[float]] = {"pr_auc": [], "roc_auc": [], "pr_auc_gain": []}
    for _ in range(BOOTSTRAPS):
        i = rng.integers(0, len(y), len(y))
        if y[i].min() == y[i].max():
            continue
        model, base = ranking_metrics(y[i], score[i]), ranking_metrics(y[i], reference[i])
        draws["pr_auc"].append(model["pr_auc"])
        draws["roc_auc"].append(model["roc_auc"])
        draws["pr_auc_gain"].append(model["pr_auc"] - base["pr_auc"])
    return {k: tuple(float(v) for v in np.percentile(d, [2.5, 97.5])) for k, d in draws.items()}


def heuristic_score(x: pd.DataFrame) -> np.ndarray:
    """The rule to beat: the longer since the last order, the more likely the customer churns."""
    return x["recency_days"].to_numpy()


def train_and_evaluate(df: pd.DataFrame) -> ChurnResult:
    require_separate_windows(TRAIN_CUTOFFS, VALIDATION_CUTOFF)
    require_separate_windows((VALIDATION_CUTOFF,), TEST_CUTOFF)
    train = build_dataset(df, TRAIN_CUTOFFS, CHURN_PRIMARY_HORIZON)
    validation = build_dataset(df, (VALIDATION_CUTOFF,), CHURN_PRIMARY_HORIZON)
    y_val = validation.y.to_numpy()

    # 1. Fit on training data, compare on validation data.
    fitted, tried = {}, []
    for family, models in candidates().items():
        for model in models:
            model.fit(train.x, train.y)
            result = ranking_metrics(y_val, probability(model, validation.x))
            tried.append({"family": family, "setting": setting(model), **result})
            if family not in fitted or result["pr_auc"] > fitted[family][1]["pr_auc"]:
                fitted[family] = (model, result)
    selected = choose_family({name: result["pr_auc"] for name, (_, result) in fitted.items()})
    model = fitted[selected][0]

    # 2. Choose thresholds on validation data.
    p_val = probability(model, validation.x)
    threshold = choose_threshold(y_val, p_val)
    recency_threshold = choose_threshold(y_val, heuristic_score(validation.x))
    importance = permutation_importance(
        model, validation.x, y_val, scoring="average_precision", n_repeats=10, random_state=SEED
    )

    # 3. Evaluate once on the test cutoff.
    test = build_dataset(df, (TEST_CUTOFF,), CHURN_PRIMARY_HORIZON)
    y_test = test.y.to_numpy()
    p_test, recency = probability(model, test.x), heuristic_score(test.x)
    logistic = fitted["Logistic regression"][0]
    p_logistic = probability(logistic, test.x)
    once = (test.x["orders"] == 1).to_numpy()
    groups = {"One order": once, "Two or more orders": ~once}
    top = np.argsort(-p_test, kind="stable")[: len(p_test) // 5]

    metrics = {
        "horizon_days": CHURN_PRIMARY_HORIZON,
        "splits": {
            name: {"cutoffs": list(cutoffs), "rows": len(d.y), "churn_rate": float(d.y.mean())}
            for name, cutoffs, d in (
                ("train", TRAIN_CUTOFFS, train),
                ("validation", (VALIDATION_CUTOFF,), validation),
                ("test", (TEST_CUTOFF,), test),
            )
        },
        "candidates": tried,
        "heuristic_validation": {
            **ranking_metrics(y_val, heuristic_score(validation.x)),
            **decision_metrics(y_val, heuristic_score(validation.x), recency_threshold),
        },
        "selected": {"family": selected, "setting": setting(model)},
        "validation": {
            **ranking_metrics(y_val, p_val),
            **decision_metrics(y_val, p_val, threshold),
            "calibration": calibration_metrics(y_val, p_val),
        },
        "importance": sorted(
            (
                {"feature": f, "pr_auc_drop": float(m), "std": float(s)}
                for f, m, s in zip(
                    FEATURES, importance.importances_mean, importance.importances_std, strict=True
                )
            ),
            key=lambda row: -row["pr_auc_drop"],
        ),
        "logistic_coefficients": {
            f: float(c) for f, c in zip(FEATURES, logistic[-1].coef_[0], strict=True)
        },
        "test": {
            "selected": {
                **ranking_metrics(y_test, p_test),
                **decision_metrics(y_test, p_test, threshold),
                "intervals": bootstrap_intervals(y_test, p_test, recency),
                "calibration": calibration_metrics(y_test, p_test),
                "top_fifth_precision": float(y_test[top].mean()),
            },
            "logistic": ranking_metrics(y_test, p_logistic),
            "heuristic": {
                **ranking_metrics(y_test, recency),
                **decision_metrics(y_test, recency, recency_threshold),
            },
            "groups": {
                name: {
                    "customers": int(mask.sum()),
                    "churn_rate": float(y_test[mask].mean()),
                    **ranking_metrics(y_test[mask], p_test[mask]),
                }
                for name, mask in groups.items()
            },
        },
        "sensitivity_180": sensitivity(df, model),
    }
    curves = {
        selected: precision_recall_curve(y_test, p_test)[:2],
        "Recency rule": precision_recall_curve(y_test, recency)[:2],
    }
    return ChurnResult(metrics, score_current_customers(df, model, threshold), curves)


def sensitivity(df: pd.DataFrame, model: ClassifierMixin) -> dict[str, Any]:
    """Refit the chosen specification for 180 days. This is not an independent validation.

    Only two windows fit in the data, and the later cutoff was already used to choose the model.
    """
    fit_cutoff, check_cutoff = SENSITIVITY_CUTOFFS
    require_separate_windows((fit_cutoff,), check_cutoff, CHURN_SENSITIVITY_HORIZON)
    fit = build_dataset(df, (fit_cutoff,), CHURN_SENSITIVITY_HORIZON)
    check = build_dataset(df, (check_cutoff,), CHURN_SENSITIVITY_HORIZON)
    p = probability(clone(model).fit(fit.x, fit.y), check.x)
    y = check.y.to_numpy()
    return {
        "fit_cutoff": fit_cutoff,
        "check_cutoff": check_cutoff,
        "customers": len(y),
        "churn_rate": float(y.mean()),
        "model": ranking_metrics(y, p),
        "heuristic": ranking_metrics(y, heuristic_score(check.x)),
        "mean_predicted": float(p.mean()),
    }


def score_current_customers(
    df: pd.DataFrame, model: ClassifierMixin, threshold: float
) -> pd.DataFrame:
    """Score customers at the end of the data. Their outcome is unknown, so this is a forecast."""
    cutoff = df["invoice_date"].max().normalize() + pd.Timedelta(days=1)
    x = build_features(df, cutoff)
    scores = x[["recency_days", "orders", "net_sales"]].copy()
    scores.insert(0, "scored_on", cutoff)
    scores["churn_probability"] = probability(model, x)
    scores["is_flagged"] = scores["churn_probability"] >= threshold
    return scores
