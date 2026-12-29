-- Size and value of each RFM segment. Recency is in days, monetary value is net of reversals.
SELECT
    segment,
    count(*)                                                    AS customers,
    round(count(*)::numeric / sum(count(*)) OVER (), 4)         AS customer_share,
    percentile_disc(0.5) WITHIN GROUP (ORDER BY recency_days)   AS median_recency_days,
    percentile_disc(0.5) WITHIN GROUP (ORDER BY frequency)      AS median_orders,
    percentile_disc(0.5) WITHIN GROUP (ORDER BY monetary)       AS median_net_sales,
    sum(monetary)                                               AS net_product_sales,
    round(sum(monetary) / sum(sum(monetary)) OVER (), 4)        AS net_sales_share
FROM analytics.customer_rfm
GROUP BY segment
ORDER BY net_product_sales DESC;
