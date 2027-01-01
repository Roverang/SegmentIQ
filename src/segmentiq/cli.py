"""Command line entry point for the data pipeline."""

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

import pandas as pd

from segmentiq.acquisition import (
    PROVENANCE_NAME,
    WORKBOOK_NAME,
    WORKBOOK_SHA256,
    download_dataset,
    verify_checksum,
)
from segmentiq.analytics import (
    compare_cohorts,
    compare_rfm,
    reconcile,
    render_analytics_report,
    run_queries,
)
from segmentiq.bi import expected_values, export_tables
from segmentiq.churn import train_and_evaluate
from segmentiq.churn_report import render_churn_report
from segmentiq.churn_report import write_charts as write_churn_charts
from segmentiq.cohorts import (
    cohort_retention,
    render_cohort_report,
    repeat_purchase,
    repeat_rates,
    retention_matrix,
    write_charts,
)
from segmentiq.data_products import (
    PERSISTED,
    VIRTUAL,
    apply_data_products,
    check_products,
    compare_access,
    core_totals,
    is_stale,
    read_contracts,
    refresh_snapshots,
    try_source_change,
)
from segmentiq.data_products import render_report as render_products_report
from segmentiq.database import apply_schema, connect, load_transactions
from segmentiq.profiling import build_profile, customer_orders
from segmentiq.reporting import render_report
from segmentiq.rfm import customer_rfm, render_rfm_report, summarize_rfm
from segmentiq.transactions import classify_transactions, read_workbook

PROCESSED_NAME = "transactions.parquet"
PROFILE_NAME = "data_profile.json"
STEPS = (
    "download",
    "build",
    "report",
    "load",
    "analyze",
    "segment",
    "cohorts",
    "churn",
    "export",
)


def build(data_dir: Path) -> Path:
    workbook = data_dir / "raw" / WORKBOOK_NAME
    verify_checksum(workbook, WORKBOOK_SHA256)
    output = data_dir / "processed" / PROCESSED_NAME
    output.parent.mkdir(parents=True, exist_ok=True)
    classify_transactions(read_workbook(workbook)).to_parquet(output, index=False)
    return output


def report(data_dir: Path, report_dir: Path) -> list[Path]:
    profile = build_profile(pd.read_parquet(data_dir / "processed" / PROCESSED_NAME))
    report_dir.mkdir(parents=True, exist_ok=True)
    outputs = {
        report_dir / PROFILE_NAME: json.dumps(profile, indent=2) + "\n",
        report_dir / "data_quality_report.md": render_report(profile),
    }
    for path, text in outputs.items():
        path.write_text(text, encoding="utf-8", newline="\n")
    return list(outputs)


def load(data_dir: Path, sql_dir: Path, *, force: bool) -> None:
    with connect() as conn:
        result = load_transactions(
            conn,
            data_dir / "processed" / PROCESSED_NAME,
            data_dir / "raw" / PROVENANCE_NAME,
            sql_dir,
            force=force,
        )
    print(
        f"{'Loaded' if result.loaded else 'Already loaded, nothing changed'}: "
        f"{result.source_rows:,} source rows = {result.core_rows:,} unique "
        f"+ {result.overlap_rows:,} overlap"
    )


def analyze(report_dir: Path, sql_dir: Path) -> None:
    """Write the SQL report, and fail when the database does not match the profile."""
    profile = json.loads((report_dir / PROFILE_NAME).read_text(encoding="utf-8"))
    with connect() as conn:
        apply_schema(conn, sql_dir)
        checks = reconcile(conn, profile)
        major_version = str(conn.info.server_version // 10000)
        text = render_analytics_report(run_queries(conn, sql_dir), checks, major_version)
    path = report_dir / "sql_analytics_report.md"
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {path}")
    failed = [check for check in checks if not check.matches]
    for check in failed:
        print(f"MISMATCH {check.name}: expected {check.expected}, found {check.actual}")
    if failed:
        raise SystemExit(f"{len(failed)} of {len(checks)} reconciliation checks failed")
    print(f"All {len(checks)} reconciliation checks match")


def read_processed(data_dir: Path) -> pd.DataFrame:
    """Read only the columns that the customer analyses need, to save memory."""
    columns = [
        "invoice",
        "customer_id",
        "country",
        "stock_code",
        "quantity",
        "invoice_date",
        "line_total",
        "record_class",
        "value_component",
        "is_missing_customer",
        "is_sheet_overlap",
    ]
    return pd.read_parquet(data_dir / "processed" / PROCESSED_NAME, columns=columns)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {path}")


def segment(data_dir: Path, report_dir: Path, sql_dir: Path) -> None:
    """Segment customers in Python, and fail when PostgreSQL gives a different result."""
    df = read_processed(data_dir)
    rfm = customer_rfm(df)
    with connect() as conn:
        apply_schema(conn, sql_dir)
        different = compare_rfm(conn, rfm)
    if different:
        raise SystemExit(f"{len(different)} customers differ from SQL, first: {different[:5]}")
    print(f"All {len(rfm):,} customers match PostgreSQL")
    rfm.to_parquet(data_dir / "processed" / "customer_rfm.parquet")
    write_text(report_dir / "rfm_segmentation_report.md", render_rfm_report(summarize_rfm(df, rfm)))


def cohorts(data_dir: Path, report_dir: Path, sql_dir: Path) -> None:
    """Analyze cohorts in Python, and fail when PostgreSQL gives a different result."""
    df = read_processed(data_dir)
    last_day = df["invoice_date"].max().normalize()
    orders = customer_orders(df)
    retention = cohort_retention(orders, last_day)
    with connect() as conn:
        apply_schema(conn, sql_dir)
        if not compare_cohorts(conn, retention):
            raise SystemExit("The retention table differs from SQL")
    print(f"All {len(retention)} cohort cells match PostgreSQL")
    repeat = repeat_purchase(orders, last_day)
    write_charts(retention, repeat_rates(repeat), report_dir / "figures")
    matrix = retention_matrix(retention).to_csv(float_format="%.4f", lineterminator="\n")
    write_text(report_dir / "cohort_retention_matrix.csv", matrix)
    write_text(
        report_dir / "cohort_retention_report.md", render_cohort_report(retention, repeat, last_day)
    )


def churn(data_dir: Path, report_dir: Path) -> None:
    result = train_and_evaluate(read_processed(data_dir))
    result.scores.to_parquet(data_dir / "processed" / "customer_churn_scores.parquet")
    write_churn_charts(result, report_dir / "figures")
    write_text(report_dir / "churn_metrics.json", json.dumps(result.metrics, indent=2) + "\n")
    write_text(report_dir / "churn_model_report.md", render_churn_report(result.metrics))


def export(data_dir: Path) -> None:
    """Write the Power BI tables and the values its measures should show."""
    folder = data_dir / "processed" / "powerbi"
    scores = pd.read_parquet(data_dir / "processed" / "customer_churn_scores.parquet")
    with connect() as conn:
        counts = export_tables(conn, scores, folder)
        expected = expected_values(conn)
    for name, rows in counts.items():
        print(f"Wrote {folder / name}.csv: {rows:,} rows")
    text = json.dumps({"rows": counts, "measures": expected}, indent=2) + "\n"
    write_text(Path("dashboards/power_bi/expected_values.json"), text)


def products(report_dir: Path, sql_dir: Path) -> None:
    """Publish the data products, check both access paths, and try a source change."""
    contracts = read_contracts(sql_dir)
    names = list(contracts["products"])
    with connect() as conn:
        apply_schema(conn, sql_dir)
        apply_data_products(conn, sql_dir)
        stale = is_stale(conn)
        if stale:
            refresh_snapshots(conn, names)
        print("Refreshed the snapshots" if stale else "The snapshots hold the newest load")
        core = core_totals(conn)
        checks = {
            f"{title} (`{schema}`)": check_products(conn, contracts, core, schema)
            for title, schema in (("Views", VIRTUAL), ("Snapshots", PERSISTED))
        }
        failed = [
            f"{title}, {check.name}: expected {check.expected}, found {check.actual}"
            for title, found in checks.items()
            for check in found
            if not check.matches
        ]
        access = compare_access(conn, names)
        failed += [f"{a.product}: view and snapshot differ" for a in access if not a.consistent]
        if failed:
            raise SystemExit("\n".join(["Data product checks failed:", *failed]))
        stages = try_source_change(conn, names)
    print(f"All {sum(map(len, checks.values()))} data product checks match")
    write_text(
        report_dir / "data_products_report.md",
        render_products_report(contracts, checks, access, stages),
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="segmentiq-data", description=__doc__)
    parser.add_argument(
        "step",
        choices=[*STEPS, "all", "products"],
        help="one step of the pipeline, all of them in this order, or the separate data products",
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--report-dir", type=Path, default=Path("reports"))
    parser.add_argument("--sql-dir", type=Path, default=Path("sql"))
    parser.add_argument("--force", action="store_true", help="load again even if nothing changed")
    args = parser.parse_args(argv)

    if args.step in ("download", "all"):
        print(f"Verified {download_dataset(args.data_dir / 'raw')}")
    if args.step in ("build", "all"):
        print(f"Wrote {build(args.data_dir)}")
    if args.step in ("report", "all"):
        for path in report(args.data_dir, args.report_dir):
            print(f"Wrote {path}")
    if args.step in ("load", "all"):
        load(args.data_dir, args.sql_dir, force=args.force)
    if args.step in ("analyze", "all"):
        analyze(args.report_dir, args.sql_dir)
    if args.step in ("segment", "all"):
        segment(args.data_dir, args.report_dir, args.sql_dir)
    if args.step in ("cohorts", "all"):
        cohorts(args.data_dir, args.report_dir, args.sql_dir)
    if args.step in ("churn", "all"):
        churn(args.data_dir, args.report_dir)
    if args.step in ("export", "all"):
        export(args.data_dir)
    if args.step == "products":  # an extension, so not part of "all"
        products(args.report_dir, args.sql_dir)


if __name__ == "__main__":
    main()
