# Results, insights and limitations

All figures come from the generated reports in `reports/`. Money is in pounds sterling.

## Measured results

| Area | Result |
| --- | --- |
| Data | 1,067,371 source rows, 22,523 of them duplicated between the worksheets |
| Sales | £19.70M gross and £18.98M net product sales, December 2009 to 9 December 2011 |
| Orders | 39,516 orders, average £498.56, median £301.80 |
| Customers | 5,852 with an ID and an order. 72.4% ordered more than once |
| Segments | Champions are 21.3% of customers and 68.6% of identified net sales |
| Retention | 40.9% of new customers buy again within 90 days, 69.7% within a year |
| Churn model | Test PR-AUC 0.738 and ROC-AUC 0.771, against 0.679 and 0.708 for a recency rule |
| Churn threshold | Test precision 66.2% and recall 83.8% |

## Business insights

1. **Protect the best customers first.** About a fifth of customers bring in over two thirds of identified net
   sales. Losing a few matters more than losing many small ones.
2. **Win back At risk customers.** 289 customers used to order often but have stopped. They account for
   £920,520 of past net sales, which makes a short personal contact list realistic.
3. **Push for the second order early.** 59.1% of new customers do not return within 90 days, and 27.6% of all
   customers have one order.
4. **Plan around the season.** November is the strongest month in both years, and churn was lower in autumn 2011. Compare
   months with the same month of the previous year.
5. **Capture customer IDs.** 13.1% of gross product sales have no customer ID and cannot be used for retention work.

These are patterns, not proof of cause. Test any campaign against a control group.

## Limitations

- **One company, two years, 2009 to 2011.** Many customers are wholesalers. Do not generalize to other shops.
- **Inferred labels.** UCI does not document non-product codes and does not separate returns from cancellations.
- **Churn is a proxy.** 90 days without a purchase does not prove a customer is lost.
- **The churn model overpredicts in autumn:** 67.6% predicted against 50.5% observed. Precision fell from 80.0% on
  validation data to 66.2% on test data. Use it to rank customers, and recalibrate before using probabilities.
- **One test period.** Performance in other seasons is unknown, and the 180-day results are a sensitivity check only.
- **History starts in December 2009**, so earlier purchases are unknown and some "new" customers are not new.
- **The Power BI pages are generated from a script.** They were opened and checked in Desktop, but slicers and
  cross-filtering have not been tested by hand.
