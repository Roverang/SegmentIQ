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
from segmentiq.analytics import reconcile, render_analytics_report, run_queries
from segmentiq.database import connect, load_transactions
from segmentiq.profiling import build_profile
from segmentiq.reporting import render_report
from segmentiq.transactions import classify_transactions, read_workbook

PROCESSED_NAME = "transactions.parquet"
PROFILE_NAME = "data_profile.json"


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


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="segmentiq-data", description=__doc__)
    parser.add_argument(
        "step",
        choices=["download", "build", "report", "load", "analyze", "all"],
        help="download the workbook, build the processed file, write the quality report, load "
        "PostgreSQL, run the SQL analytics, or do everything in that order",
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


if __name__ == "__main__":
    main()
