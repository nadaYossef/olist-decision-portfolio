# Recommendations

| Action | Owner | Impact | Effort | Risk | Success metric | Timeline |
|---|---|---|---|---|---|---|
| Audit SP → RJ and test a targeted delivery-stage change | Logistics Ops | About 11.5 fewer late orders/month at a 20% relative reduction scenario | Medium, one lane lead and one analyst | Carrier-stage duration may reflect route mix and scan gaps | Late rate and actual P90 fall at fixed promise policy. Monitor freight, cancellation and scan coverage. | 2-week diagnosis and 4-week pilot |
| Audit the leading seller’s office furniture products and listings | Marketplace Quality | 132 observed low ratings. 63.4 above pooled expectation screens for cases to inspect. | Low, targeted cases | Seller mix and ambiguous defect signals | Verified listing discrepancies or defects among audited cases. Track future low stars and returns. | 2-week audit and 4-week follow-up |
| Manually tag and route a small Portuguese review queue | CX Ops | Reveal reasons for the cases with sufficient text | Low | Unknown is 54.1% (7,776/14,364). Rare theme precision is uncertain. | Tag agreement, correct routing, unknown share and minutes per case | 2-week manual trial |
| Shadow-test the basic checkout queue | Logistics Analytics | +1.30 extra identified late orders/day vs FIFO historically | Low to test | Gain varies by month. Daily ranking requires the complete day’s queue. | True late cases captured per day, coverage and wasted slots | 2–4 weeks with current data |

## Evidence and conditions

**Delivery.** SP → RJ has 15,448 excess days and 14.3% (1,147/8,031) late. Its longest stage P90 is 26.8 days for carrier to customer (n=8,031). Compare same-origin alternatives and verify carrier scans before changing routing. Actual time and promised time can move independently.

**Quality.** Office furniture has 14.3% (132/920) low-star ratings in the eligible on-time cohort and 18.3% (184/1,004) when late deliveries are included. The leading seller has 101 of the on-time low ratings in 629 orders. Listing mismatch, packaging and product mix need direct inspection and return reasons.

**Reviews.** Text supports triage for a subset of cases. Late arrival, nonreceipt and item complaints can co-occur. Unknown remains a valid answer. Recheck the rubric and model on a new naturally sampled set before automating decisions.

**Clustering and forecast.** Multi-seller segmentation offers an observable operating flag. The unstable month and small cluster are reasons to keep k-means exploratory. The historical daily forecast helps test methodology. Modern workforce allocations need complete current orders, promotion dates and outcomes.

**Checkout.** Test the basic model in shadow mode using current operational intake. August drives much of the historical gain. Additive geography, history and holiday features face the same business hurdle. Monitor unresolved and canceled records outside the retrospective delivery cohort.

## Arithmetic and pilot

1,147 late orders × 20% relative reduction ÷ 20 observed months = 11.47 avoided late orders/month if volume remains comparable. Applying the observed late-versus-on-time rated-order gap on that lane to the avoided orders gives 7.35 fewer low ratings/month as a scenario. The relationship must hold in a controlled pilot for this estimate to transfer.

132 observed low ratings − 920 rated orders × the pooled rate gives 63.4 excess low ratings against the described benchmark.

Randomize comparable seller-by-pickup-day groups where practical. Pre-register the change, units, expected effect and guardrails. Use assignment as the basis for analysis, wait until outcomes mature, and measure late rate and actual P90 with scan completeness. If the late rate rises, pause expansion and check promise length, group balance, coverage and realized stage times. Update the priority if current unsampled order or return data changes the picture.

Defer broad routing or promise changes, automated assignment of blame, and mass delisting. Profit, return rates and the true cost of delay require financial, support and carrier records.

Source queries and chart values are in outputs/slide_metric_trace.json.
