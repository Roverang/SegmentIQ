import hashlib
import json
import zipfile

import pytest

from segmentiq.acquisition import (
    PROVENANCE_NAME,
    WORKBOOK_NAME,
    ChecksumError,
    download_dataset,
)

CONTENT = b"workbook bytes"
CONTENT_SHA256 = hashlib.sha256(CONTENT).hexdigest()


@pytest.fixture
def archive_url(tmp_path):
    path = tmp_path / "source.zip"
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr(WORKBOOK_NAME, CONTENT)
    return path.as_uri()


def test_download_extracts_workbook_and_records_provenance(tmp_path, archive_url):
    raw = tmp_path / "raw"
    workbook = download_dataset(raw, url=archive_url, expected_sha256=CONTENT_SHA256)

    assert workbook.read_bytes() == CONTENT
    provenance = json.loads((raw / PROVENANCE_NAME).read_text(encoding="utf-8"))
    assert provenance["workbook"]["sha256"] == CONTENT_SHA256
    assert provenance["license"] == "CC BY 4.0"
    assert {p.name for p in raw.iterdir()} == {WORKBOOK_NAME, PROVENANCE_NAME}


def test_unexpected_download_is_rejected_and_leaves_nothing_behind(tmp_path, archive_url):
    raw = tmp_path / "raw"
    with pytest.raises(ChecksumError):
        download_dataset(raw, url=archive_url, expected_sha256="0" * 64)
    assert list(raw.iterdir()) == []


def test_verified_workbook_is_reused_without_downloading(tmp_path):
    (tmp_path / WORKBOOK_NAME).write_bytes(CONTENT)
    missing = (tmp_path / "missing.zip").as_uri()
    download_dataset(tmp_path, url=missing, expected_sha256=CONTENT_SHA256)


def test_modified_workbook_is_reported_and_not_overwritten(tmp_path, archive_url):
    workbook = tmp_path / WORKBOOK_NAME
    workbook.write_bytes(b"edited")
    with pytest.raises(ChecksumError):
        download_dataset(tmp_path, url=archive_url, expected_sha256=CONTENT_SHA256)
    assert workbook.read_bytes() == b"edited"
