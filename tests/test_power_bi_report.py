import importlib.util
import json
import shutil
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "power_bi_report.py"
spec = importlib.util.spec_from_file_location("power_bi_report", SCRIPT)
power_bi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(power_bi)


@pytest.fixture
def report(tmp_path, monkeypatch):
    """A copy of the report, so that tests can change it."""
    shutil.copytree(power_bi.REPORT / "definition", tmp_path / "definition")
    monkeypatch.setattr(power_bi, "REPORT", tmp_path)
    return tmp_path / "definition" / "pages"


def change(path, edit):
    content = json.loads(path.read_text(encoding="utf-8"))
    edit(content)
    path.write_text(json.dumps(content), encoding="utf-8")


def test_report_has_four_pages_and_uses_only_model_fields(report):
    order = json.loads((report / "pages.json").read_text(encoding="utf-8"))["pageOrder"]
    names = [
        json.loads((report / p / "page.json").read_text("utf-8"))["displayName"] for p in order
    ]
    assert names == ["Revenue Overview", "Customer Segmentation", "Cohort Retention", "Churn Risk"]
    assert power_bi.structure_errors() == []


def test_structure_check_finds_unknown_fields_and_overlaps(report):
    card = report / "churn_risk" / "visuals" / "card_flagged" / "visual.json"
    query = "queryState"
    change(
        card,
        lambda c: c["visual"]["query"][query]["Data"]["projections"][0]["field"]["Measure"].update(
            Property="Missing"
        ),
    )
    change(card, lambda c: c["position"].update(x=30))
    errors = " ".join(power_bi.structure_errors())
    assert "unknown field fact_sales[Missing]" in errors
    assert "overlaps" in errors
