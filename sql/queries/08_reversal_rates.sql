-- Cancellation and return rates against gross product sales. The split between cancellations and
-- returns is INFERRED from timing; only the total reflects the source's own cancellation mark.
-- One invoice can hold several kinds of reversal, so invoice counts do not add up to the total.
WITH gross AS (
    SELECT
        count(*)                   AS lines,
        count(DISTINCT invoice_no) AS orders,
        sum(line_total)            AS value
    FROM core.invoice_line
    WHERE value_component = 'gross_product_sale'
)
SELECT
    CASE l.value_component
        WHEN 'product_cancellation' THEN 'cancellation (inferred)'
        WHEN 'product_return' THEN 'return (inferred)'
        WHEN 'product_reversal_unlinked' THEN 'unlinked'
        ELSE 'all reversals'
    END AS reversal,
    count(*)                                               AS lines,
    round(count(*)::numeric / min(g.lines), 4)             AS line_rate,
    count(DISTINCT l.invoice_no)                           AS invoices,
    round(count(DISTINCT l.invoice_no)::numeric / min(g.orders), 4) AS invoices_per_order_rate,
    -sum(l.line_total)                                     AS value,
    round(-sum(l.line_total) / min(g.value), 4)            AS value_rate
FROM core.invoice_line AS l
CROSS JOIN gross AS g
WHERE l.value_component IN ('product_cancellation', 'product_return', 'product_reversal_unlinked')
GROUP BY GROUPING SETS ((l.value_component), ())
ORDER BY grouping(l.value_component), l.value_component;
