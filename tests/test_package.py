"""Smoke test for the package installation."""

import re

import segmentiq


def test_package_exposes_version() -> None:
    assert re.match(r"\d+\.\d+\.\d+", segmentiq.__version__)
