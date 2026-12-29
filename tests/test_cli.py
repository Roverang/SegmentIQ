import json

import pytest

from segmentiq import cli
from segmentiq.acquisition import WORKBOOK_NAME, ChecksumError, sha256_of


@pytest.fixture
def data_dir(tmp_path, write_workbook, row):
    days = [("2010-01-05", 500001), ("2010-12-02", 500002), ("2011-11-30", 500003)]
    rows = [row(invoice=number, date=f"{day} 10:00") for day, number in days]
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    write_workbook(rows[:2], rows[1:]).replace(raw / WORKBOOK_NAME)
    return tmp_path / "data"


def test_build_and_report_are_reproducible(data_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "WORKBOOK_SHA256", sha256_of(data_dir / "raw" / WORKBOOK_NAME))
    outputs = []
    for name in ("one", "two"):
        reports = tmp_path / name
        for step in ("build", "report"):
            cli.main([step, "--data-dir", str(data_dir), "--report-dir", str(reports)])
        outputs.append({p.name: p.read_bytes() for p in reports.iterdir()})

    assert outputs[0] == outputs[1]
    assert json.loads(outputs[0]["data_profile.json"])["sources"]["total_rows"] == 4
    assert "| **Total** | 4 |" in outputs[0]["data_quality_report.md"].decode("utf-8")


def test_build_refuses_an_unverified_workbook(data_dir):
    with pytest.raises(ChecksumError):
        cli.main(["build", "--data-dir", str(data_dir)])
