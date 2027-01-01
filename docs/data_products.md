# Governed data products

Four reusable SQL products expose the existing SegmentIQ analytics. Each has a contract and two ways to read it: a
view and a persisted snapshot. They add to the pipeline and change none of its results.

This is an architectural demonstration in one PostgreSQL database. It is **not** SAP zero-copy, and no SAP system was
used. The [SAP Business Data Cloud case study](sap_business_data_cloud.md) covers how the ideas could carry over.

| Product | One row per | Use it for |
| --- | --- | --- |
| `sales_daily` | Day and country | Sales value, orders, reversals |
| `customer_360` | Customer | Value, recency, RFM segment |
| `retention_monthly` | Cohort month and later month | Retention |
| `returns_monthly` | Product and month | Cancellations and returns, both inferred |

Every column, type, definition and measured result is in the [generated catalog](../reports/data_products_report.md).

## Run

```bash
segmentiq-data products
```

Run `load` first. The step is separate from `all`. It creates the products, refreshes the snapshots when there is a
newer load, runs every check, tries a source change that it rolls back, and writes the catalog. It stops with an error
if a check fails. While it refreshes or tries the change, loads have to wait, and so may readers of the snapshots.

## Lineage

```mermaid
flowchart LR
    F[UCI workbook] --> S[staging<br/>every source row] --> C[core<br/>unique classified lines] --> A[analytics views]
    A --> V[data_product<br/>views]
    V -->|refresh| P[data_product_snapshot<br/>materialized views]
    V --> U[Consumers]
    P --> U
```

Each core line still points to its worksheet row and file checksum. The snapshots are built from the published views, so
each definition exists only once.

## Contract

[`sql/data_product_contracts.json`](../sql/data_product_contracts.json) records the version, owner, source, refresh
policy, keys, lineage, columns and rules. The step checks the following on both access paths:

- Column names, order and types match the contract.
- Keys are unique and no value is missing.
- Every rule holds, for example that net equals gross plus reversals.
- Totals equal those calculated directly from `core`, without the analytics views in between.

Snapshots also have a unique index on the key, so a refresh with repeated keys fails.

Change the version when the contract changes: a major version for a removed or redefined column, a minor one for a new
column. This is a convention. No tool enforces it.

Access rights are not set up, because the local database has one user. In shared use, consumers would get read access to
the two product schemas only, and `customer_id` would be treated as personal data.

## Virtual and persisted access

| | View | Snapshot |
| --- | --- | --- |
| Freshness | Always shows the current core data | Shows the data of the last refresh |
| Consistency | One query sees one state. Two queries can see different loads | All four come from one state and change together |
| Refresh | None | After every load. A full rebuild, not an incremental one |
| Storage | None | About 9 MB here, next to a 478 MB database |
| Work on reading | Calculated from about a million lines every time | Reads stored rows |
| If the source is down | Not readable | Readable when stored in another system. Not here, because both share one database |
| Good for | Current figures, small loads, controlled data that should not be copied | Dashboards, many readers, a fixed reporting state |

No speed comparison is given, because timings on one laptop would not carry over to other systems.

### What the source-change test showed

One order of £100.00 was added to the loaded data and rolled back afterwards:

| State | Net sales, view | Net sales, snapshot | Snapshot reported stale |
| --- | --- | --- | --- |
| Before | £18,981,261.52 | £18,981,261.52 | No |
| After the change | £18,981,361.52 | £18,981,261.52 | Yes |
| After the refresh | £18,981,361.52 | £18,981,361.52 | No |

After the change, one row each in `sales_daily`, `customer_360` and `returns_monthly` was out of date. Retention did not
change, because December 2011 is incomplete and left out. After the refresh, every row matched again.

### Refresh policy

- All snapshots are refreshed in one transaction. If one fails, all keep their old contents.
- A refresh and a load cannot run at the same time.
- `data_product.snapshot_status` compares the newest load with the one behind the snapshots.
- It only sees changes made by a load. A manual edit to `core` is found by the full row comparison instead, and by the
  totals if it changes one of them.
- There is no schedule, because the source is a fixed historical file.

## Databricks notebook

[`notebooks/databricks_data_products.ipynb`](../notebooks/databricks_data_products.ipynb) builds the same four products
in Spark SQL from `transactions.parquet`.

- **Run locally:** on 1 January 2027, every cell ran on open-source Apache Spark 4.0.1 with Java 17. All 75,599 rows of
  the four products were identical to the PostgreSQL snapshots. This was a one-time check, and Spark is not a dependency
  of this project.
- **Not run on Databricks.** It uses only standard Spark SQL and no local paths, but Unity Catalog volumes, access rights
  and the runtime were not tested.
- **Not run at all:** the optional last step that saves the products as Delta tables.

## Limits

- Refreshing blocks readers of a snapshot until the transaction ends. `REFRESH ... CONCURRENTLY` would avoid that, at the
  cost of more work, and the unique indexes it needs already exist.
- Every refresh is a full rebuild. That is enough for this data size.
- The products are in one database, so they show the trade-off but not network, security or cross-system behavior.
