# Decisions and KPI definitions

The historical operating cohort is orders **placed from January 2017 through August 2018**, inclusive. Other months remain in the database for audit. An order is keyed by `order_id`. A customer is grouped by `customer_unique_id`. Show numerator and denominator beside rates, with n below 100 treated as directional. Thresholds below are choices for this project.

| Priority and question | Decision | Owner | Primary KPI | Guardrail | Data needed and why it matters |
|---|---|---|---|---|---|
| 1. Where does the delivery journey slow down? | Choose a lane, stage and owner for a pilot | Logistics Ops | Excess days after promised date, total and per eligible order | Actual transit P90, freight per order, promise length, missing stage timestamps | Order timestamps, estimated date and seller/customer states identify bottleneck candidates and their burden. |
| 2. What do customers complain about? | Decide which issues CX should route or inspect first | CX Ops | Theme count and share in text-bearing reviews, with per-theme held-out precision and recall | Text coverage, unknown or mixed causes, manual false positives | Portuguese comments and worked examples distinguish types of complaints that stars alone cannot show. |
| 3. Which categories have issues even when delivery was on time? | Choose products or sellers for a listing and quality audit | Marketplace Quality | 1–2-star rate of rated single-item on-time orders, count and n | Same rate across rated delivered orders, product concentration and actual defect mentions | Order status, actual and promised date, items, seller, category and review help separate attribution candidates. |
| 4. Which order experiences get poor ratings? | Decide whether segments warrant different service workflows | CX Analytics | 1–2-star rate per cluster profiled after training | Cluster size, monthly stability, unrated and undelivered coverage | Delivery gap, freight share and basket composition describe the experience alongside feedback. |
| 5. How many orders should staffing plan for next week? | Decide whether a forecast competes with a weekday rule | Workforce Planning | Seven-day rolling-origin MAE in orders per day | Merchandise value MAE in BRL/day and coverage at the sample boundaries | Order placement dates and item prices model workload and merchandise value separately. |
| 6. What checkout signals predict late delivery? | Decide whether risk scores should feed a capacity-limited queue | Logistics Analytics | Average true late orders among up to 50 daily flags, alongside precision and recall | Coverage, small days, temporal stability and performance versus a simple risk rule | Checkout basket, promise, seller, approximate distance, past outcomes known by purchase time and holidays set a realistic decision point. |

## Measures used in the dashboard and deck

| Measure | Formula, grain and eligibility |
|---|---|
| Orders | Count of scoped order IDs, including canceled and undelivered orders. Month is order purchase month. |
| Revenue proxy / merchandise value | Sum of item `price` aggregated to order × 1. Includes recorded prices on later-canceled orders and excludes freight, commissions and returns. BRL gross merchandise at placement. |
| Average actual delivery days | Sum of nonnegative elapsed 24-hour days from purchase to actual delivery / count of delivered orders with valid actual timestamps. By purchase-date cohort. |
| Promised days | Calendar date difference between checkout date and estimated delivery date. Summaries use valid nonnegative promises for the relevant delivered cohort. |
| Late rate | Count of delivered orders with valid purchase, actual and promise dates where actual calendar date is after promised date / count of delivered orders with those timestamps and nonnegative promised time. Same calendar day is on time. |
| Excess late days | Sum of positive actual-minus-promised calendar days on late deliveries. This equals late order volume multiplied by mean late severity. |
| Stage P50 and P90 | 50th/90th continuous percentile of elapsed time in 24-hour days for valid adjacent timestamp pairs. Report the valid n for each stage. The near-worst-case P90 can be compared across stages with consideration for distinct valid cohorts. |
| Low-star rate | Orders whose selected rated review gave 1–2 stars / orders with a selected rating. Unrated orders are counted in coverage. |
| Category quality | Low-star numerator and denominator restricted to rated, valid on-time, single-item orders. The comparison group uses all rated single-item delivered orders eligible for the delay analysis. |
| Complaint theme coverage | Orders with a positive flag for theme / orders with text in the review population being scored. Multi-label shares can exceed 100% in total. Separate measured held-out label metrics from descriptive tagging coverage. |
| Poor-rating attribution | Low-rated orders grouped into delivery-only, product-only, both and unknown from text evidence, accounting for missing text. The shares are descriptive buckets, and sum to 100% under the chosen review rule. |
| Precision and recall | For a theme, true positives / predicted positives and true positives / actual positives, respectively. Show later holdout support by label. Attributions inherit text-model uncertainty. |
| Clustering | Cluster share is cluster order count / eligible clustered orders. Low-star rate uses rated orders in a cluster. Stability uses consistent assignments/profile checks over time. |
| Forecast MAE | Average absolute forecast minus observed value over forecast days in seven-day rolling origins. Report separate units for daily orders and merchandise BRL. |
| Top-50 late capture | Score each held-out purchase day, select up to 50 eligible orders and count true late orders. Mean daily count uses each evaluated day once. Precision uses total selected and recall uses total eligible late orders. |

The priority order uses a qualitative impact versus effort screen. Delivery and a narrow product audit have identifiable operational owners and low-cost pilot paths. Review themes guide triage and provide evidence for product audits. Clusters are exploratory, while forecast and risk scores need a baseline win and a workflow owner to justify deployment.
