-- Unique and returning customers over the whole period. Orders without a customer ID are left out.
WITH per_customer AS (
    SELECT
        customer_id,
        count(*)                         AS orders,
        count(DISTINCT ordered_at::date) AS purchase_days
    FROM analytics.product_order
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id
)
SELECT
    count(*)                                  AS unique_customers,
    sum(orders)::bigint                       AS orders,
    count(*) FILTER (WHERE orders > 1)        AS returning_customers,
    round(count(*) FILTER (WHERE orders > 1)::numeric / nullif(count(*), 0), 4)
        AS returning_share,
    count(*) FILTER (WHERE purchase_days > 1) AS customers_with_several_purchase_days
FROM per_customer;
