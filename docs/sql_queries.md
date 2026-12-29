# SQL queries and KPIs

The queries are in `sql/queries/`. Results are in the
[SQL analytics report](../reports/sql_analytics_report.md). The sales measures are defined in the
[metric definitions](metric_definitions.md).

| Query | KPI | Definition |
| --- | --- | --- |
| `01_sales_summary` | Gross product sales | Product lines sold at a positive price |
| | Net product sales | Gross plus cancellations, returns and unlinked reversals, which are negative |
| `02_monthly_revenue` | Monthly sales | By the month a line was recorded. Reversals are shown as positive amounts |
| | Month and year change | Change in net sales. `n/a` unless both months are complete |
| `03_average_order_value` | Average order value | Gross product sales / orders |
| | Median order value | The middle order. Less affected by very large orders |
| `04_customer_summary` | Unique customers | Customers with at least one order |
| | Returning customers | Customers with more than one order |
| `05_monthly_customers` | New customers | First order in the data is in this month |
| | Returning customers | First order in the data is in an earlier month |
| `06_product_performance` | Product sales | Top 20 products by net sales |
| `07_country_performance` | Country sales | All countries by net sales |
| `08_reversal_rates` | Value rate | Reversed value / gross product sales |
| | Line rate | Reversed lines / product sale lines |
| | Invoices per order rate | Invoices with a reversal / orders |
| `09_rfm_segments` | RFM segments | Rules in the [segmentation report](../reports/rfm_segmentation_report.md) |
| `10_cohort_retention` | Retention | Customers of a cohort who ordered in a month / cohort size. Only complete months |

An **order** is an invoice with at least one product sale line. Fees, cancellations and free items do
not make an order.

## Reading the results

- **Cancellation and return rates are inferred**, not confirmed. UCI marks a cancelled invoice but does
  not say whether goods came back. Same-day reversals count as cancellations and later ones as returns.
  The rate for all reversals does not depend on that split.
- **Two reversals dominate cancellations by value.** Invoices `C581484` (£168,469.60) and `C541433`
  (£77,183.60) are 70.9% of the inferred cancellation value. They also distort January and December
  2011.
- **Average order value is before reversals**, so it includes orders that were later cancelled.
- **Orders without a customer ID** count towards sales, order value, products and countries. They are
  left out of every customer measure. They may combine many buyers, so their average is not comparable.
- **Returning customers are a minimum.** The data has no history before December 2009, so early months
  overstate new customers.
- **December 2011 is incomplete.** The data ends on 9 December.
- **Reversals are dated when recorded**, so a small country or month can have reversals above its sales.
- **Country** comes from the invoice. The rows for small countries rest on very few orders.
