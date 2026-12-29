# SegmentIQ

A customer intelligence and predictive analytics platform.

**Status:** Phase 01, dataset acquisition and data profiling. No models or dashboards yet.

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

## Data pipeline

```bash
segmentiq-data all
```

This downloads [Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii) from
UCI, checks its SHA-256, combines both worksheets and writes the report. The steps can also be run
one at a time with `download`, `build` and `report`.

- [Data quality and feasibility report](reports/data_quality_report.md)
- [Data dictionary](docs/data_dictionary.md)
- [Metric definitions](docs/metric_definitions.md)
- [Churn definition](docs/churn_definition.md)
- [Provenance and license](docs/data_provenance.md)
- [Proposed PostgreSQL schema](sql/schema_proposal.sql)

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
