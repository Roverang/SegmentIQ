# Architecture and methodology

```mermaid
flowchart LR
    UCI[UCI workbook] -->|download, SHA-256| RAW[data/raw]
    RAW -->|build: combine, classify, flag| PQ[transactions.parquet]
    PQ -->|report| QR[Quality report and profile]
    PQ -->|load: one transaction| PG[(PostgreSQL)]
    PG -->|analyze: SQL KPIs| AR[SQL report]
    QR -.->|reconcile| AR
    PQ -->|segment, cohorts| SEG[RFM and cohort reports]
    PG -.->|must match| SEG
    PQ -->|churn| ML[Churn model and scores]
    PG -->|export: star schema| BI[Power BI files]
    ML --> BI
    PG -->|products: separate step| DP[Data products:<br/>views and snapshots]
    PQ -.->|same products| NB[Spark SQL notebook]
```

| Module in `src/segmentiq/` | Job |
| --- | --- |
| `acquisition` | Download, checksum, provenance |
| `transactions` | Read both worksheets, find overlap, classify every row |
| `profiling`, `reporting` | Quality metrics and report |
| `database`, `analytics` | Load PostgreSQL, run KPI queries, reconcile |
| `rfm`, `cohorts` | Segmentation and retention, each also written in SQL |
| `churn`, `churn_report` | Time-based datasets, models, evaluation, report |
| `bi` | Power BI export and checks |
| `data_products` | Publish, refresh and check the data products |
| `cli` | One command per step |

## How results are checked

- The workbook must match a fixed SHA-256 before every build.
- No source row is dropped. Each has one class and one value component, and the totals must add up.
- 137 checks compare PostgreSQL with the Python profile, to the penny.
- RFM must match between SQL and Python for every customer, and cohorts for every cell.
- The Power BI export must have unique keys, no unmatched keys and the same totals as PostgreSQL.
- Tests use small datasets with hand-calculated results, and run against a real PostgreSQL server in CI.

Any failed check stops the command.

## Enterprise data architecture extension

This extension adds to the pipeline and changes none of its results. It is not part of `segmentiq-data all`.

- **Implemented:** four [data products](data_products.md) with contracts, each as a view and as a snapshot, and a
  Spark SQL notebook with the same products.
- **Proposed only:** the [SAP Business Data Cloud case study](sap_business_data_cloud.md). No SAP system or Databricks
  workspace was used.

## Methods in short

| Topic | Rule | Details |
| --- | --- | --- |
| Net sales | Gross product sales less cancellations, returns and unlinked reversals | [Metric definitions](metric_definitions.md) |
| RFM | Rank-based scores, ties share a score, value net of reversals | [RFM report](../reports/rfm_segmentation_report.md) |
| Retention | Only fully observed months and windows | [Cohort report](../reports/cohort_retention_report.md) |
| Churn | No purchase in 90 days, split by time, one test evaluation | [Churn definition](churn_definition.md) |

The reasons behind the main choices are in [technical decisions](decisions.md).

## Reproducibility

On 29 December 2026, `segmentiq-data all` ran on the full data in 194 seconds with exit code 0. It rebuilt the
Parquet file and every report, chart and metrics file with no change from the committed versions. The run reused
the verified download and the unchanged database load. Package versions are pinned in `constraints.txt`, and the
churn model uses a fixed random seed.
