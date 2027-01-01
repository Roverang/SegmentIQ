# Technical decisions

| Phase | Decision | Reason |
| --- | --- | --- |
| 01 | Keep every source row and classify it, instead of deleting rows | Results can be traced and reconciled, and rules can change without a new import |
| 01 | Match worksheet overlap by record and occurrence | Stacking the sheets would count nine days twice, while plain deduplication would also remove repeated lines inside a sheet |
| 01 | Keep identical lines and flag them | The source cannot show whether they are errors. Removing them changes net sales by less than 0.3% |
| 01 | Infer returns from timing | UCI marks cancellations only. The split is labelled as inferred everywhere |
| 02 | `numeric` for money, and refuse prices with more than three decimals | Exact sums and no silent rounding |
| 02 | Replace all data in one transaction | One static source file makes incremental loading needless, and a failed load changes nothing |
| 02 | Portable PostgreSQL instead of Docker | Much lighter on a computer with little free memory |
| 03 | Score RFM by rank, with equal values sharing a score | Quantile cuts fail or split equal customers arbitrarily, because many customers have one order |
| 03 | Monetary value is net of reversals | Large cancelled orders would otherwise count as spending |
| 03 | Compute RFM in SQL and in Python | Each checks the other, for every customer |
| 04 | Leave out months and windows that are not fully observed | Counting them would make recent cohorts look worse than they are |
| 04 | Leave the first cohort out of averages | The data starts in December 2009, so that cohort mixes new and existing customers |
| 04 | Measure repeat purchases on a later day | Orders split over several invoices on one day are not a return visit |
| 05 | Fix the split, model rule and threshold rule before looking at test results | The test cutoff stays an honest check |
| 05 | Keep logistic regression | The best tree model did not add the 0.01 validation PR-AUC required for the extra complexity |
| 05 | Do not recalibrate after seeing the test gap | It would tune the model on test data. The gap is reported instead |
| 05 | Use a fixed 365-day feature window | Otherwise later cutoffs would have longer histories than earlier ones |
| 06 | Ship import-ready files instead of a Power BI report | Power BI Desktop was not available, so a report could not be built or checked |
| 06 | Export expected measure values from PostgreSQL | Whoever imports the data can confirm the measures |
| 07 | MIT license for the code only | The dataset keeps its own CC BY 4.0 license and credit |
| 08 | Generate the Power BI pages from a script | The pages can be rebuilt and checked against Microsoft's schemas |
| 08 | Leave the semantic model unchanged | It was built and validated by hand. Its gaps are handled in the visuals |
| Extension | Keep data products outside `all` | The existing pipeline and its results stay as they were |
| Extension | Build snapshots from the published views | Each definition exists once, so the two access paths can only differ in time |
| Extension | Refresh all snapshots in one transaction | Consumers never see products from different loads |
| Extension | Compare access by consistency and storage, not speed | Timings on one laptop would not carry over |
| Extension | Describe SAP integration as a proposal | No SAP system was available to test it |
