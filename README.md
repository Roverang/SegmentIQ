# SegmentIQ

[![CI](https://github.com/Roverang/SegmentIQ/actions/workflows/ci.yml/badge.svg)](https://github.com/Roverang/SegmentIQ/actions/workflows/ci.yml)

Customer analytics on 1.07 million retail transactions: checked sales metrics, RFM segments, retention cohorts, a
churn model and a Power BI report. Built with Python, PostgreSQL, scikit-learn and Power BI.

![Revenue Overview page of the Power BI report](docs/images/dashboard_revenue.png)

## Key results

| Area | Result |
| --- | --- |
| Sales | £18.98M net product sales from 39,516 orders |
| Segments | Champions are 21.3% of customers and 68.6% of identified net sales |
| Retention | 40.9% of new customers buy again within 90 days, 69.7% within a year |
| Churn model, test period | PR-AUC 0.738 and ROC-AUC 0.771, against 0.679 and 0.708 for a recency rule |

All figures come from the saved outputs in [`reports/`](reports). Money is in pounds sterling.

## Dataset

[Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii) holds the transactions of one UK online gift
retailer from 1 December 2009 to 9 December 2011. Many of its customers are wholesalers.

- 1,067,371 source rows. 22,523 of them appear in both worksheets and are counted once.
- 5,852 customers have an ID and a product order. 22.5% of rows have no customer ID.
- No source row is dropped. Each one is classified as a sale, cancellation, return, charge or adjustment.

The dataset is not in this repository. The pipeline downloads it from UCI and checks its SHA-256.

## Method

| Step | Approach |
| --- | --- |
| Net sales | Gross product sales less cancellations, returns and unlinked reversals. The split is inferred |
| Quality | 137 totals in PostgreSQL must match the Python profile |
| RFM | Recency, frequency and value scores, calculated in SQL and in Python. All 5,852 customers must match |
| Cohorts | Monthly retention from fully observed months only. All 300 cells must match between SQL and Python |
| Churn | No purchase in the 90 days after a cutoff, predicted from the 365 days before it |

More detail: [architecture](docs/architecture.md), [metric definitions](docs/metric_definitions.md),
[technical decisions](docs/decisions.md).

## Business findings

1. **Protect the best customers.** Champions, about a fifth of customers, bring in over two thirds of identified net
   sales.
2. **Win back At risk customers.** 289 customers who ordered often have not ordered recently. They account for £920,520
   of past net sales.
3. **Encourage the second order early.** 59.1% of new customers do not buy again within 90 days.
4. **Plan for the season.** November had the highest net sales in both 2010 and 2011.
5. **Capture customer IDs.** 13.1% of gross product sales have none, so they cannot be used for retention work.

These are patterns in past data, not proof of cause. None of these actions has been tested.

## Churn evaluation

Models were trained on cutoffs in December 2010 and March 2011, chosen on June 2011, and tested once on September 2011.
The model type, settings and threshold were fixed before the test. Logistic regression was kept, because the best tree model added only
0.0003 validation PR-AUC against a required 0.01.

| Test period, 4,324 customers | Logistic regression | Recency rule |
| --- | --- | --- |
| PR-AUC (churn rate 0.505) | 0.738 | 0.679 |
| ROC-AUC | 0.771 | 0.708 |
| Precision | 66.2% | 65.4% |
| Recall | 83.8% | 71.4% |

The PR-AUC gain is 0.059, with a 95% interval of 0.044 to 0.074. **The model overpredicts:** it expected 67.6% churn
and 50.5% was observed. Precision fell from 80.0% on validation data. Use the scores to rank customers, not as exact
probabilities. See the [full churn report](reports/churn_model_report.md).

## Power BI report

`SegmentIQ.pbip` has four pages: Revenue Overview, Customer Segmentation, Cohort Retention and Churn Risk. It is not
hosted online. The repository holds the model and report definitions, not the data: see the
[dashboard guide](dashboards/power_bi/README.md) to load it.

| Customer Segmentation | Cohort Retention | Churn Risk |
| --- | --- | --- |
| ![Customer Segmentation page](docs/images/dashboard_segments.png) | ![Cohort Retention page](docs/images/dashboard_retention.png) | ![Churn Risk page](docs/images/dashboard_churn.png) |

The pages were opened in Power BI Desktop 2.161, and 15 model totals were checked there against PostgreSQL. Slicers and
cross-filtering have not been tested by hand. Number grouping and dates follow the regional settings of the computer.

## Enterprise data architecture extension

An extension on the `enterprise-data-architecture` branch. It changes none of the results above.

| Part | Status |
| --- | --- |
| [Governed data products](docs/data_products.md): sales, customer, retention and returns, with contracts | Implemented. 80 checks pass on the full data |
| Virtual views and persisted snapshots, compared before and after a source change | Implemented in PostgreSQL |
| [Notebook](notebooks/databricks_data_products.ipynb) with the same products in Spark SQL | Run on local Apache Spark, **not on Databricks** |
| [SAP Business Data Cloud case study](docs/sap_business_data_cloud.md): S/4HANA, ECC, BW, Datasphere, Databricks, SAP Analytics Cloud | **Proposal only.** No SAP system was used |

The views and snapshots show the trade-off between live access and copies. They are not SAP zero-copy.

## Limitations

- One company and two years, ending in 2011. Do not generalize to other shops or to today.
- Churn is a proxy. 90 days without a purchase does not prove that a customer is lost.
- There is one test period, in autumn. Results in other seasons are unknown, and the 180-day results are only a
  sensitivity check.
- UCI does not separate returns from cancellations, so that split is inferred from timing.
- Purchases before December 2009 are unknown, so some "new" customers are not new.

## Run it

Requires Python 3.12 or newer, and [PostgreSQL](docs/database.md) for the SQL steps.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]" -c constraints.txt

segmentiq-data all               # or one step: download, build, report, load, analyze,
                                 # segment, cohorts, churn, export
segmentiq-data products          # optional: data products, after load
pytest
ruff check .
```

Database tests are skipped unless `SEGMENTIQ_TEST_DATABASE_URL` is set. See [database setup](docs/database.md#tests).

## Reports and documentation

- Reports: [data quality](reports/data_quality_report.md), [SQL analytics](reports/sql_analytics_report.md),
  [RFM segments](reports/rfm_segmentation_report.md), [cohorts](reports/cohort_retention_report.md),
  [churn model](reports/churn_model_report.md), [data products](reports/data_products_report.md)
- Documentation: [results](docs/results.md), [data dictionary](docs/data_dictionary.md),
  [SQL queries](docs/sql_queries.md), [churn definition](docs/churn_definition.md),
  [data provenance](docs/data_provenance.md)

| Path | Purpose |
| --- | --- |
| `src/segmentiq/` | Python package |
| `sql/` | Schema, views, queries and data products |
| `notebooks/` | Spark SQL notebook |
| `tests/` | Automated tests |
| `SegmentIQ.Report/`, `SegmentIQ.SemanticModel/` | Power BI project |
| `dashboards/` | Power BI guide, import queries and measures |
| `reports/`, `docs/` | Results and documentation |

## AI assistance

This project was built with substantial help from Claude Code, an AI coding assistant. It wrote most of the code, tests
and documentation, under the direction of the repository owner.

## License

The project code is under the [MIT License](LICENSE).

The dataset is not covered by it. Online Retail II is licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/legalcode): Chen, D. (2012). Online Retail II [Dataset]. UCI
Machine Learning Repository. <https://doi.org/10.24432/C5CG6D>. The reports, figures and screenshots here are adapted
from it. If you share them, keep this credit. See [provenance and changes](docs/data_provenance.md).

The base theme in `SegmentIQ.Report/StaticResources/SharedResources/` is a Microsoft file that Power BI Desktop adds to
every project. The MIT License here does not cover it.
