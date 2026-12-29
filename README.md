# SegmentIQ

A customer intelligence and predictive analytics platform.

It turns 1.07 million rows of UCI Online Retail II into checked sales metrics, customer segments, retention
cohorts, a churn model and files ready for Power BI.

| Result | Value |
| --- | --- |
| Net product sales | £18.98M from 39,516 orders |
| Champions segment | 21.3% of customers, 68.6% of identified net sales |
| New customers who buy again within 90 days | 40.9% |
| Churn model on the test period | PR-AUC 0.738, against 0.679 for a recency rule |

The churn model overpredicts in the test period, so use it to rank customers. No Power BI report file is included.
See [results, insights and limitations](docs/results.md) and [architecture](docs/architecture.md).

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
UCI, checks its SHA-256, combines both worksheets, writes the quality report, loads PostgreSQL,
runs the analyses, trains the churn model and exports the Power BI files. The steps can also be run one at a time with `download`, `build`, `report`,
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
- [Power BI dashboard guide](dashboards/power_bi/README.md)
- [Technical decisions](docs/decisions.md)
- [Resume bullets and interview notes](docs/resume_and_interview.md)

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

## License

The project code is under the [MIT License](LICENSE).

The dataset is not covered by it. Online Retail II is licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/legalcode): Chen, D. (2012). Online Retail II [Dataset]. UCI
Machine Learning Repository. <https://doi.org/10.24432/C5CG6D>. If you share the reports, figures or exports made from
it, keep this credit and say that the data was adapted. See [provenance and changes](docs/data_provenance.md).
