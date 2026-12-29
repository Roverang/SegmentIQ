# Metric definitions

Rules adopted in the Phase 01 review. Current figures are in the
[data quality report](../reports/data_quality_report.md).

## Sales measures

Every row has one `value_component`. Amounts are `quantity * price` in pounds sterling.

| Measure | Definition |
| --- | --- |
| Gross product sales | `gross_product_sale`: product lines with a positive quantity and price that are not cancelled |
| Cancellations | `product_cancellation`: product lines reversed on the same day as the matching sale |
| Returns | `product_return`: product lines reversed on a later day than the matching sale |
| Unlinked reversals | `product_reversal_unlinked`: cancelled product lines without a matching sale |
| **Net product sales** | Gross product sales plus the three reversal components, which are negative |
| Non-product charges | `non_product_charge`: postage, fees, manual entries, discounts, samples, vouchers and tests, net of their own cancellations. Never part of product sales |
| Accounting adjustments | `accounting_adjustment`: bad debt entries. Never part of product sales |

### What comes from UCI and what is inferred

| Item | Basis |
| --- | --- |
| An invoice is cancelled | UCI: the invoice number starts with `C` |
| Cancellation or return | **Inferred** from timing. UCI does not say whether goods came back |
| Which sale was reversed | **Inferred**: same customer, stock code and price, an earlier or equal time, and at least the same quantity. The latest such sale is used, and one sale can match several reversals |
| A code is not a product, and its type | **Inferred** from the descriptions. UCI does not document these codes |
| Bad debt entries (`A` prefix) | **Inferred** from the description "Adjust bad debt" |

Report the total of the three reversal components when accuracy matters. Use the cancellation and
return split only as an indication. Reversals without a customer ID are always unlinked.

A reversal belongs to the date it was recorded, not to the date of the original sale. Net sales for
a month can therefore include reversals of earlier sales.

## Non-product rows

Non-product rows stay in the processed data, with `is_non_product` and an inferred
`non_product_type`. They do not count towards product sales, orders or churn. The code list is in the
[data dictionary](data_dictionary.md#non-product-codes).

## Identical lines

Identical lines within a worksheet are **kept and flagged** with `is_repeated_line`. The source has
no line number, so nothing shows whether a repeat is an error. The report compares three policies:

| Policy | Rule |
| --- | --- |
| Keep and flag (adopted) | Every line counts |
| Remove adjacent repeats | Drop a line when the row directly above it is identical |
| Remove every repeat | Keep one copy of each identical line in a worksheet |

## Worksheet overlap

Records in both worksheets are counted once. The first worksheet's copy is used, and the second is
flagged `sheet_overlap` and left out of every measure. Records are matched on all source fields and by
occurrence, so a line that is repeated within a sheet is not mistaken for overlap. The report step
stops with an error unless every shared invoice has the same rows, units and value in both sheets.
