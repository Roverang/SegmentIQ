# SegmentIQ

A customer intelligence and predictive analytics platform.

**Status:** Phase 00, repository and environment setup. No analytics are implemented yet.

## Setup

Requires Python 3.12 or newer.

```bash
python -m venv .venv

# Windows (PowerShell)
.venv\Scripts\Activate.ps1
# macOS / Linux
source .venv/bin/activate

python -m pip install -e ".[dev]" -c constraints.txt
```

Dependency ranges live in `pyproject.toml`; `constraints.txt` pins the exact versions used
locally and in CI.

## Development

```bash
pytest
ruff check .
ruff format --check .
```

## Structure

| Path | Purpose |
| --- | --- |
| `src/segmentiq/` | Python package |
| `tests/` | Automated tests |
| `sql/` | SQL queries and schema definitions |
| `notebooks/` | Exploratory notebooks |
| `data/raw/`, `data/processed/` | Local datasets, not committed |
| `dashboards/` | Dashboard sources |
| `reports/` | Generated reports and figures |
| `docs/` | Project documentation |
| `scripts/` | Command-line and utility scripts |
