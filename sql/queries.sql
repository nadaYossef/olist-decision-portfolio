-- DuckDB. Run with notebooks/run_sql.py, which loads the typed CSV source tables in raw.
-- Preserve order grain and explicit denominators at every step.

CREATE OR REPLACE TABLE dim_customer AS
SELECT customer_id, customer_unique_id, customer_zip_code_prefix, customer_city, customer_state
FROM raw.customers;

CREATE OR REPLACE TABLE dim_seller AS
SELECT seller_id, seller_zip_code_prefix, seller_city, seller_state
FROM raw.sellers;

CREATE OR REPLACE TABLE dim_product AS
SELECT p.product_id, p.product_category_name,
       coalesce(t.product_category_name_english, p.product_category_name, 'Unknown') AS category,
       p.product_name_lenght AS product_name_length, p.product_description_lenght AS product_description_length,
       p.product_photos_qty, p.product_weight_g, p.product_length_cm, p.product_height_cm, p.product_width_cm
FROM raw.products p
LEFT JOIN raw.category_translation t USING (product_category_name);

CREATE OR REPLACE TABLE dim_date AS
SELECT day::DATE AS calendar_date, year(day)::INTEGER AS calendar_year,
       month(day)::INTEGER AS calendar_month, date_trunc('month', day)::DATE AS purchase_month,
       isodow(day)::INTEGER AS iso_weekday,
       day >= DATE '2017-01-01' AND day < DATE '2018-09-01' AS in_reporting_window
FROM generate_series(DATE '2016-09-01', DATE '2018-10-31', INTERVAL '1 day') AS series(day);

CREATE OR REPLACE TABLE fact_order_items AS
SELECT i.order_id, i.order_item_id, i.product_id, i.seller_id, i.shipping_limit_date, i.price, i.freight_value
FROM raw.order_items i;

CREATE OR REPLACE VIEW order_items_enriched AS
SELECT i.*, p.category
FROM fact_order_items i
LEFT JOIN dim_product p USING (product_id);

CREATE OR REPLACE TABLE item_rollup AS
SELECT order_id, count(*) AS item_count, count(DISTINCT seller_id) AS seller_count,
       CASE WHEN count(DISTINCT seller_id) = 1 THEN min(seller_id) END AS seller_id,
       CASE WHEN count(*) = 1 THEN min(product_id) END AS product_id,
       CASE WHEN count(DISTINCT coalesce(category, 'Unknown')) = 1 THEN min(coalesce(category, 'Unknown'))
            ELSE 'Multiple categories' END AS category,
       sum(price) AS item_value, sum(freight_value) AS freight_value
FROM order_items_enriched
GROUP BY order_id;

CREATE OR REPLACE TABLE payment_rollup AS
SELECT order_id, count(*) AS payment_count, sum(payment_value) AS payment_value
FROM raw.order_payments
GROUP BY order_id;

CREATE OR REPLACE TABLE review_rollup AS
SELECT order_id, review_id, review_score, review_comment_title, review_comment_message,
       review_creation_date, review_answer_timestamp AS review_answer_ts,
       count(*) OVER (PARTITION BY order_id) AS scored_reviews_per_order
FROM raw.order_reviews
WHERE review_score BETWEEN 1 AND 5
QUALIFY row_number() OVER (
    PARTITION BY order_id
    ORDER BY review_answer_timestamp NULLS LAST, review_creation_date NULLS LAST,
             review_id, review_score, review_comment_title NULLS LAST, review_comment_message NULLS LAST
) = 1;

CREATE OR REPLACE VIEW joined_order_customers AS
SELECT o.order_id, o.customer_id, c.customer_unique_id, c.customer_state,
       o.order_status, o.order_purchase_timestamp AS purchase_ts,
       o.order_approved_at AS approval_ts, o.order_delivered_carrier_date AS handoff_ts,
       o.order_delivered_customer_date AS delivery_ts, o.order_estimated_delivery_date::DATE AS promised_date
FROM raw.orders o
LEFT JOIN dim_customer c USING (customer_id);

CREATE OR REPLACE VIEW joined_order_items AS
SELECT o.*, coalesce(i.item_count, 0) AS item_count, coalesce(i.seller_count, 0) AS seller_count,
       i.seller_id, i.product_id, coalesce(i.category, 'Unknown') AS category,
       coalesce(i.item_value, 0) AS item_value, coalesce(i.freight_value, 0) AS freight_value
FROM joined_order_customers o
LEFT JOIN item_rollup i USING (order_id);

CREATE OR REPLACE VIEW joined_order_payments AS
SELECT o.*, p.payment_count, p.payment_value
FROM joined_order_items o
LEFT JOIN payment_rollup p USING (order_id);

CREATE OR REPLACE VIEW joined_order_reviews AS
SELECT o.*, r.review_id, r.review_score, r.review_comment_title, r.review_comment_message,
       r.review_creation_date, r.review_answer_ts, r.scored_reviews_per_order
FROM joined_order_payments o
LEFT JOIN review_rollup r USING (order_id);

CREATE OR REPLACE TABLE fact_orders AS
WITH base AS (
    SELECT o.*, s.seller_state,
           CASE WHEN o.seller_count = 1 AND s.seller_state IS NOT NULL AND o.customer_state IS NOT NULL
                THEN s.seller_state || ' → ' || o.customer_state END AS lane,
           o.purchase_ts::DATE AS purchase_date,
           date_trunc('month', o.purchase_ts)::DATE AS purchase_month,
           o.order_status = 'delivered' AS is_delivered
    FROM joined_order_reviews o
    LEFT JOIN dim_seller s USING (seller_id)
), dates AS (
    SELECT base.*,
           d.in_reporting_window,
           is_delivered AND delivery_ts >= purchase_ts AS valid_delivery,
           promised_date >= purchase_date AS valid_promise
    FROM base
    LEFT JOIN dim_date d ON d.calendar_date = base.purchase_date
)
SELECT dates.* EXCLUDE (valid_delivery, valid_promise),
       CASE WHEN is_delivered AND approval_ts >= purchase_ts
            THEN epoch(approval_ts - purchase_ts) / 86400.0 END AS approval_days,
       CASE WHEN is_delivered AND handoff_ts >= approval_ts
            THEN epoch(handoff_ts - approval_ts) / 86400.0 END AS handoff_days,
       CASE WHEN is_delivered AND delivery_ts >= handoff_ts
            THEN epoch(delivery_ts - handoff_ts) / 86400.0 END AS transit_days,
       CASE WHEN valid_delivery THEN epoch(delivery_ts - purchase_ts) / 86400.0 END AS actual_days,
       CASE WHEN valid_promise THEN date_diff('day', purchase_date, promised_date) END AS promised_days,
       CASE WHEN valid_delivery AND valid_promise THEN date_diff('day', promised_date, delivery_ts::DATE) END AS days_vs_promise,
       CASE WHEN valid_delivery AND valid_promise THEN (delivery_ts::DATE > promised_date)::INTEGER END AS is_late,
       CASE WHEN review_score IS NOT NULL THEN (review_score <= 2)::INTEGER END AS is_low_rating,
       regexp_matches(coalesce(review_comment_title, ''), '[^[:space:]\p{Z}]')
           OR regexp_matches(coalesce(review_comment_message, ''), '[^[:space:]\p{Z}]') AS has_review_text
FROM dates;

CREATE OR REPLACE VIEW reporting_orders AS
SELECT * FROM fact_orders WHERE in_reporting_window;

-- Every join is reconciled before analytics are exported.
CREATE OR REPLACE TABLE join_audit AS
SELECT '01 Orders source' AS stage, count(*) AS rows, count(DISTINCT order_id) AS distinct_orders FROM raw.orders
UNION ALL SELECT '02 + customer', count(*), count(DISTINCT order_id) FROM joined_order_customers
UNION ALL SELECT '03 + item rollup', count(*), count(DISTINCT order_id) FROM joined_order_items
UNION ALL SELECT '04 + payment rollup', count(*), count(DISTINCT order_id) FROM joined_order_payments
UNION ALL SELECT '05 + canonical review', count(*), count(DISTINCT order_id) FROM joined_order_reviews
UNION ALL SELECT '06 + seller and calendar', count(*), count(DISTINCT order_id) FROM fact_orders
UNION ALL SELECT '07 Reporting purchase window', count(*), count(DISTINCT order_id) FROM reporting_orders;

CREATE OR REPLACE TABLE join_inflation_example AS
SELECT i.order_id, i.item_count, p.payment_count,
       i.item_count * p.payment_count AS naive_join_rows
FROM item_rollup i
JOIN payment_rollup p USING (order_id)
WHERE i.item_count = 2 AND p.payment_count = 2
ORDER BY i.order_id
LIMIT 1;

CREATE OR REPLACE TABLE null_join_keys AS
SELECT 'order items → orders' AS link, count(*) AS orphan_rows
FROM raw.order_items i ANTI JOIN raw.orders o USING (order_id)
UNION ALL SELECT 'payments → orders', count(*) FROM raw.order_payments p ANTI JOIN raw.orders o USING (order_id)
UNION ALL SELECT 'reviews → orders', count(*) FROM raw.order_reviews r ANTI JOIN raw.orders o USING (order_id)
UNION ALL SELECT 'orders → customers', count(*) FROM raw.orders o ANTI JOIN dim_customer c USING (customer_id)
UNION ALL SELECT 'items → product', count(*) FROM fact_order_items i ANTI JOIN dim_product p USING (product_id)
UNION ALL SELECT 'items → seller', count(*) FROM fact_order_items i ANTI JOIN dim_seller s USING (seller_id)
UNION ALL SELECT 'orders → date', count(*) FROM raw.orders o ANTI JOIN dim_date d ON d.calendar_date = o.order_purchase_timestamp::DATE;

CREATE OR REPLACE TABLE order_gap_audit AS
SELECT count(*) FILTER (WHERE approval_ts < purchase_ts) AS approval_before_purchase,
       count(*) FILTER (WHERE handoff_ts < approval_ts) AS handoff_before_approval,
       count(*) FILTER (WHERE delivery_ts < handoff_ts) AS delivery_before_handoff,
       count(*) FILTER (WHERE delivery_ts < purchase_ts) AS delivery_before_purchase,
       count(*) FILTER (WHERE delivery_ts IS NULL AND is_delivered) AS delivered_missing_delivery,
       count(*) FILTER (WHERE promised_date < purchase_date) AS estimate_before_purchase,
       count(*) FILTER (WHERE is_late IS NULL AND is_delivered) AS delivered_missing_lateness
FROM fact_orders;

CREATE OR REPLACE TABLE review_coverage AS
WITH per_order AS (
    SELECT order_id, count(*) AS reviews,
           count(*) FILTER (WHERE review_score BETWEEN 1 AND 5) AS valid_scores,
           bool_or(regexp_matches(coalesce(review_comment_title, ''), '[^[:space:]\p{Z}]')
                OR regexp_matches(coalesce(review_comment_message, ''), '[^[:space:]\p{Z}]')) AS any_text
    FROM raw.order_reviews
    GROUP BY order_id
)
SELECT count(*) AS orders, count(r.order_id) AS orders_with_review,
       count(*) FILTER (WHERE r.valid_scores > 0) AS orders_with_rating,
       count(*) FILTER (WHERE r.valid_scores > 0 AND NOT r.any_text) AS rated_without_any_text,
       count(*) FILTER (WHERE NOT coalesce(r.valid_scores > 0, false)) AS orders_without_rating,
       count(*) FILTER (WHERE r.reviews > 1) AS orders_with_multiple_reviews,
       count(*) FILTER (WHERE o.review_score IS NOT NULL AND o.has_review_text) AS canonical_rated_with_text
FROM fact_orders o
LEFT JOIN per_order r USING (order_id);

CREATE OR REPLACE TABLE purchase_coverage AS
SELECT d.purchase_month, count(DISTINCT o.purchase_date) AS observed_dates,
       count(DISTINCT d.calendar_date) AS calendar_days, count(o.order_id) AS orders,
       sum(o.item_value) AS item_value, min(o.purchase_date) AS first_observed, max(o.purchase_date) AS last_observed,
       count(*) FILTER (WHERE o.is_delivered) AS delivered_status
FROM dim_date d
LEFT JOIN fact_orders o ON o.purchase_date = d.calendar_date
GROUP BY d.purchase_month
ORDER BY d.purchase_month;

CREATE OR REPLACE TABLE kpi_daily AS
SELECT d.calendar_date, d.in_reporting_window, count(o.order_id) AS orders, coalesce(sum(o.item_value), 0) AS item_value
FROM dim_date d
LEFT JOIN fact_orders o ON o.purchase_date = d.calendar_date
GROUP BY d.calendar_date, d.in_reporting_window
ORDER BY d.calendar_date;

CREATE OR REPLACE TABLE kpi_overview AS
SELECT purchase_month, customer_state, category,
       count(*) AS orders, sum(item_value) AS item_value,
       count(actual_days) AS delivery_n, sum(actual_days) AS total_actual_days,
       count(is_late) AS late_n, sum(is_late) AS late_orders,
       count(is_low_rating) AS rated_orders, sum(is_low_rating) AS low_rating_orders
FROM reporting_orders
GROUP BY purchase_month, customer_state, category;

CREATE OR REPLACE TABLE kpi_executive AS
SELECT count(*) AS orders, sum(item_value) AS item_value,
       count(actual_days) AS delivery_n, avg(actual_days) AS avg_actual_days,
       count(is_late) AS late_n, sum(is_late) AS late_orders, avg(is_late) AS late_rate,
       count(is_low_rating) AS rated_orders, sum(is_low_rating) AS low_rating_orders,
       avg(is_low_rating) AS low_rating_rate
FROM reporting_orders;

CREATE OR REPLACE TABLE kpi_monthly AS
SELECT purchase_month, count(*) AS orders, sum(item_value) AS item_value,
       count(actual_days) AS delivery_n, avg(actual_days) AS avg_actual_days,
       count(is_late) AS late_n, sum(is_late) AS late_orders, avg(is_late) AS late_rate,
       count(is_low_rating) AS rated_orders, sum(is_low_rating) AS low_rating_orders,
       avg(is_low_rating) AS low_rating_rate
FROM reporting_orders
GROUP BY purchase_month
ORDER BY purchase_month;

CREATE OR REPLACE TABLE order_status_summary AS
SELECT order_status, count(*) AS orders, count(is_low_rating) AS rated_orders,
       sum(is_low_rating) AS low_rating_orders, avg(is_low_rating) AS low_rating_rate
FROM reporting_orders
GROUP BY order_status
ORDER BY orders DESC;

-- The overall, state and lane metrics all use the same eligibility formulas.
CREATE OR REPLACE VIEW delivery_dimensions AS
SELECT o.*, CASE WHEN o.seller_state = o.customer_state THEN 'Within state' ELSE 'Between states' END AS route_type
FROM reporting_orders o;

CREATE OR REPLACE MACRO delivery_metrics(relation_name, group_name) AS TABLE
SELECT columns(group_name), count(*) AS orders, count(actual_days) AS delivery_n,
       avg(actual_days) AS avg_actual_days, quantile_cont(actual_days, 0.50) AS p50_actual_days,
       quantile_cont(actual_days, 0.90) AS p90_actual_days,
       avg(promised_days) FILTER (WHERE is_late IS NOT NULL) AS avg_promised_days,
       count(is_late) AS late_n, sum(is_late) AS late_orders, avg(is_late) AS late_rate,
       avg(days_vs_promise) FILTER (WHERE is_late = 1) AS avg_days_late,
       coalesce(sum(days_vs_promise) FILTER (WHERE is_late = 1), 0) AS excess_late_days,
       quantile_cont(approval_days, 0.90) AS p90_approval_days,
       quantile_cont(handoff_days, 0.90) AS p90_handoff_days,
       quantile_cont(transit_days, 0.90) AS p90_transit_days
FROM query_table(relation_name)
WHERE columns(group_name) IS NOT NULL
GROUP BY ALL;

CREATE OR REPLACE TABLE delivery_state AS
SELECT * FROM delivery_metrics('delivery_dimensions', ['customer_state']) ORDER BY excess_late_days DESC;

CREATE OR REPLACE TABLE delivery_lane AS
SELECT * FROM delivery_metrics('delivery_dimensions', ['lane']) ORDER BY excess_late_days DESC;

CREATE OR REPLACE VIEW delivery_single_seller AS
SELECT * FROM delivery_dimensions WHERE lane IS NOT NULL;

CREATE OR REPLACE TABLE delivery_route_type AS
SELECT * FROM delivery_metrics('delivery_single_seller', ['route_type']) ORDER BY excess_late_days DESC;

CREATE OR REPLACE VIEW reporting_stages AS
SELECT order_id, customer_state, lane, purchase_month, category,
       CASE stage_column WHEN 'approval_days' THEN 'Purchase to approval'
                         WHEN 'handoff_days' THEN 'Approval to carrier'
                         WHEN 'transit_days' THEN 'Carrier to customer' END AS stage,
       days
FROM reporting_orders
UNPIVOT (days FOR stage_column IN (approval_days, handoff_days, transit_days));

CREATE OR REPLACE TABLE delivery_stage AS
SELECT stage, count(*) AS n, avg(days) AS avg_days,
       quantile_cont(days, 0.50) AS p50_days, quantile_cont(days, 0.90) AS p90_days
FROM reporting_stages GROUP BY stage
ORDER BY CASE stage WHEN 'Purchase to approval' THEN 1 WHEN 'Approval to carrier' THEN 2 ELSE 3 END;

CREATE OR REPLACE TABLE delivery_stage_complete AS
SELECT stage, count(*) AS n, avg(days) AS avg_days,
       quantile_cont(days, 0.50) AS p50_days, quantile_cont(days, 0.90) AS p90_days
FROM reporting_stages s
SEMI JOIN (SELECT order_id FROM reporting_orders
           WHERE approval_days IS NOT NULL AND handoff_days IS NOT NULL AND transit_days IS NOT NULL) o USING (order_id)
GROUP BY stage
ORDER BY CASE stage WHEN 'Purchase to approval' THEN 1 WHEN 'Approval to carrier' THEN 2 ELSE 3 END;

CREATE OR REPLACE TABLE delivery_state_stage AS
SELECT customer_state, stage, count(*) AS n, avg(days) AS avg_days,
       quantile_cont(days, 0.50) AS p50_days, quantile_cont(days, 0.90) AS p90_days
FROM reporting_stages
GROUP BY customer_state, stage;

CREATE OR REPLACE TABLE delivery_lane_stage AS
SELECT lane, stage, count(*) AS n, avg(days) AS avg_days,
       quantile_cont(days, 0.50) AS p50_days, quantile_cont(days, 0.90) AS p90_days
FROM reporting_stages
WHERE lane IS NOT NULL
GROUP BY lane, stage;

CREATE OR REPLACE TABLE delivery_lane_monthly AS
SELECT lane, purchase_month, count(is_late) AS late_n, sum(is_late) AS late_orders,
       avg(is_late) AS late_rate, avg(actual_days) AS avg_actual_days,
       quantile_cont(handoff_days, 0.9) AS p90_handoff_days,
       quantile_cont(transit_days, 0.9) AS p90_transit_days
FROM reporting_orders
WHERE lane IS NOT NULL
GROUP BY lane, purchase_month;

CREATE OR REPLACE VIEW rating_experiences AS
SELECT *, CASE WHEN is_late = 0 THEN 'On time'
               WHEN is_late = 1 THEN 'Late'
               WHEN is_delivered THEN 'Delivered, timing unavailable'
               WHEN order_status IN ('canceled', 'unavailable') THEN 'Canceled or unavailable'
               ELSE 'Undelivered, other status' END AS delivery_group
FROM reporting_orders;

CREATE OR REPLACE TABLE rating_delivery AS
SELECT delivery_group, count(*) AS orders, count(is_low_rating) AS rated_orders,
       sum(is_low_rating) AS low_rating_orders, avg(is_low_rating) AS low_rating_rate
FROM rating_experiences
GROUP BY delivery_group
ORDER BY rated_orders DESC;

CREATE OR REPLACE TABLE rating_delay_bins AS
WITH bands AS (
    SELECT *, CASE WHEN days_vs_promise <= 0 THEN 'On time'
                   WHEN days_vs_promise <= 3 THEN '1–3 days late'
                   WHEN days_vs_promise <= 7 THEN '4–7 days late'
                   WHEN days_vs_promise <= 14 THEN '8–14 days late'
                   ELSE '15+ days late' END AS delay_bin
    FROM reporting_orders WHERE is_late IS NOT NULL
)
SELECT delay_bin, count(is_low_rating) AS rated_orders, sum(is_low_rating) AS low_rating_orders,
       avg(is_low_rating) AS low_rating_rate
FROM bands
GROUP BY delay_bin
ORDER BY min(days_vs_promise);

CREATE OR REPLACE TABLE rating_rival_category AS
SELECT category,
       count(*) FILTER (WHERE is_late = 0) AS on_time_rated_n,
       count(*) FILTER (WHERE is_late = 1) AS late_rated_n,
       avg(is_low_rating) FILTER (WHERE is_late = 0) AS on_time_low_rate,
       avg(is_low_rating) FILTER (WHERE is_late = 1) AS late_low_rate
FROM reporting_orders
WHERE item_count = 1 AND is_low_rating IS NOT NULL AND is_late IS NOT NULL
GROUP BY category ORDER BY on_time_rated_n DESC;

CREATE OR REPLACE TABLE rating_rival_summary AS
SELECT count(*) AS qualifying_categories,
       count(*) FILTER (WHERE late_low_rate > on_time_low_rate) AS categories_with_higher_late_low_rate,
       sum(on_time_rated_n) AS qualifying_on_time_reviews, sum(late_rated_n) AS qualifying_late_reviews
FROM rating_rival_category
WHERE on_time_rated_n >= 100 AND late_rated_n >= 100;

CREATE OR REPLACE TABLE product_quality AS
SELECT category,
       count(*) FILTER (WHERE is_late = 0) AS on_time_rated_n,
       count(*) FILTER (WHERE is_late = 0 AND is_low_rating = 1) AS on_time_low_n,
       avg(is_low_rating) FILTER (WHERE is_late = 0) AS on_time_low_rate,
       count(*) AS all_rated_n, sum(is_low_rating) AS all_low_n, avg(is_low_rating) AS all_low_rate
FROM reporting_orders
WHERE item_count = 1 AND category <> 'Unknown' AND is_low_rating IS NOT NULL AND is_late IS NOT NULL
GROUP BY category
ORDER BY on_time_low_rate DESC NULLS LAST;

CREATE OR REPLACE TABLE product_concentration AS
WITH seller_products AS (
    SELECT category, seller_id, product_id, count(*) AS n, sum(is_low_rating) AS low_n, avg(is_low_rating) AS low_rate
    FROM reporting_orders
    WHERE item_count = 1 AND is_late = 0 AND is_low_rating IS NOT NULL AND category <> 'Unknown'
    GROUP BY category, seller_id, product_id
)
SELECT *, low_n / nullif(sum(low_n) OVER (PARTITION BY category), 0) AS share_of_category_low
FROM seller_products
ORDER BY category, low_n DESC, n DESC;

CREATE OR REPLACE TABLE product_seller_concentration AS
WITH sellers AS (
    SELECT category, seller_id, sum(n) AS n, sum(low_n) AS low_n
    FROM product_concentration
    GROUP BY category, seller_id
)
SELECT *, low_n / n AS low_rate, low_n / nullif(sum(low_n) OVER (PARTITION BY category), 0) AS share_of_category_low
FROM sellers
ORDER BY category, low_n DESC, n DESC;

-- Python-scored model metrics and capacity comparisons are independently recomputed in sql/model_metric_checks.sql after notebooks/analyses.py publishes predictions.

-- Matched-period and within-seller checks for the highest accumulated lateness lane.
CREATE OR REPLACE TABLE lane_rj_mg_matched_seller AS
WITH seller_lane AS (
    SELECT seller_id, lane, count(transit_days) AS n, quantile_cont(transit_days, 0.90) AS p90_transit
    FROM reporting_orders
    WHERE lane IN ('SP → RJ', 'SP → MG') AND transit_days IS NOT NULL
    GROUP BY seller_id, lane
)
SELECT count(*) AS shared_sellers,
       count(*) FILTER (WHERE rj.p90_transit > mg.p90_transit) AS higher_rj_transit,
       sum(rj.n) AS rj_n, sum(mg.n) AS mg_n
FROM seller_lane rj
JOIN seller_lane mg USING (seller_id)
WHERE rj.lane = 'SP → RJ' AND mg.lane = 'SP → MG' AND least(rj.n, mg.n) >= 25;

CREATE OR REPLACE TABLE lane_rj_mg_matched_month AS
SELECT count(*) AS paired_months,
       count(*) FILTER (WHERE rj.p90_transit_days > mg.p90_transit_days) AS higher_rj_transit,
       count(*) FILTER (WHERE rj.late_rate > mg.late_rate) AS higher_rj_late_rate,
       min(rj.late_n) AS min_rj_n, max(rj.late_n) AS max_rj_n
FROM delivery_lane_monthly rj
JOIN delivery_lane_monthly mg USING (purchase_month)
WHERE rj.lane = 'SP → RJ' AND mg.lane = 'SP → MG' AND least(rj.late_n, mg.late_n) >= 100;

CREATE OR REPLACE TABLE lane_rj_rating AS
SELECT delivery_group, count(*) AS orders, count(is_low_rating) AS rated_orders,
       sum(is_low_rating) AS low_rating_orders, avg(is_low_rating) AS low_rating_rate
FROM rating_experiences
WHERE lane = 'SP → RJ'
GROUP BY delivery_group;

CREATE OR REPLACE TABLE review_rule_sensitivity AS
WITH latest_review AS (
    SELECT order_id, review_score
    FROM raw.order_reviews
    WHERE review_score BETWEEN 1 AND 5
    QUALIFY row_number() OVER (
        PARTITION BY order_id
        ORDER BY review_answer_timestamp DESC NULLS LAST, review_creation_date DESC NULLS LAST,
                 review_id, review_score, review_comment_title NULLS LAST, review_comment_message NULLS LAST
    ) = 1
)
SELECT count(*) AS rated_orders,
       count(*) FILTER (WHERE r.review_score <= 2) AS latest_low,
       sum(o.is_low_rating) AS earliest_low,
       count(*) FILTER (WHERE r.review_score <> o.review_score) AS changed_score
FROM reporting_orders o
JOIN latest_review r USING (order_id);

