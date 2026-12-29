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
