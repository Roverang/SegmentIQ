# Power BI setup

**No Power BI report file is included.** Power BI Desktop was not installed where this project was built, so
the queries, measures and layouts here have not been run in Power BI. The data export has been checked:
unique keys, no unmatched keys, and totals equal to PostgreSQL.

## 1. Export the data

```bash
segmentiq-data export
```

This writes six CSV files to `data/processed/powerbi/`, which Git ignores.

## 2. Import

1. In Power BI Desktop, open **Transform data** and create a text parameter `DataFolder` with the full path of
   that folder, ending with a backslash.
2. Add one blank query per section of [import.pq](import.pq) and give it the name in the comment.
3. Close and apply. In the model view, mark `dim_date` as a date table on `date`, and turn off
   **Auto date/time**.

## 3. Relationships

All are one-to-many with a single filter direction, from the dimension to the fact table.

| From | To |
| --- | --- |
| `dim_date[date]` | `fact_sales[date]` |
| `dim_customer[customer_id]` | `fact_sales[customer_id]` |
| `dim_product[stock_code]` | `fact_sales[stock_code]` |
| `dim_country[country]` | `fact_sales[country]` |

`fact_cohort` has no relationships. Sort `dim_date[month]` by `month_key`.

`fact_sales` has one row per invoice, product, day and value component. Sales without a customer ID use the
customer `Unknown`. Segments and churn scores in `dim_customer` are as of 2011-12-10 and do not change with the
date filter.

## 4. Measures

Create the measures in [measures.dax](measures.dax). Without filters they must show the values in
[expected_values.json](expected_values.json), which come from PostgreSQL. Check them before building pages.

## 5. Pages

Put slicers for month, country and segment in one row at the top of pages 1 and 2.

| Page | Top row (cards) | Main visuals |
| --- | --- | --- |
| 1. Revenue | Net Product Sales, Gross Product Sales, Orders, Average Order Value, Reversal Rate | Line: Net Product Sales by month, filtered to `is_complete_month`. Bar: Net Product Sales by country, top 10. Table: top 20 products (`inferred_type` = product) with Orders, Net Product Sales, Reversal Rate |
| 2. Segments | Customers, Returning Customer Share | Bar: number of customers by `segment`. Bar: Net Product Sales by `segment`. Table: segment with Customers, Orders, Average Order Value |
| 3. Retention | none | Matrix: `cohort_month` by `month_number` with Retention Rate, `month_number` above 0, one-color background scale. Line: Retention Rate by `month_number`, without cohort 2009-12 |
| 4. Churn risk | Scored Customers, Flagged Customers, Past Net Sales of Flagged Customers | Column: Scored Customers by `churn_probability` in bins of 0.1. Bar: Flagged Customers by `segment`. Table: flagged customers sorted by `monetary` |

Notes to show on the pages:

- Pages 1 and 2: "The split between cancellations and returns is inferred from timing."
- Page 4: "Scores rank customers by risk of 90 days without a purchase. They overstated churn on test data, so do
  not read them as exact probabilities."

With PostgreSQL running, you can also connect Power BI to it directly. The queries behind each table are in
`src/segmentiq/bi.py`.
