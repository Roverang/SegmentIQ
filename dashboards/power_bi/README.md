# Power BI dashboard

The report is the Power BI project `SegmentIQ.pbip` in the repository root: the semantic model as text (TMDL) and
four report pages (PBIR). It holds no data.

All four pages have been opened in Power BI Desktop 2.161, and the 15 checks in [validate.dax](validate.dax) passed
there. Slicers and cross-filtering have not been tested by hand.

## Set up a fresh clone

You need Power BI Desktop on Windows, Python and [PostgreSQL](../../docs/database.md).

1. Create the data files. Follow the main [README](../../README.md), then run `segmentiq-data all`. It writes six CSV
   files to `data/processed/powerbi/`.
2. Open `SegmentIQ.pbip` in Power BI Desktop. The visuals are empty at first.
3. Select **Transform data > Edit parameters**. Set `DataFolder` to the full path of that folder, **ending with a
   backslash**, for example `C:\path\to\segmentiq\data\processed\powerbi\`.
4. Select **Apply changes**, or **Refresh**. `fact_sales` has about one million rows.
5. Open **DAX query view**, paste `validate.dax` and run it. Every row must show `OK`.
6. Compare the pages with the [expected values](#step-7-check-the-pages).

### Keep your own path out of commits

Power BI saves `DataFolder` in `SegmentIQ.SemanticModel/definition/expressions.tmdl`. The repository has a placeholder
there. `.gitattributes` names a filter called `datafolder` that restores the placeholder on commit. Git does not copy
filters with a clone, so define it once, in Git Bash:

```bash
git config filter.datafolder.clean \
  "sed -E 's|^(expression DataFolder = )\"[^\"]*\"|\1\"C:\\\\path\\\\to\\\\segmentiq\\\\data\\\\processed\\\\powerbi\\\\\"|'"
```

Without the filter, do not commit your change to that file.

## Rebuild the pages

The pages and theme come from `scripts/power_bi_report.py`:

```bash
python scripts/power_bi_report.py build   # replaces the generated pages, including edits made in Desktop
python scripts/power_bi_report.py check   # Microsoft schemas, field names and layout
```

### Differences from the manual guide below

The generated report leaves the model unchanged, so it works around three gaps in it:

- Months use `month_start`, because `month` has no sort column. The date slicer uses `date`.
- Page 4 has a recency by frequency matrix instead of probability bins, because the model has no bin column.
- Sterling formats are set in the visuals, because `monetary` is formatted in rupees in the model.

The country chart leaves out the United Kingdom, which would hide all other countries. Page 2 and page 4 only show
the seven RFM segments. The retention matrix shows months 1 to 12.

# Build the dashboard by hand

The rest of this guide builds a similar report from the exported files. The data has been checked: unique keys, no
unmatched keys, and the same totals as PostgreSQL.

You need Power BI Desktop and these files:

| File | Use |
| --- | --- |
| `data/processed/powerbi/*.csv` (six files) | Data. Already exported on the computer that ran the pipeline. Otherwise run `segmentiq-data export` |
| [import.pq](import.pq) | Import queries |
| [measures.dax](measures.dax) | Measures |
| [validate.dax](validate.dax) | Checks the model against [expected_values.json](expected_values.json) |

## Step 1. Settings

Open a blank report. In **File > Options and settings > Options > Current file > Data load**, turn off:

- **Auto date/time**
- **Autodetect new relationships after data is loaded**, and importing relationships from data sources

## Step 2. Import the tables

1. Select **Transform data**. Then select **Manage parameters > New parameter**: name `DataFolder`, type Text, value
   the full folder path **ending with a backslash**, for example `C:\path\to\segmentiq\data\processed\powerbi\`.
2. For each table below, select **New source > Blank query > Advanced editor**. Replace everything with the matching
   section of `import.pq`, from `let` to its last line. Rename the query to exactly the table name.

| Order | Table | Rows |
| --- | --- | --- |
| 1 | `dim_date` | 761 |
| 2 | `dim_product` | 5,131 |
| 3 | `dim_country` | 43 |
| 4 | `dim_customer` | 5,943 |
| 5 | `fact_cohort` | 300 |
| 6 | `fact_sales` | 1,015,517 |

3. Select **Close & apply**. `fact_sales` is 74 MB, so close other large programs first.

Do not use **Get data > Text/CSV**. It guesses the types, and can turn codes such as customer IDs into numbers.

## Step 3. Relationships

In **Model view**, delete any relationship that Power BI created. Then create these four, each **one to many (1:\*)**,
cross-filter direction **Single**, active:

| One side | Many side |
| --- | --- |
| `dim_date[date]` | `fact_sales[date]` |
| `dim_product[stock_code]` | `fact_sales[stock_code]` |
| `dim_country[country]` | `fact_sales[country]` |
| `dim_customer[customer_id]` | `fact_sales[customer_id]` |

Leave `fact_cohort` unconnected. Then:

- Select `dim_date` > **Mark as date table** > `date`.
- Select `dim_date[month]` > **Sort by column** > `month_key`.
- Set **Summarization** to **Don't summarize** for `dim_date[month_key]` and `fact_cohort[month_number]`.
- Format `fact_cohort[cohort_month]` as `mmm yyyy`.

## Step 4. Measures

Select `fact_sales`, then **New measure**, and paste one measure at a time from `measures.dax`, in file order. Later
measures use earlier ones.

| Format | Measures |
| --- | --- |
| Currency £, 0 decimals | Gross Product Sales, Net Product Sales, Cancellations (inferred), Returns (inferred), Unlinked Reversals, All Reversals, Non-product Charges, Past Net Sales of Flagged Customers |
| Currency £, 2 decimals | Average Order Value |
| Percentage, 1 decimal | Reversal Rate, Returning Customer Share, Net Sales Change vs Previous Month, Retention Rate, Average Churn Probability |
| Whole number | Orders, Customers, Returning Customers, Scored Customers, Flagged Customers |

## Step 5. Validate before building pages

Open **DAX query view**, paste `validate.dax` and select **Run**. All 15 rows must show `OK`. The expected values are
those in `expected_values.json`, which come from PostgreSQL.

| Problem | Likely cause |
| --- | --- |
| A row count differs | Wrong file or an incomplete load. Refresh that table |
| All sales measures differ | `amount` is not a fixed decimal number, or a filter is active in the query |
| One measure differs | Compare its text with `measures.dax` |
| Totals match but every month or segment shows the same value | A relationship from step 3 is missing |

## Step 6. Build the pages

**Page 1: Revenue**

| Visual | Fields |
| --- | --- |
| 3 slicers, top row | `dim_date[month]`, `dim_country[country]`, `dim_customer[segment]` |
| 5 cards | Net Product Sales, Gross Product Sales, Orders, Average Order Value, Reversal Rate |
| Line chart | X: `dim_date[month]`. Y: Net Product Sales. Visual filter: `dim_date[is_complete_month]` is True. Sort by month, ascending |
| Bar chart | Y: `dim_country[country]`. X: Net Product Sales. Visual filter: Top 10 by Net Product Sales |
| Table | `dim_product[stock_code]`, `dim_product[description]`, Orders, Net Product Sales, Reversal Rate. Visual filters: `inferred_type` is `product`, and Top 20 `stock_code` by Net Product Sales |

**Page 2: Segments**

| Visual | Fields |
| --- | --- |
| 3 slicers | Same as page 1 |
| 2 cards | Customers, Returning Customer Share |
| Bar chart | Y: `dim_customer[segment]`. X: Customers |
| Bar chart | Y: `dim_customer[segment]`. X: Net Product Sales |
| Table | `dim_customer[segment]`, Customers, Orders, Average Order Value, Net Product Sales |

**Page 3: Retention**

| Visual | Fields |
| --- | --- |
| Matrix | Rows: `fact_cohort[cohort_month]`. Columns: `fact_cohort[month_number]`. Values: Retention Rate. Visual filter: `month_number` is greater than 0. Turn off totals. Cell background: color scale, white to dark blue |
| Line chart | X: `fact_cohort[month_number]`. Y: Retention Rate. Visual filters: `month_number` is greater than 0, and `cohort_month` is after 1 December 2009 |

**Page 4: Churn risk**

First select `dim_customer[churn_probability]` > **New group**, type Bin, bin size 0.1.

| Visual | Fields |
| --- | --- |
| 3 cards | Scored Customers, Flagged Customers, Past Net Sales of Flagged Customers |
| Column chart | X: `churn_probability (bins)`. Y: Scored Customers. Visual filter: the bin is not blank |
| Bar chart | Y: `dim_customer[segment]`. X: Flagged Customers |
| Table | `customer_id`, `segment`, `recency_days`, `monetary`, `churn_probability`, all set to **Don't summarize**. Visual filter: `is_flagged` is True. Sort by `monetary`, descending |

Add these notes as text boxes:

- Pages 1 and 2: "The split between cancellations and returns is inferred from timing."
- Pages 2 and 4: "Segments and scores are as of 10 December 2011 and do not change with the month."
- Page 4: "Scores rank customers by risk of 90 days without a purchase. They overstated churn on test data, so do not
  read them as exact probabilities."
- Every page: "Data: Chen, D. (2012), Online Retail II, UCI Machine Learning Repository, CC BY 4.0. Adapted."

## Step 7. Check the pages

Clear all slicers and compare. These values were calculated from the exported files.

| Page | Check | Expected |
| --- | --- | --- |
| 1 | Reversal Rate | 3.7% |
| 1 | Net Product Sales, Nov 2011 | £1,432,735 |
| 1 | Net Product Sales, country slicer set to United Kingdom | £16,221,081 |
| 2 | Returning Customer Share | 72.4% |
| 2 | Champions | 1,249 customers, £11,255,578 |
| 2 | At risk | 289 customers, £920,520 |
| 3 | Line chart at months 1, 6 and 12 | 21.0%, 18.4%, 18.4% |
| 4 | Scored and Flagged Customers | 4,261 and 2,382 |
| 4 | Past Net Sales of Flagged Customers | £2,519,046 |

Two segment labels are not RFM segments: `No customer ID` holds sales without an ID (£2,569,367), and
`No product order` has 90 customers who never placed a product order.

Save the report as `dashboards/power_bi/segmentiq.pbix`. The file contains the imported data, so Git ignores it. To
show the dashboard in the repository, export it as PDF or add screenshots.
