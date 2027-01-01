-- Governed data products. Safe to run repeatedly. Their contracts are in data_product_contracts.json, next to this file.
--
-- data_product           views: virtual access, always as current as core
-- data_product_snapshot  materialized views: persisted access, as current as the last refresh

CREATE SCHEMA IF NOT EXISTS data_product;
CREATE SCHEMA IF NOT EXISTS data_product_snapshot;

-- Sales value and orders per day and country. Every column can be added up.
CREATE OR REPLACE VIEW data_product.sales_daily AS
WITH orders AS (
    SELECT ordered_at::date AS sales_date, country, count(*) AS orders
    FROM analytics.product_order
    GROUP BY 1, 2
),
value AS (
    SELECT
        line_at::date                AS sales_date,
        country,
        sum(gross_product_sales)     AS gross_product_sales,
        sum(inferred_cancellations)  AS inferred_cancellations,
        sum(inferred_returns)        AS inferred_returns,
        sum(unlinked_reversals)      AS unlinked_reversals,
        sum(net_product_sales)       AS net_product_sales,
        sum(non_product_charges)     AS non_product_charges,
        sum(accounting_adjustments)  AS accounting_adjustments
    FROM analytics.line_value
    GROUP BY 1, 2
)
SELECT
    v.sales_date,
    v.country,
    coalesce(o.orders, 0)                     AS orders,
    v.gross_product_sales::numeric(18, 3)     AS gross_product_sales,
    v.inferred_cancellations::numeric(18, 3)  AS inferred_cancellations,
    v.inferred_returns::numeric(18, 3)        AS inferred_returns,
    v.unlinked_reversals::numeric(18, 3)      AS unlinked_reversals,
    v.net_product_sales::numeric(18, 3)       AS net_product_sales,
    v.non_product_charges::numeric(18, 3)     AS non_product_charges,
    v.accounting_adjustments::numeric(18, 3)  AS accounting_adjustments
FROM value AS v
LEFT JOIN orders AS o USING (sales_date, country);

-- One row per customer with at least one product order.
CREATE OR REPLACE VIEW data_product.customer_360 AS
WITH latest AS (
    SELECT DISTINCT ON (customer_id) customer_id, country
    FROM analytics.product_order
    WHERE customer_id IS NOT NULL
    ORDER BY customer_id, ordered_at DESC, invoice_no DESC
)
SELECT
    r.customer_id,
    l.country                                       AS latest_country,
    r.first_order_date,
    r.last_order_date,
    date_trunc('month', r.first_order_date)::date   AS cohort_month,
    r.recency_days,
    r.frequency                                     AS orders,
    r.gross_product_sales::numeric(18, 3)           AS gross_product_sales,
    r.monetary::numeric(18, 3)                      AS net_product_sales,
    r.frequency > 1                                 AS is_returning,
    r.r_score,
    r.f_score,
    r.m_score,
    r.segment
FROM analytics.customer_rfm AS r
JOIN latest AS l USING (customer_id);

-- Share of each monthly cohort that ordered in a later month. Complete months only.
CREATE OR REPLACE VIEW data_product.retention_monthly AS
SELECT
    cohort_month,
    month_number,
    cohort_size,
    active_customers,
    retention_rate::numeric(7, 6)                  AS retention_rate,
    -- The data starts here, so this cohort also holds customers from before it.
    cohort_month = min(cohort_month) OVER ()       AS may_include_older_customers
FROM analytics.cohort_retention;

-- Sales and reversals per product and month, for products only. Every number can be added up.
CREATE OR REPLACE VIEW data_product.returns_monthly AS
SELECT
    date_trunc('month', v.line_at)::date           AS month,
    v.stock_code,
    coalesce(sum(v.quantity) FILTER (WHERE v.value_component = 'gross_product_sale'), 0)
        AS units_sold,
    coalesce(-sum(v.quantity) FILTER (WHERE v.value_component <> 'gross_product_sale'), 0)
        AS units_reversed,
    count(*) FILTER (WHERE v.value_component <> 'gross_product_sale')
        AS reversal_lines,
    sum(v.gross_product_sales)::numeric(18, 3)     AS gross_product_sales,
    sum(v.inferred_cancellations)::numeric(18, 3)  AS inferred_cancellations,
    sum(v.inferred_returns)::numeric(18, 3)        AS inferred_returns,
    sum(v.unlinked_reversals)::numeric(18, 3)      AS unlinked_reversals
FROM analytics.line_value AS v
WHERE v.value_component IN (
    'gross_product_sale', 'product_cancellation', 'product_return', 'product_reversal_unlinked'
)
GROUP BY 1, 2;

-- The unique indexes enforce the contract keys on every refresh.
CREATE MATERIALIZED VIEW IF NOT EXISTS data_product_snapshot.sales_daily AS
SELECT * FROM data_product.sales_daily WITH NO DATA;
CREATE UNIQUE INDEX IF NOT EXISTS sales_daily_key
    ON data_product_snapshot.sales_daily (sales_date, country);

CREATE MATERIALIZED VIEW IF NOT EXISTS data_product_snapshot.customer_360 AS
SELECT * FROM data_product.customer_360 WITH NO DATA;
CREATE UNIQUE INDEX IF NOT EXISTS customer_360_key
    ON data_product_snapshot.customer_360 (customer_id);

CREATE MATERIALIZED VIEW IF NOT EXISTS data_product_snapshot.retention_monthly AS
SELECT * FROM data_product.retention_monthly WITH NO DATA;
CREATE UNIQUE INDEX IF NOT EXISTS retention_monthly_key
    ON data_product_snapshot.retention_monthly (cohort_month, month_number);

CREATE MATERIALIZED VIEW IF NOT EXISTS data_product_snapshot.returns_monthly AS
SELECT * FROM data_product.returns_monthly WITH NO DATA;
CREATE UNIQUE INDEX IF NOT EXISTS returns_monthly_key
    ON data_product_snapshot.returns_monthly (month, stock_code);

-- One row per refresh of all snapshots together, with the load that they were built from.
CREATE TABLE IF NOT EXISTS data_product_snapshot.refresh_run (
    refresh_run_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    load_run_id    integer     NOT NULL,
    refreshed_at   timestamptz NOT NULL DEFAULT clock_timestamp()
);

-- Compares the newest load with the newest refresh. It only sees changes made by the load process.
CREATE OR REPLACE VIEW data_product.snapshot_status AS
SELECT
    l.load_run_id AS current_load,
    l.loaded_at,
    r.load_run_id AS snapshot_load,
    r.refreshed_at,
    r.load_run_id IS DISTINCT FROM l.load_run_id AS is_stale
FROM (SELECT * FROM staging.load_run ORDER BY load_run_id DESC LIMIT 1) AS l
LEFT JOIN (
    SELECT * FROM data_product_snapshot.refresh_run ORDER BY refresh_run_id DESC LIMIT 1
) AS r ON true;
