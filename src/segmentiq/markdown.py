"""Small helpers for the generated Markdown reports."""

from collections.abc import Iterable


def count(value: float | None) -> str:
    return "n/a" if value is None else f"{value:,.0f}"


def money(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{'-' if value < 0 else ''}£{abs(value):,.2f}"


def percent(value: float | None) -> str:
    return "n/a" if value is None or value != value else f"{value:.1%}"


def table(header: Iterable[str], rows: Iterable[Iterable[object]]) -> str:
    header = list(header)
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(str(cell) for cell in line) + " |" for line in lines)
