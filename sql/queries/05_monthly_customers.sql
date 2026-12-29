-- Customers active in each month. Returning means their first order in the data was in an earlier
-- month. The data has no history before December 2009, so early months overstate new customers.
WITH active AS (
    SELECT DISTINCT
        customer_id,
        date_trunc('month', ordered_at)::date AS month
    FROM analytics.product_order
    WHERE customer_id IS NOT NULL
),
first_month AS (
    SELECT customer_id, min(month) AS month
    FROM active
    GROUP BY customer_id
)
SELECT
    a.month,
    count(*)                                 AS active_customers,
    count(*) FILTER (WHERE a.month = f.month) AS new_customers,
    count(*) FILTER (WHERE a.month > f.month) AS returning_customers,
    round(count(*) FILTER (WHERE a.month > f.month)::numeric / count(*), 4) AS returning_share
FROM active AS a
JOIN first_month AS f USING (customer_id)
GROUP BY a.month
ORDER BY a.month;
