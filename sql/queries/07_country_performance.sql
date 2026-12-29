-- Product sales by country. Customers counts only orders with a customer ID, and a customer with
-- orders from two countries counts in both.
SELECT
    country,
    count(DISTINCT invoice_no) FILTER (WHERE value_component = 'gross_product_sale') AS orders,
    count(DISTINCT customer_id) FILTER (WHERE value_component = 'gross_product_sale')
        AS customers,
    sum(gross_product_sales) AS gross_product_sales,
    sum(net_product_sales)   AS net_product_sales,
    round(sum(net_product_sales) / nullif(sum(sum(net_product_sales)) OVER (), 0), 4)
        AS net_sales_share,
    round(1 - sum(net_product_sales) / nullif(sum(gross_product_sales), 0), 4) AS reversal_rate
FROM analytics.line_value
GROUP BY country
ORDER BY net_product_sales DESC, country;
