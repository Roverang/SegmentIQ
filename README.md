# SegmentIQ

A customer intelligence and predictive analytics platform.

**Status:** Phase 06, Power BI data model. No report file is included.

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
UCI, checks its SHA-256, combines both worksheets, writes the quality report, loads PostgreSQL and
runs the KPI queries. The steps can also be run one at a time with `download`, `build`, `report`,
`load`, `analyze`, `segment`, `cohorts`, `churn` and `export`. All from `load` on, except `churn`, need a
database: see [database setup](docs/database.md).

- [Data quality and feasibility report](reports/data_quality_report.md)
- [Data dictionary](docs/data_dictionary.md)
- [Metric definitions](docs/metric_definitions.md)
- [Churn definition](docs/churn_definition.md)
- [Provenance and license](docs/data_provenance.md)
- [Database setup and ETL](docs/database.md)
- [SQL queries and KPIs](docs/sql_queries.md)
- [SQL analytics report](reports/sql_analytics_report.md)
- [RFM segmentation report](reports/rfm_segmentation_report.md)
- [Cohort and retention report](reports/cohort_retention_report.md)
- [Churn model report](reports/churn_model_report.md)
- [Power BI setup](dashboards/power_bi/README.md)
- [Technical decisions](docs/decisions.md)

## Development

The database tests are skipped unless `SEGMENTIQ_TEST_DATABASE_URL` is set. See
[database setup](docs/database.md#tests).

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
| `dashboards/` | Power BI import queries, measures and layouts |
| `reports/` | Generated reports and figures |
| `docs/` | Project documentation |
| `scripts/` | Command-line and utility scripts |
