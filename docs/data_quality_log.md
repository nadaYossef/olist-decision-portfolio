# Olist data quality log

Source CSVs came from the local public [Olist Kaggle archive](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce). Checks below profile the full archive unless a reporting filter is named.

## Grain and keys

| Source table | Grain | Candidate key or lookup field | Rows | Distinct keys | Rows with a null key | Exact duplicate rows |
|---|---|---|---:|---:|---:|---:|
| orders | One placed order | order_id | 99,441 | 99,441 | 0 | 0 |
| order_items | One numbered order item | order_id, order_item_id | 112,650 | 112,650 | 0 | 0 |
| order_payments | One payment row within an order | order_id, payment_sequential | 103,886 | 103,886 | 0 | 0 |
| order_reviews | One submitted review record within an order | order_id, review_id | 99,224 | 99,224 | 0 | 0 |
| customers | One order-scoped customer address record | customer_id | 99,441 | 99,441 | 0 | 0 |
| sellers | One seller | seller_id | 3,095 | 3,095 | 0 | 0 |
| products | One product | product_id | 32,951 | 32,951 | 0 | 0 |
| geolocation | One observed coordinate record for a ZIP prefix | geolocation_zip_code_prefix | 1,000,163 | 19,015 | 0 | 261,831 |
| category_translation | One translated Portuguese category | product_category_name | 71 | 71 | 0 | 0 |

ZIP prefix is a lookup field with repetition. There are 17,972 prefixes with more than one row. Keep the five characters as a string and use one checked representative point per prefix for approximate distance. Review IDs repeat on 789 distinct IDs. The review composite above is an audit key. The separate order-level review rollup selects one scored submission per order.

CUSTOMER_ID joins the order to its customer address record. CUSTOMER_UNIQUE_ID identifies the shopper across orders. There are 96,096 such IDs and 2,997 appear on multiple address records. Customer retention estimates depend on the sampling and length of the observation window.

## Nulls by column

Only positive counts are listed. Unlisted columns have zero SQL nulls. DuckDB maps blank CSV fields to SQL NULL. Text presence also tests whitespace explicitly.

| Source table | Null fields and counts |
|---|---|
| orders | order_approved_at 160, order_delivered_carrier_date 1,783, order_delivered_customer_date 2,965 |
| order_items | 0 across all columns |
| order_payments | 0 across all columns |
| order_reviews | review_comment_title 87,656, review_comment_message 58,247 |
| customers | 0 across all columns |
| sellers | 0 across all columns |
| products | product_category_name 610, product_name_lenght 610, product_description_lenght 610, product_photos_qty 610, product_weight_g 2, product_length_cm 2, product_height_cm 2, product_width_cm 2 |
| geolocation | 0 across all columns |
| category_translation | 0 across all columns |

## Date and timestamp ranges

| Source timestamp | Minimum | Maximum |
|---|---|---|
| orders.order_purchase_timestamp | 2016-09-04 21:15:19 | 2018-10-17 17:30:18 |
| orders.order_approved_at | 2016-09-15 12:16:38 | 2018-09-03 17:40:06 |
| orders.order_delivered_carrier_date | 2016-10-08 10:34:01 | 2018-09-11 19:48:28 |
| orders.order_delivered_customer_date | 2016-10-11 13:46:32 | 2018-10-17 13:22:46 |
| orders.order_estimated_delivery_date | 2016-09-30 00:00:00 | 2018-11-12 00:00:00 |
| order_items.shipping_limit_date | 2016-09-19 00:15:34 | 2020-04-09 22:35:08 |
| order_reviews.review_creation_date | 2016-10-02 00:00:00 | 2018-08-31 00:00:00 |
| order_reviews.review_answer_timestamp | 2016-10-07 18:32:28 | 2018-10-29 12:27:35 |

Timestamps are treated as naive source times. Across orders, approval preceded purchase on 0, handoff preceded approval on 1,359, and delivery preceded handoff on 23. Delivery preceded purchase on 0. Delivered status had missing actual delivery on 8. An estimate preceded purchase calendar date on 0. In all, 8 delivered-status rows lack a valid lateness outcome. In the child records, 0 review answers precede their creation date and 0 shipping limits precede order purchase. Invalid intervals stay out of their own stage denominators. A paired complete-case stage comparison checks whether missing phases change the story.

## Timing coverage and review sampling

| Purchase month | Dates observed | Calendar days | Orders | Delivered-status orders |
|---|---:|---:|---:|---:|
| 2016-09 | 4 | 30 | 4 | 1 |
| 2016-10 | 10 | 31 | 324 | 265 |
| 2016-11 | 0 | 30 | 0 | 0 |
| 2016-12 | 1 | 31 | 1 | 1 |
| 2018-09 | 11 | 30 | 16 | 0 |
| 2018-10 | 4 | 31 | 4 | 0 |

The reporting cohort is purchase dates from 2017-01-01 through 2018-08-31 inclusive. The sparse dates at both ends make them unsuitable for demand-trend claims. The full fact still includes them. The dataset creator described sampling from orders with reviews. Across all 99,441 orders, 98,673 have a matching review row, 98,673 a valid rating, 56,133 a rating but no written title or message on any review, and 768 no valid rating. 547 orders have multiple review records. Select one by earliest answer time among scored submissions with deterministic tie-breaks. There are 42,499 canonical rated reviews with text. [Olist creator's Q&A](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce/discussion/66466)

### Order status in the reporting window

| Status | Orders | Rated orders | 1–2 star orders |
|---|---:|---:|---:|
| delivered | 96,211 | 95,568 | 12,219 |
| shipped | 1,097 | 1,024 | 709 |
| unavailable | 602 | 588 | 498 |
| canceled | 580 | 561 | 426 |
| processing | 299 | 293 | 271 |
| invoiced | 296 | 291 | 238 |
| created | 5 | 3 | 2 |
| approved | 2 | 2 | 1 |

Low ratings use all rated orders, including canceled and incomplete orders. Actual durations and lateness require delivered status and valid timing. Placed merchandise value sums listed item prices. Freight, refunds, discounts, platform fees and costs each require their own measures.

## Join controls

| Stage | Rows | Distinct orders |
|---|---:|---:|
| 01 Orders source | 99,441 | 99,441 |
| 02 + customer | 99,441 | 99,441 |
| 03 + item rollup | 99,441 | 99,441 |
| 04 + payment rollup | 99,441 | 99,441 |
| 05 + canonical review | 99,441 | 99,441 |
| 06 + seller and calendar | 99,441 | 99,441 |
| 07 Reporting purchase window | 99,092 | 99,092 |

| Anti-join | Rows without a match |
|---|---:|
| order items → orders | 0 |
| payments → orders | 0 |
| reviews → orders | 0 |
| orders → customers | 0 |
| items → product | 0 |
| items → seller | 0 |
| orders → date | 0 |

Order 03ecec245220b63fd7f68c1737ba99ba has 2 item rows and 2 payment rows. Joining both children directly produces 4 rows. Summarizing items and payments before joining produces one order row. Left joins retain orders without a matching item, payment, or review.

## Data model

[Star schema diagram](../outputs/model_diagram.png)

The order fact has one row per order ID, including rolled-up items, payments and review. The item fact has one row per order ID and item ID with separate seller and product keys. The customer dimension has one row per order-scoped address. Seller and product dimensions each have one row per ID. The date dimension has one row per calendar date in the purchase calendar. Item-grain analysis can use the order relation for customer and purchase date. Use item grain when allocating listed merchandise value by product or seller. Order-level category assigns a category to single-category carts, with a separate bucket for mixed carts.

The cardinality checks adapt the bundled *SQL* reference, PDF pp. 81–83 and 120–133. The audit approach follows IIBA's *Guide to Business Data Analytics*, PDF pp. 38–51 and 55–58.
