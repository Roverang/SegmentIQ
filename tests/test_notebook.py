"""Static checks of the Spark notebook. Spark itself is not a dependency of this project."""

import json
from pathlib import Path

ROOT = Path(__file__).parents[1]
NOTEBOOK = json.loads(
    (ROOT / "notebooks" / "databricks_data_products.ipynb").read_text(encoding="utf-8")
)
CODE = ["".join(cell["source"]) for cell in NOTEBOOK["cells"] if cell["cell_type"] == "code"]


def test_notebook_is_clean_and_compiles():
    assert NOTEBOOK["nbformat"] == 4
    for cell in NOTEBOOK["cells"]:
        assert not cell.get("outputs") and cell.get("execution_count") is None
    for number, source in enumerate(CODE):
        compile(source, f"cell {number}", "exec")


def test_notebook_builds_every_contract_product():
    contracts = json.loads(
        (ROOT / "sql" / "data_product_contracts.json").read_text(encoding="utf-8")
    )
    text = "\n".join(CODE)
    for name, contract in contracts["products"].items():
        assert f"TEMPORARY VIEW {name} AS" in text
        assert all(column in text for column in contract["columns"])


def test_notebook_states_what_was_not_run():
    assert "not run on Databricks" in "".join(NOTEBOOK["cells"][0]["source"])
