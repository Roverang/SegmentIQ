-- The 20 products with the highest net sales. Codes inferred to be non-products are left out.
SELECT
    p.stock_code,
    p.description,
    count(DISTINCT v.invoice_no) FILTER (WHERE v.value_component = 'gross_product_sale')
        AS orders,
    sum(v.quantity) FILTER (WHERE v.value_component = 'gross_product_sale') AS units_sold,
    sum(v.gross_product_sales) AS gross_product_sales,
    sum(v.net_product_sales)   AS net_product_sales,
    round(1 - sum(v.net_product_sales) / nullif(sum(v.gross_product_sales), 0), 4)
        AS reversal_rate
FROM core.product AS p
JOIN analytics.line_value AS v USING (stock_code)
WHERE p.non_product_type IS NULL
GROUP BY p.stock_code
HAVING sum(v.gross_product_sales) > 0
ORDER BY net_product_sales DESC, p.stock_code
LIMIT 20;
