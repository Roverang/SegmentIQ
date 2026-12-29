# Churn definition

Customers have no contract, so the data never shows churn directly. Churn here is a proxy: **no
purchase within a fixed number of days**. It means inactivity and does not prove that a customer is
lost.

| Setting | Value |
| --- | --- |
| Primary proxy | 90 days without a purchase |
| Sensitivity analysis | 180 days without a purchase |
| Purchase | An invoice with at least one `customer_sale` row |
| Customers covered | Those with a customer ID and a purchase in the observation window |

Fees, cancellations and free items are not purchases. An order that was later cancelled still counts,
because the customer was active.

## Windows

```text
   observation window (365 days)       prediction window (90 or 180 days)
[------------------------------------)[------------------------------------)
cutoff - 365 days                  cutoff                     cutoff + horizon
```

- **Observation window**, `[cutoff - 365 days, cutoff)`: decides which customers are labelled. All
  features must come from data before the cutoff.
- **Prediction window**, `[cutoff, cutoff + horizon)`: used for the label only.
- A purchase at the exact cutoff belongs to the prediction window. A purchase at the exact end of the
  prediction window is outside it.

`segmentiq.profiling.churn_labels` implements these rules.

## Censoring

- **Right censoring:** the data ends on 2011-12-09. If the prediction window runs past the end, a
  customer without a purchase may still have bought later, so no label can be given.
  `churn_labels` raises an error in that case. The last usable cutoff is 2011-09-10 for 90 days and
  2011-06-12 for 180 days.
- **Customers near the end:** do not count recently active customers as retained, or as churned, from
  the full data. Their outcome is unknown.
- **Left censoring:** the data starts on 2009-12-01, so the first cutoff with a full observation window
  is 2010-12-01. A customer's first purchase in the data may not be their first ever, so customer age
  is a minimum.
- **Purchase intervals:** only completed intervals are visible, so interval statistics understate
  typical gaps.

## Preventing leakage of future data

1. Filter transactions to `invoice_date < cutoff` **before** computing any feature.
2. Net a cancellation or return only if it was recorded before the cutoff. A later reversal of an
   earlier sale is future information.
3. Do not use full-data figures as features. That includes the RFM values, quantiles and cohort tables
   in the report, because they use the whole period.
4. Fit scaling, binning, imputation, encoding and feature selection on training data only.
5. Split by time, never at random. Each split's prediction window must end on or before the next
   split's cutoff.
6. Choose features, thresholds and settings on the validation split. Use the test split once.
7. The same customer can appear at several cutoffs. Treat those rows as related when estimating
   uncertainty.

### Splits that satisfy these rules

| Split | Cutoff | 90-day window ends |
| --- | --- | --- |
| Train | 2010-12-01 and 2011-03-01 | 2011-03-01 and 2011-05-30 |
| Validation | 2011-06-01 | 2011-08-30 |
| Test | 2011-09-01 | 2011-11-30 |

For 180 days, only two windows fit without overlap: 2010-12-01 (ends 2011-05-30) and 2011-06-01 (ends
2011-11-28). That allows training and testing but no separate validation period, which is one reason
180 days is a sensitivity check. The splits also fall in different seasons, so differences between them
partly reflect the time of year.

**180-day results are a sensitivity analysis only.** They show how conclusions change with a longer
window. Do not use them to choose a model, and do not describe them as independently validated.
