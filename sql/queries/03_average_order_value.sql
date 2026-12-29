-- Average order value: gross product sales divided by orders. The median is shown because a few
-- very large wholesale orders raise the average.
SELECT
    CASE
        WHEN grouping(customer_id IS NULL) = 1 THEN 'all'
        WHEN customer_id IS NULL THEN 'without customer ID'
        ELSE 'with customer ID'
    END AS segment,
    count(*)                           AS orders,
    sum(gross_product_sales)           AS gross_product_sales,
    round(avg(gross_product_sales), 2) AS average_order_value,
    percentile_disc(0.5) WITHIN GROUP (ORDER BY gross_product_sales) AS median_order_value
FROM analytics.product_order
GROUP BY GROUPING SETS ((customer_id IS NULL), ())
ORDER BY grouping(customer_id IS NULL), segment;
