"""Command line entry point for the data pipeline."""

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

import pandas as pd

from segmentiq.acquisition import WORKBOOK_NAME, WORKBOOK_SHA256, download_dataset, verify_checksum
from segmentiq.profiling import build_profile
from segmentiq.reporting import render_report
from segmentiq.transactions import classify_transactions, read_workbook

PROCESSED_NAME = "transactions.parquet"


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
        report_dir / "data_profile.json": json.dumps(profile, indent=2) + "\n",
        report_dir / "data_quality_report.md": render_report(profile),
    }
    for path, text in outputs.items():
        path.write_text(text, encoding="utf-8", newline="\n")
    return list(outputs)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="segmentiq-data", description=__doc__)
    parser.add_argument(
        "step",
        choices=["download", "build", "report", "all"],
        help="download the workbook, build the processed file, write the report, or do all three",
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--report-dir", type=Path, default=Path("reports"))
    args = parser.parse_args(argv)

    if args.step in ("download", "all"):
        print(f"Verified {download_dataset(args.data_dir / 'raw')}")
    if args.step in ("build", "all"):
        print(f"Wrote {build(args.data_dir)}")
    if args.step in ("report", "all"):
        for path in report(args.data_dir, args.report_dir):
            print(f"Wrote {path}")


if __name__ == "__main__":
    main()
