-- Monthly product sales, with change against the previous month and the same month last year.
-- A reversal counts in the month it was recorded. Changes are NULL when a month is incomplete.
WITH bounds AS (
    SELECT max(line_at) AS last_line_at FROM core.invoice_line
),
monthly AS (
    SELECT
        date_trunc('month', line_at)::date AS month,
        sum(gross_product_sales)           AS gross_product_sales,
        sum(gross_product_sales) - sum(net_product_sales) AS reversals,
        sum(net_product_sales)             AS net_product_sales
    FROM analytics.line_value
    GROUP BY 1
),
flagged AS (
    SELECT
        m.*,
        (m.month + interval '1 month' - interval '1 day')::date <= b.last_line_at::date
            AS is_complete
    FROM monthly AS m
    CROSS JOIN bounds AS b
)
SELECT
    this.month,
    this.gross_product_sales,
    this.reversals,
    this.net_product_sales,
    round(this.net_product_sales / nullif(previous.net_product_sales, 0) - 1, 4)
        AS month_change_rate,
    round(this.net_product_sales / nullif(last_year.net_product_sales, 0) - 1, 4)
        AS year_change_rate,
    this.is_complete
FROM flagged AS this
LEFT JOIN flagged AS previous
    ON previous.month = (this.month - interval '1 month')::date
    AND this.is_complete AND previous.is_complete
LEFT JOIN flagged AS last_year
    ON last_year.month = (this.month - interval '1 year')::date
    AND this.is_complete AND last_year.is_complete
ORDER BY this.month;
