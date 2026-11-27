-- Run these reads after notebooks/analyses.py publishes its model results.
-- The project uses model predictions produced in Python, and recomputes all
-- displayed rates, counts and errors from the order-level results in DuckDB.

-- Complaint themes on written reviews. Labels can overlap.
WITH long_theme AS (
    SELECT o.order_id, o.is_low_rating, o.is_late, o.item_count, t.theme, t.flag
    FROM reporting_orders o
    JOIN ml_review_orders m USING (order_id)
    CROSS JOIN LATERAL (VALUES
        ('late_delivery', m.late_delivery), ('never_arrived', m.never_arrived),
        ('wrong_item', m.wrong_item), ('defective', m.defective),
        ('description_mismatch', m.description_mismatch), ('praise', m.praise)
    ) t(theme, flag)
    WHERE m.has_text=1
)
SELECT c.cohort, theme, sum(flag) AS orders, count(*) AS n, avg(flag) AS rate
FROM long_theme l
CROSS JOIN LATERAL (VALUES ('All written', TRUE),
    ('Low-rated written', l.is_low_rating=1),
    ('On-time single-item low-rated written', l.is_low_rating=1 AND l.is_late=0 AND l.item_count=1)
) c(cohort, included)
WHERE c.included
GROUP BY cohort, theme
ORDER BY cohort, theme;

-- Rating evidence, with a strict text-only rival definition.
SELECT c.cohort, d.definition, d.evidence AS attribution, count(*) AS orders,
       sum(count(*)) OVER (PARTITION BY c.cohort,d.definition) AS n,
       count(*)::DOUBLE / sum(count(*)) OVER (PARTITION BY c.cohort,d.definition) AS share
FROM reporting_orders o
JOIN ml_review_orders m USING (order_id)
CROSS JOIN LATERAL (VALUES ('All low-rated', TRUE), ('Written low-rated', m.has_text=1)) c(cohort, included)
CROSS JOIN LATERAL (VALUES ('Recorded late or text cue', m.attribution),
    ('Text cues only', m.attribution_text_only)) d(definition, evidence)
WHERE o.is_low_rating=1 AND c.included
GROUP BY c.cohort, d.definition, d.evidence
ORDER BY c.cohort, d.definition, d.evidence;

-- Held-out measured precision and recall. Each review may contribute to
-- multiple independently labeled categories.
WITH scores AS (
    SELECT s.theme, p.model, s.truth, p.prediction
    FROM ml_nlp_holdout h
    CROSS JOIN LATERAL (VALUES
        ('late_delivery', h.late_delivery, h.keyword_late_delivery, h.logistic_late_delivery),
        ('never_arrived', h.never_arrived, h.keyword_never_arrived, h.logistic_never_arrived),
        ('wrong_item', h.wrong_item, h.keyword_wrong_item, h.logistic_wrong_item),
        ('defective', h.defective, h.keyword_defective, h.logistic_defective),
        ('description_mismatch', h.description_mismatch, h.keyword_description_mismatch, h.logistic_description_mismatch),
        ('praise', h.praise, h.keyword_praise, h.logistic_praise)
    ) s(theme, truth, keyword, logistic)
    CROSS JOIN LATERAL (VALUES ('Keywords', s.keyword), ('TF-IDF + logistic', s.logistic)) p(model, prediction)
), counts AS (
    SELECT theme, model, count(*) AS test_n, sum(truth) AS positives,
           sum(prediction) AS predicted_n, sum(truth*prediction) AS true_positive
    FROM scores GROUP BY theme, model
)
SELECT *, coalesce(true_positive::DOUBLE / nullif(predicted_n,0),0) AS precision,
       coalesce(true_positive::DOUBLE / nullif(positives,0),0) AS recall,
       coalesce(2*true_positive::DOUBLE / nullif(positives+predicted_n,0),0) AS f1
FROM counts ORDER BY theme, model;

-- Cluster profiles and rule rival. Show both actual late rate and rating rate
-- with their own denominators.
SELECT c.cluster, count(*) AS orders, count(o.is_low_rating) AS rated, sum(o.is_low_rating) AS low,
       avg(o.is_low_rating) AS low_rate, count(o.is_late) AS eligible_delivery,
       sum(o.is_late) AS late, avg(o.is_late) AS late_rate, median(o.days_vs_promise) AS median_days_vs,
       median(o.freight_value::DOUBLE / nullif(o.item_value+o.freight_value,0)) AS median_freight_share,
       avg(o.item_count) AS mean_items, avg(o.seller_count) AS mean_sellers,
       count(*) FILTER (WHERE o.seller_count > 1) AS multiple_sellers
FROM reporting_orders o JOIN ml_cluster_orders c USING(order_id)
GROUP BY c.cluster ORDER BY c.cluster;

-- Forecast backtest on the same dates for both methods plus sensitivity holding
-- out the final origin. Do not carry feature transformations across folds.
SELECT series, count(*) AS days, count(DISTINCT origin) AS origins,
       avg(abs(actual-same_weekday)) AS same_weekday_mae,
       avg(abs(actual-holt_winters)) AS holt_winters_mae,
       avg(abs(actual-same_weekday)) FILTER (WHERE origin < '2018-08-19') AS baseline_without_tail,
       avg(abs(actual-holt_winters)) FILTER (WHERE origin < '2018-08-19') AS model_without_tail
FROM ml_forecast_daily GROUP BY series;

-- Coverage investigation in the right tail. A month dominated by cancellation
-- records with missing item details is not a reliable sales period.
SELECT purchase_month, order_status, count(*) AS orders, count(DISTINCT purchase_date) AS active_days,
       count(*) FILTER (WHERE item_count>0) AS orders_with_items
FROM fact_orders WHERE purchase_month >= DATE '2018-08-01'
GROUP BY 1,2 ORDER BY 1,3 DESC;

-- Daily capacity yield. Rank and unknown outcome are kept at candidate level.
SELECT model, count(*) FILTER (WHERE rank<=50) AS alerts,
       count(*) FILTER (WHERE rank<=50 AND is_late=1) AS true_late,
       count(*) FILTER (WHERE rank<=50 AND is_late IS NULL) AS unresolved_alerts,
       count(DISTINCT purchase_date) AS days,
       true_late::DOUBLE / days AS late_captured_per_day,
       true_late::DOUBLE / alerts AS precision,
       count(*) AS test_orders, count(is_late) AS test_labeled,
       sum(is_late) AS eligible_late
FROM ml_late_predictions
GROUP BY model ORDER BY late_captured_per_day DESC;

-- Drift check for daily queue yield by held-out month.
SELECT date_trunc('month',purchase_date)::DATE AS month, model,
       count(DISTINCT purchase_date) AS days,
       count(*) FILTER (WHERE rank<=50 AND is_late=1)::DOUBLE / days AS late_captured_per_day
FROM ml_late_predictions GROUP BY 1,2 ORDER BY 1,4 DESC;

-- Product complaint cue linkage within low-score, written, on-time,
-- single-item orders. Multiple flags can apply to the same order.
SELECT o.category, count(*) AS written_low_n, sum(m.defective) AS defects,
       sum(m.wrong_item) AS wrong_item, sum(m.description_mismatch) AS description_mismatch,
       count(*) FILTER (WHERE m.defective=1 OR m.wrong_item=1 OR m.description_mismatch=1) AS any_product_cue,
       sum(m.never_arrived) AS nonreceipt_cue
FROM reporting_orders o JOIN ml_review_orders m USING (order_id)
WHERE o.item_count=1 AND o.is_late=0 AND o.is_low_rating=1 AND m.has_text=1
GROUP BY o.category
ORDER BY written_low_n DESC, o.category;
