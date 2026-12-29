"""Download the Online Retail II dataset and record where it came from."""

import hashlib
import json
import shutil
import urllib.request
import zipfile
from datetime import UTC, datetime
from pathlib import Path

DATASET_NAME = "Online Retail II"
DATASET_PAGE = "https://archive.ics.uci.edu/dataset/502/online+retail+ii"
DOWNLOAD_URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
DOI = "https://doi.org/10.24432/C5CG6D"
LICENSE = "CC BY 4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/legalcode"
CITATION = (
    "Chen, D. (2012). Online Retail II [Dataset]. UCI Machine Learning Repository. " + DOI + "."
)
WORKBOOK_NAME = "online_retail_II.xlsx"
# Computed from the file served by UCI on 2026-12-29. UCI does not publish a checksum.
WORKBOOK_SHA256 = "bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980"
PROVENANCE_NAME = "provenance.json"


class ChecksumError(RuntimeError):
    """The file does not match the expected checksum."""


def sha256_of(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def verify_checksum(path: Path, expected: str) -> None:
    actual = sha256_of(path)
    if actual != expected:
        raise ChecksumError(f"{path}: expected SHA-256 {expected}, got {actual}")


def download_dataset(
    raw_dir: Path,
    *,
    url: str = DOWNLOAD_URL,
    expected_sha256: str = WORKBOOK_SHA256,
) -> Path:
    """Return the verified workbook, downloading it only when it is not already there.

    An existing file with the wrong checksum raises an error and is never overwritten.
    """
    raw_dir.mkdir(parents=True, exist_ok=True)
    workbook = raw_dir / WORKBOOK_NAME
    if workbook.exists():
        verify_checksum(workbook, expected_sha256)
        return workbook

    archive = raw_dir / "download.zip.part"
    extracted = raw_dir / (WORKBOOK_NAME + ".part")
    try:
        with urllib.request.urlopen(url, timeout=60) as response, archive.open("wb") as file:
            shutil.copyfileobj(response, file)
        with (
            zipfile.ZipFile(archive) as bundle,
            bundle.open(WORKBOOK_NAME) as source,
            extracted.open("wb") as target,
        ):
            shutil.copyfileobj(source, target)
        verify_checksum(extracted, expected_sha256)
        provenance = {
            "dataset": DATASET_NAME,
            "page": DATASET_PAGE,
            "download_url": url,
            "doi": DOI,
            "license": LICENSE,
            "license_url": LICENSE_URL,
            "citation": CITATION,
            "retrieved_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "archive": {"bytes": archive.stat().st_size, "sha256": sha256_of(archive)},
            "workbook": {
                "name": WORKBOOK_NAME,
                "bytes": extracted.stat().st_size,
                "sha256": expected_sha256,
            },
        }
        (raw_dir / PROVENANCE_NAME).write_text(
            json.dumps(provenance, indent=2) + "\n", encoding="utf-8"
        )
        extracted.replace(workbook)
    finally:
        archive.unlink(missing_ok=True)
        extracted.unlink(missing_ok=True)
    return workbook
