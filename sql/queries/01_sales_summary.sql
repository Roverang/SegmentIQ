-- Gross and net product sales, with and without a customer ID.
-- Non-product charges and accounting adjustments are shown but are never part of product sales.
SELECT
    CASE
        WHEN grouping(customer_id IS NULL) = 1 THEN 'all'
        WHEN customer_id IS NULL THEN 'without customer ID'
        ELSE 'with customer ID'
    END AS segment,
    sum(gross_product_sales)    AS gross_product_sales,
    sum(inferred_cancellations) AS inferred_cancellations,
    sum(inferred_returns)       AS inferred_returns,
    sum(unlinked_reversals)     AS unlinked_reversals,
    sum(net_product_sales)      AS net_product_sales,
    sum(non_product_charges)    AS non_product_charges,
    sum(accounting_adjustments) AS accounting_adjustments
FROM analytics.line_value
GROUP BY GROUPING SETS ((customer_id IS NULL), ())
ORDER BY grouping(customer_id IS NULL), segment;
