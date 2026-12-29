"""Static charts for the reports, in one shared style."""

from collections.abc import Sequence
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.axes import Axes
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure
from matplotlib.ticker import PercentFormatter

INK, MUTED, GRID, BASELINE = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600")
BLUES = LinearSegmentedColormap.from_list(
    "blues", ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
)


def new_chart(title: str, subtitle: str, size: tuple[float, float]) -> tuple[Figure, Axes]:
    figure, axes = plt.subplots(figsize=size, layout="constrained")
    axes.set_title(f"{title}\n", loc="left", color=INK, fontsize=13, fontweight="bold")
    axes.text(0, 1.02, subtitle, transform=axes.transAxes, color=MUTED, fontsize=9.5)
    axes.spines[["top", "right", "left"]].set_visible(False)
    axes.spines["bottom"].set_color(BASELINE)
    axes.tick_params(colors=MUTED, length=0, labelsize=9)
    axes.xaxis.label.set_color(MUTED)
    axes.yaxis.label.set_color(MUTED)
    return figure, axes


def save(figure: Figure, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=130, facecolor="white", metadata={"Software": None})
    plt.close(figure)


def percent_axis(axes: Axes) -> None:
    axes.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    axes.grid(axis="y", color=GRID, linewidth=0.8)
    axes.set_axisbelow(True)


def heatmap(
    path: Path, matrix: np.ndarray, rows: Sequence[str], *, title: str, subtitle: str, xlabel: str
) -> None:
    """Draw shares as a one-hue heatmap. Missing cells stay blank."""
    figure, axes = new_chart(title, subtitle, (13.5, 8.8))
    top = np.nanmax(matrix)
    axes.pcolormesh(
        np.ma.masked_invalid(matrix), cmap=BLUES, vmin=0, vmax=top, edgecolors="white", linewidth=2
    )
    for (y, x), value in np.ndenumerate(matrix):
        if not np.isnan(value):
            color = "white" if value > 0.5 * top else INK
            axes.text(
                x + 0.5, y + 0.5, f"{value * 100:.0f}", ha="center", va="center", color=color,
                fontsize=8,
            )  # fmt: skip
    axes.set_xticks(np.arange(matrix.shape[1]) + 0.5, range(1, matrix.shape[1] + 1))
    axes.set_yticks(np.arange(len(rows)) + 0.5, rows)
    axes.invert_yaxis()
    axes.spines["bottom"].set_visible(False)
    axes.set_xlabel(xlabel)
    save(figure, path)


def share_line(
    path: Path, x: Sequence[int], y: Sequence[float], *, title: str, subtitle: str, xlabel: str
) -> None:
    figure, axes = new_chart(title, subtitle, (8.5, 4.4))
    axes.plot(x, y, color=SERIES[0], linewidth=2, solid_capstyle="round")
    for i in (0, len(x) - 1):
        axes.plot(
            x[i], y[i], "o", color=SERIES[0], markersize=8, markeredgecolor="white",
            markeredgewidth=2, clip_on=False,
        )  # fmt: skip
        axes.annotate(
            f"{y[i]:.0%}", (x[i], y[i]), (0, 9), textcoords="offset points", ha="center", color=INK,
            fontsize=9.5,
        )  # fmt: skip
    percent_axis(axes)
    axes.set_ylim(0, max(y) * 1.25)
    axes.set_xlabel(xlabel)
    save(figure, path)


def share_columns(
    path: Path, labels: Sequence[str], values: Sequence[float], *, title: str, subtitle: str
) -> None:
    figure, axes = new_chart(title, subtitle, (7, 4))
    bars = axes.bar(labels, values, width=0.32, color=SERIES[0])
    axes.bar_label(bars, [f"{v:.0%}" for v in values], padding=4, color=INK, fontsize=9.5)
    percent_axis(axes)
    axes.set_ylim(0, max(values) * 1.15)
    save(figure, path)


def precision_recall_chart(
    path: Path,
    curves: dict[str, tuple[np.ndarray, np.ndarray]],
    base_rate: float,
    *,
    title: str,
    subtitle: str,
) -> None:
    figure, axes = new_chart(title, subtitle, (7.5, 5))
    for color, (name, (precision, recall)) in zip(SERIES, curves.items(), strict=False):
        axes.plot(recall, precision, color=color, linewidth=2, label=name)
    label = f"Churn rate {base_rate:.0%}"
    axes.axhline(base_rate, color=MUTED, linewidth=1.5, linestyle=(0, (4, 3)), label=label)
    percent_axis(axes)
    axes.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    axes.set(xlim=(0, 1), ylim=(0, 1.02), xlabel="Recall", ylabel="Precision")
    axes.legend(frameon=False, labelcolor=INK, loc="lower left", fontsize=9.5)
    save(figure, path)


def calibration_chart(
    path: Path, series: dict[str, list[dict[str, float]]], *, title: str, subtitle: str
) -> None:
    figure, axes = new_chart(title, subtitle, (6.5, 5.6))
    axes.plot([0, 1], [0, 1], color=MUTED, linewidth=1.5, linestyle=(0, (4, 3)), label="Perfect")
    for color, (name, bins) in zip(SERIES, series.items(), strict=False):
        axes.plot(
            [b["predicted"] for b in bins], [b["observed"] for b in bins], "-o", color=color,
            linewidth=2, markersize=8, markeredgecolor="white", markeredgewidth=1.5, label=name,
        )  # fmt: skip
    percent_axis(axes)
    axes.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    axes.set(xlim=(0, 1), ylim=(0, 1), xlabel="Predicted churn", ylabel="Observed churn")
    axes.legend(frameon=False, labelcolor=INK, loc="upper left", fontsize=9.5)
    save(figure, path)


def ranked_bars(
    path: Path, labels: Sequence[str], values: Sequence[float], *, title: str, subtitle: str
) -> None:
    figure, axes = new_chart(title, subtitle, (8.5, 4.8))
    bars = axes.barh(labels, values, height=0.55, color=SERIES[0])
    axes.bar_label(bars, [f"{v:.3f}" for v in values], padding=4, color=INK, fontsize=9)
    axes.invert_yaxis()
    axes.set_xticks([])
    axes.spines["bottom"].set_visible(False)
    axes.margins(x=0.1)
    save(figure, path)
