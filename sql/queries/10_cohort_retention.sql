-- Average retention by months since the first order, over all cohorts observed that long.
-- The December 2009 cohort is left out: the data starts then, so it mixes new and older customers.
SELECT
    month_number,
    count(*)              AS cohorts,
    sum(cohort_size)      AS customers,
    sum(active_customers) AS active_customers,
    round(sum(active_customers)::numeric / sum(cohort_size), 4) AS retention_rate
FROM analytics.cohort_retention
WHERE cohort_month > (SELECT min(cohort_month) FROM analytics.cohort_retention)
GROUP BY month_number
ORDER BY month_number;
