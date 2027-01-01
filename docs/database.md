# Database setup and ETL

## Schemas

| Schema | Contents |
| --- | --- |
| `staging` | Every source row unchanged (`transaction_line`), file provenance (`source_file`), the load history (`load_run`) and a view of the rows left out of `core` (`sheet_overlap`) |
| `core` | Unique records: `customer`, `product`, `invoice`, `invoice_line` |
| `analytics` | Views: `product_order`, `line_value`, `customer_rfm`, `cohort_retention` |
| `data_product`, `data_product_snapshot` | Optional [data products](data_products.md) as views and as snapshots, added by the `products` step |

`sql/schema.sql` and `sql/views.sql` define them. Main design choices:

- **Money** is `numeric`, never floating point. A price with more than three decimals makes the load
  fail, so nothing is rounded silently. `line_total` is calculated by the database.
- **Lineage:** each `core.invoice_line` row references its worksheet and Excel row in `staging`, which
  references the file, its SHA-256, source, license and retrieval time.
- **Worksheet overlap** is in `staging` only. Everything in `core` counts once.
- **Missing customers** are `NULL` in `core.invoice`. Revenue queries include them, and customer
  queries leave them out.
- **Classifications and flags** from Phase 01 are stored as follows. Those marked inferred are
  explained in the [metric definitions](metric_definitions.md).

| Phase 01 column | In the database |
| --- | --- |
| `record_class`, `value_component` (cancellation or return is inferred), `is_repeated_line` | Same names in `core.invoice_line` |
| `non_product_type` (inferred), `is_non_product` | `core.product.non_product_type`, `NULL` for products |
| `is_cancellation`, `is_accounting_adjustment` | `core.invoice.invoice_type` |
| `is_missing_customer` | `core.invoice.customer_id IS NULL` |
| `is_sheet_overlap` | A row in `staging.sheet_overlap` |

## Setup

Any PostgreSQL 18 server works. Set `DATABASE_URL`, or the standard `PGHOST`, `PGUSER` and related
variables. Do not put passwords in files that Git tracks.

To run a private local server without Docker or a Windows service, unpack the
[PostgreSQL binaries](https://www.enterprisedb.com/download-postgresql-binaries) and run:

```powershell
python scripts/local_postgres.py init --bin D:\tools\pgsql-18\bin
$env:DATABASE_URL = python scripts/local_postgres.py url
```

The server listens on `localhost:54329` only. Its data, log and generated password are in `.postgres/`,
which Git ignores, so it uses the drive that holds the project. Use `start`, `stop` and `status` to
control it. It does not start with Windows. To start again from nothing, stop it and delete
`.postgres/`.

Allow 2 GB of disk space. The loaded database takes about 470 MB, and the rest is for the write-ahead
log. The load reads the file in batches and does not need much memory.

## Run

```bash
segmentiq-data all       # every step in order
segmentiq-data load      # only load PostgreSQL
segmentiq-data analyze   # only reconcile and write the SQL report
segmentiq-data segment   # only segment customers and compare SQL with Python
segmentiq-data cohorts   # only analyze cohorts and compare SQL with Python
segmentiq-data products  # publish and check the data products (not part of all)
```

`load` replaces the contents in one transaction:

1. It takes a lock, so two loads cannot run at once, and creates anything missing in the schema.
2. If the processed file has the same SHA-256 as the last load, it stops without changes. Use `--force`
   to load it again.
3. It copies the file, refuses conflicting invoices or products, and refills all tables.
4. It checks that source rows equal unique rows plus overlap, and records the load.

Any error or interruption rolls everything back and leaves the previous data in place. Loading the same
file always gives the same tables, including the generated line IDs.

`CREATE TABLE IF NOT EXISTS` does not alter existing tables. After changing a table in
`sql/schema.sql`, drop the `data_product`, `data_product_snapshot`, `analytics`, `core` and `staging`
schemas and load again.

## Reconciliation

`analyze` compares the database with `reports/data_profile.json`, whose main totals were recounted
independently in Phase 01. Counts must be equal, and values must be equal to the penny. It also finds
the worksheet overlap again from the unchanged source rows. The command fails if any check differs.

## Tests

The database tests need a server where they may create databases. Each run uses its own temporary
database and drops it afterwards.

```powershell
$env:SEGMENTIQ_TEST_DATABASE_URL = $env:DATABASE_URL
pytest
```

Without that variable these tests are skipped. CI always runs them against PostgreSQL 18.
