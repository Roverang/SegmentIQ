-- Shared building blocks for the queries in sql/queries. Safe to run repeatedly.

CREATE SCHEMA IF NOT EXISTS analytics;

-- Source rows that are left out of core. After a load this is exactly the worksheet overlap.
CREATE OR REPLACE VIEW staging.sheet_overlap AS
SELECT s.*
FROM staging.transaction_line AS s
WHERE NOT EXISTS (
    SELECT 1
    FROM core.invoice_line AS l
    WHERE l.source_file_id = s.source_file_id
        AND l.source_sheet = s.source_sheet
        AND l.source_row = s.source_row
);

-- One row per order: an invoice with at least one product sale line. customer_id is NULL for
-- anonymous orders, which count towards revenue but not towards customer measures.
CREATE OR REPLACE VIEW analytics.product_order AS
SELECT
    i.invoice_no,
    i.customer_id,
    i.country,
    min(l.line_at)    AS ordered_at,
    sum(l.quantity)   AS units,
    sum(l.line_total) AS gross_product_sales
FROM core.invoice AS i
JOIN core.invoice_line AS l USING (invoice_no)
WHERE l.value_component = 'gross_product_sale'
GROUP BY i.invoice_no;

-- Every unique line with its value split into separate columns, so that they cannot be mixed.
CREATE OR REPLACE VIEW analytics.line_value AS
SELECT
    l.invoice_line_id,
    l.invoice_no,
    i.customer_id,
    i.country,
    l.stock_code,
    l.line_at,
    l.quantity,
    l.value_component,
    CASE WHEN l.value_component = 'gross_product_sale' THEN l.line_total ELSE 0 END
        AS gross_product_sales,
    CASE WHEN l.value_component = 'product_cancellation' THEN l.line_total ELSE 0 END
        AS inferred_cancellations,
    CASE WHEN l.value_component = 'product_return' THEN l.line_total ELSE 0 END
        AS inferred_returns,
    CASE WHEN l.value_component = 'product_reversal_unlinked' THEN l.line_total ELSE 0 END
        AS unlinked_reversals,
    CASE
        WHEN l.value_component IN (
            'gross_product_sale', 'product_cancellation', 'product_return',
            'product_reversal_unlinked'
        ) THEN l.line_total
        ELSE 0
    END AS net_product_sales,
    CASE WHEN l.value_component = 'non_product_charge' THEN l.line_total ELSE 0 END
        AS non_product_charges,
    CASE WHEN l.value_component = 'accounting_adjustment' THEN l.line_total ELSE 0 END
        AS accounting_adjustments
FROM core.invoice_line AS l
JOIN core.invoice AS i USING (invoice_no);

-- RFM per customer with at least one order, as of the day after the last transaction.
-- Monetary value is net of reversals. Scores run from 1 (lowest fifth) to 5, and equal values always
-- get the same score, because rank() gives ties the same rank. segmentiq.rfm does the same in Python.
CREATE OR REPLACE VIEW analytics.customer_rfm AS
WITH snapshot AS (
    SELECT max(line_at)::date + 1 AS snapshot_date FROM core.invoice_line
),
ordered AS (
    SELECT
        customer_id,
        count(*)                 AS frequency,
        min(ordered_at)::date    AS first_order_date,
        max(ordered_at)::date    AS last_order_date,
        sum(gross_product_sales) AS gross_product_sales
    FROM analytics.product_order
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id
),
net AS (
    SELECT customer_id, sum(net_product_sales) AS monetary
    FROM analytics.line_value
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id
),
metric AS (
    SELECT
        o.customer_id,
        o.first_order_date,
        o.last_order_date,
        s.snapshot_date - o.last_order_date AS recency_days,
        o.frequency,
        n.monetary,
        o.gross_product_sales
    FROM ordered AS o
    JOIN net AS n USING (customer_id)
    CROSS JOIN snapshot AS s
),
scored AS (
    SELECT
        m.*,
        (1 + 5 * (rank() OVER (ORDER BY recency_days DESC) - 1) / count(*) OVER ())::integer
            AS r_score,
        (1 + 5 * (rank() OVER (ORDER BY frequency) - 1) / count(*) OVER ())::integer AS f_score,
        (1 + 5 * (rank() OVER (ORDER BY monetary) - 1) / count(*) OVER ())::integer AS m_score
    FROM metric AS m
)
SELECT
    scored.*,
    CASE
        WHEN frequency = 1 AND r_score >= 4 THEN 'New'
        WHEN frequency = 1 THEN 'One-time'
        WHEN r_score >= 4 AND f_score >= 4 AND m_score >= 4 THEN 'Champions'
        WHEN r_score >= 3 AND f_score >= 4 THEN 'Loyal'
        WHEN f_score >= 4 THEN 'At risk'
        WHEN r_score >= 3 THEN 'Developing'
        ELSE 'Hibernating'
    END AS segment
FROM scored;

-- Monthly acquisition cohorts: customers by the month of their first order, and how many of them
-- ordered again in each later month. Months that the data does not fully cover are left out, both as
-- cohorts and as outcomes. Months without any order are present with zero.
CREATE OR REPLACE VIEW analytics.cohort_retention AS
WITH last_line AS (
    SELECT max(line_at)::date AS day FROM core.invoice_line
),
last_complete AS (
    SELECT (date_trunc('month', day + 1) - interval '1 month')::date AS month FROM last_line
),
active AS (
    SELECT DISTINCT customer_id, date_trunc('month', ordered_at)::date AS month
    FROM analytics.product_order
    WHERE customer_id IS NOT NULL
),
acquired AS (
    SELECT customer_id, min(month) AS cohort_month FROM active GROUP BY customer_id
),
size AS (
    SELECT cohort_month, count(*) AS cohort_size FROM acquired GROUP BY cohort_month
),
activity AS (
    SELECT q.cohort_month, a.month, count(*) AS active_customers
    FROM active AS a
    JOIN acquired AS q USING (customer_id)
    GROUP BY q.cohort_month, a.month
)
SELECT
    s.cohort_month,
    ((extract(year FROM m.month) - extract(year FROM s.cohort_month)) * 12
        + extract(month FROM m.month) - extract(month FROM s.cohort_month))::integer
        AS month_number,
    s.cohort_size,
    coalesce(a.active_customers, 0) AS active_customers,
    round(coalesce(a.active_customers, 0)::numeric / s.cohort_size, 6) AS retention_rate
FROM size AS s
CROSS JOIN last_complete AS c
CROSS JOIN LATERAL (
    SELECT generate_series(s.cohort_month, c.month, interval '1 month')::date AS month
) AS m
LEFT JOIN activity AS a ON a.cohort_month = s.cohort_month AND a.month = m.month;
