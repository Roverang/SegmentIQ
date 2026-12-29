# Data dictionary

`data/processed/transactions.parquet` has one row per source row from both worksheets. For row
counts and quality findings, see the [data quality report](../reports/data_quality_report.md).

## Source fields

Values are unchanged. Identifiers are stored as text, because Excel holds most of them as numbers.

| Column | Workbook name | Type | Null | Description |
| --- | --- | --- | --- | --- |
| `source_sheet` | (worksheet name) | text | no | Worksheet the row came from |
| `source_row` | (row number) | integer | no | Excel row number, where the header is row 1 |
| `invoice` | Invoice | text | no | Six digits. Prefix `C` is a cancellation, `A` a bad debt adjustment |
| `stock_code_raw` | StockCode | text | no | Product or service code as entered |
| `description` | Description | text | yes | Product name. Some rows hold stock notes such as "damaged" |
| `quantity` | Quantity | integer | no | Units on the line. Negative for cancellations and stock corrections |
| `invoice_date` | InvoiceDate | timestamp | no | Date and time of the transaction. No time zone is given |
| `price` | Price | decimal | no | Unit price in pounds sterling |
| `customer_id` | Customer ID | text | yes | Five-digit customer number |
| `country` | Country | text | no | Country of the customer. May be `Unspecified` |

UCI's page describes `InvoiceNo`, `UnitPrice` and `CustomerID`, but the workbook uses the names
above. UCI does not document the `A` prefix. Its meaning comes from the row descriptions
("Adjust bad debt").

## Derived fields

| Column | Type | Definition |
| --- | --- | --- |
| `stock_code` | text | `stock_code_raw`, trimmed and uppercased |
| `description_clean` | text | `description` with repeated and outer spaces removed |
| `line_total` | decimal | `quantity * price`, in pounds sterling |
| `is_sheet_overlap` | boolean | The same record is already in the earlier worksheet, matched on all source fields and by occurrence |
| `is_repeated_line` | boolean | Second or later copy of an identical line within a worksheet, not counting overlap. Flag only |
| `is_cancellation` | boolean | `invoice` starts with `C` |
| `is_accounting_adjustment` | boolean | `invoice` starts with `A` |
| `is_missing_customer` | boolean | `customer_id` is null |
| `non_product_type` | text | **Inferred** type of a non-product code (below). Null for products |
| `is_non_product` | boolean | `non_product_type` is set |
| `record_class` | text | What the row is. Exactly one class per row (below) |
| `value_component` | text | What its value counts as. Exactly one per row (below) |

## Record classes

The first matching rule applies.

| Order | Class | Rule |
| --- | --- | --- |
| 1 | `sheet_overlap` | `is_sheet_overlap` |
| 2 | `accounting_adjustment` | `is_accounting_adjustment` |
| 3 | `cancellation` | `is_cancellation` |
| 4 | `non_product` | `is_non_product` |
| 5 | `non_positive_quantity` | `quantity <= 0` |
| 6 | `non_positive_price` | `price <= 0` |
| 7 | `anonymous_sale` | `is_missing_customer` |
| 8 | `customer_sale` | Everything else |

Customer analysis uses `customer_sale`. Total product sales are `customer_sale` plus
`anonymous_sale`.

## Value components

The first matching rule applies. See the [metric definitions](metric_definitions.md) for how they add
up to gross and net product sales.

| Order | Component | Rule |
| --- | --- | --- |
| 1 | `sheet_overlap` | `is_sheet_overlap`. Left out of every measure |
| 2 | `accounting_adjustment` | `is_accounting_adjustment` |
| 3 | `non_product_charge` | `is_non_product`, including cancelled charges |
| 4 | `product_cancellation` | Cancelled, and the latest matching sale is on the same day |
| 5 | `product_return` | Cancelled, and the latest matching sale is on an earlier day |
| 6 | `product_reversal_unlinked` | Cancelled, without a matching sale |
| 7 | `no_value` | `quantity <= 0` or `price <= 0` |
| 8 | `gross_product_sale` | Everything else |

## Non-product codes

**This classification is inferred. UCI does not provide or document it.** The types were read from the
descriptions in the data, so a code may be misclassified.

| Type | Codes | Description in the data |
| --- | --- | --- |
| `postage` | `POST`, `DOT`, `C2`, `C3` | Postage, Dotcom postage, Carriage. `C3` has no description and is assumed from `C2` |
| `fee` | `BANK CHARGES`, `AMAZONFEE`, `CRUK` | Bank charges, Amazon fee, CRUK commission |
| `manual` | `M`, `ADJUST`, `ADJUST2` | Manual, Adjustment by a named employee. These may include product sales entered by hand |
| `discount` | `D` | Discount |
| `sample` | `S` | Samples |
| `bad_debt` | `B` | Adjust bad debt |
| `voucher` | Starts with `GIFT` | Dotcomgiftshop gift voucher |
| `test` | Starts with `TEST` | Test product |

Other unusual codes, such as `PADS` and `DCGS...`, describe goods and are treated as products.
