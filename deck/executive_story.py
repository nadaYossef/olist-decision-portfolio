
"""Render the executive story and record its DuckDB inputs."""
import json
from build_deck import Deck, ROOT, OUT, ROSE, INK, BERRY, DUST, db_rows, box, txt, horizontal, grouped, num, pct

LABELS = {"late_delivery":"Late delivery","never_arrived":"Never arrived","wrong_item":"Wrong item","defective":"Defective","description_mismatch":"Listing mismatch","praise":"Praise"}
def title(name):
    return LABELS.get(name,str(name).replace("_"," ").capitalize())

def rate(row, field, hits, n):
    return f"{pct(row[field])} ({num(row[hits])}/{num(row[n])})"

def build(db,draft=False):
    sql={
        "kpi":"select * from kpi_executive",
        "lanes":"select * from delivery_lane where late_n>=100 order by excess_late_days desc, lane limit 6",
        "stages":"select * from delivery_stage_complete",
        "states":"select * from delivery_state order by excess_late_days desc",
        "quality":"select * from product_quality where on_time_rated_n>=100 order by on_time_low_rate desc, category limit 5",
        "q_pool":"select sum(on_time_low_n)/sum(on_time_rated_n) as rate from product_quality",
        "ratings":"select * from rating_delivery",
        "rival":"select * from rating_rival_summary",
        "scope":"select count(distinct purchase_month) as months, count(*) filter(where has_review_text) as text_n, count(*) filter(where review_score is not null and not has_review_text) as score_only, count(*) filter(where review_score is null) as unrated from reporting_orders",
        "tail":"select sum(orders) as n from purchase_coverage where purchase_month >= date '2018-09-01'",
        "nlp":"select * from ml_nlp_metrics order by positives desc,theme,model",
        "themes":"select * from ml_themes",
        "attribution":"select * from ml_attribution where cohort='All low-rated' order by definition,orders desc",
        "clusters":"select * from ml_cluster_profiles where regexp_full_match(cluster,'C[0-9]+') order by low_rate desc",
        "status_profiles":"select * from ml_cluster_profiles where not regexp_full_match(cluster,'C[0-9]+')",
        "stability":"select * from ml_cluster_stability",
        "forecast":"select * from ml_forecast_metrics order by series, method",
        "risk":"select * from ml_late_metrics",
        "matched_seller":"select * from lane_rj_mg_matched_seller",
    }
    m={k:db_rows(db,q) for k,q in sql.items()}
    k,l,q,scope=[m[c][0] for c in ("kpi","lanes","quality","scope")]
    lane,cat=l["lane"],title(q["category"])
    for key,statement,arg in (
        ("lane_stage","select * from delivery_lane_stage where lane=? order by p90_days desc",lane),
        ("lane_rating","select is_late,avg(is_low_rating) as rate,count(is_low_rating) as n from reporting_orders where lane=? and is_late is not null group by is_late order by is_late",lane),
        ("seller","select * from product_seller_concentration where category=? order by low_n desc,n desc limit 1",q["category"]),
        ("products","select * from product_concentration where category=? order by low_n desc,n desc limit 5",q["category"]),
        ("category_text","select count(*) as n,sum(defective) as defects,sum(description_mismatch) as mismatch,sum(wrong_item) as wrong_item from ml_review_orders m join reporting_orders o using(order_id) where o.category=? and o.item_count=1 and o.is_late=0 and o.is_low_rating=1 and m.has_text=1",q["category"]),
    ):
        m[key]=db_rows(db,statement,[arg])
        sql[key]={"query":statement,"parameter":arg}
    stage=m["lane_stage"][0]
    match=m["matched_seller"][0]
    seller=m["seller"][0]
    attrib=[r for r in m["attribution"] if r["definition"]=="Recorded late or text cue"]
    unk=next(r for r in attrib if r["attribution"]=="Unknown")
    text_unknown=next(r for r in m["attribution"] if r["definition"]=="Text cues only" and r["attribution"]=="Unknown")
    u=rate(unk,"share","orders","n")
    nlp=[r for r in m["nlp"] if r["model"]=="TF-IDF + logistic"]
    clusters=m["clusters"]
    c1,c2=clusters[0],clusters[-1]
    wd,hw=[next(r for r in m["forecast"] if r["series"]=="orders" and r["method"]==name) for name in ("same_weekday","holt_winters")]
    risk=m["risk"]
    best=max(risk,key=lambda r:r["late_captured_per_day"])
    fifo=next(r for r in risk if r["model"]=="FIFO")
    risk_gain=best["late_captured_per_day"]-fifo["late_captured_per_day"]
    avoided=l["late_orders"]*.20/scope["months"]
    stars=avoided*(m["lane_rating"][1]["rate"]-m["lane_rating"][0]["rate"])
    quality_excess=q["on_time_low_n"]-q["on_time_rated_n"]*m["q_pool"][0]["rate"]
    m["scenarios"]={"relative_reduction_assumption":.20,"fewer_late_month":avoided,"fewer_low_stars_month_if_gap_applies":stars,"quality_excess_at_pooled_rate":quality_excess,"risk_gain":risk_gain}
    m["queries"]=sql
    (OUT/"slide_metric_trace.json").write_text(json.dumps(m,indent=2,default=str),encoding="utf-8")

    d=Deck()
    s=d.slide("Where customer experience breaks down",
        f"This is a historical decision review for Olist operations and commercial leaders. The sample includes {num(k['orders'])} orders placed from January 2017 through August 2018. The task is to select a delivery pilot, a narrow quality audit and a way to learn from written reviews. Leaders should use a trial to see whether an operational change improves current outcomes.",
        "Operations and commercial leadership  /  historical portfolio study",section="OLIST MARKETPLACE",cover=True)
    box(s,.62,1.43,12.07,4.85)
    box(s,1.01,1.96,.78,.09,ROSE,False)
    txt(s,"Where customer\nexperience breaks down",1.01,2.33,10.84,1.88,48,INK,True)
    txt(s,"A delivery pilot and a focused product-quality audit",1.05,4.87,10.84,.71,24,BERRY)
    d.cards("A delivery pilot and a focused quality audit come first",[
        (f"{lane} has the most late days",f"{num(l['excess_late_days'])} excess days from {num(l['late_orders'])} late orders. A 20% reduction implies about {avoided:.1f} fewer late orders/month."),
        (f"{cat} merits an audit",f"{rate(q,'on_time_low_rate','on_time_low_n','on_time_rated_n')} low ratings on on-time single-item orders. Start with the leading seller."),
        ("Review routing needs a human check",f"{u} of poor ratings have insufficient recorded evidence. Trial tags in a manual queue."),
    ],"Lead with the operating decisions. The lane measure combines late volumes and severity. A focused quality audit is justified because the rate is high among on-time single items. A human triage queue can learn from reviews while keeping uncertainty visible. The 20 percent relative reduction is a scenario using historical sample volume and requires a pilot.",
      "DuckDB  /  delivery_lane, product_quality, ml_attribution  /  scenario")
    d.rows("Six questions support four operating decisions",[
        ("Logistics","Which lanes and stages deserve action? Can checkout signals improve a fixed-capacity queue?"),
        ("Customer experience","What do customers report? Which order experiences receive low ratings?"),
        ("Marketplace quality","Which categories draw low ratings even when single items arrive on time?"),
        ("Workforce planning","Does a next-week forecast improve on the same-weekday baseline?"),
    ],"The questions give each team a decision. Logistics needs to know where to test and when to act. Customer experience needs useful themes and a scope for tagging. Marketplace quality needs an order whose review can be associated with one item. Workforce planning needs a forecast horizon it can act on and a baseline that sets a hurdle.")
    d.cards("Keeping one row per order protects the counts",[
        ("Orders and items",f"{num(k['orders'])} scoped orders. Roll up items and payments before joining. Keep item detail in its own fact."),
        ("Ratings and customer IDs",f"{num(scope['score_only'])} orders have a score without selected text. A stable person ID supports customer counts."),
        ("Historical coverage",f"Review-heavy source. Only {num(m['tail'][0]['n'])} purchase records in Sep–Oct 2018. Reporting ends in August."),
    ],"This is a set of related facts, with different units. Items and payments both have repeated order IDs, so joining them directly would multiply rows. Rated, written and unreviewed experiences are different. Creator comments describe a review-based sampling frame. Canceled orders are visible in scope, while delivery metrics require eligible events. The model and coverage tables preserve these distinctions.",
    "DuckDB  /  kpi_executive, reporting_orders, purchase_coverage  /  Olist sampling discussion")

    chart=horizontal("finding_01_lane_burden",[f"{r['lane']} (n={num(r['late_n'])})" for r in m["lanes"]],
        [r["excess_late_days"] for r in m["lanes"]],"Calendar days beyond the promise  ·  single-seller lanes")
    d.finding(f"{lane} is the first lane for a delivery pilot",chart,
        f"{stage['stage']} P90 is {stage['p90_days']:.1f} elapsed days (n={num(stage['n'])}).",
        "Pull shipment scans and compare similar routes before choosing an intervention.",
        f"These bars show late volume multiplied by severity. {lane} had {rate(l,'late_rate','late_orders','late_n')} late. Among {match['shared_sellers']} sellers with sufficient transit observations on both SP lanes, {match['higher_rj_transit']} had higher transit P90 to RJ than MG. That check supports prioritizing the lane, alongside remaining differences in route, product mix and scan completeness.",
        "DuckDB  /  delivery_lane, delivery_lane_stage  /  lane n ≥ 100")

    issue=sorted((r for r in m["themes"] if r["cohort"]=="Low-rated written" and r["theme"]!="praise"),key=lambda r:-r["orders"])
    chart=horizontal("finding_02_review_themes",[title(r["theme"]) for r in issue],[r["rate"] for r in issue],
        f"Share of poor written reviews  ·  n={num(issue[0]['n'])}",[f"{pct(r['rate'])} ({num(r['orders'])})" for r in issue])
    d.finding("Nonreceipt leads the flagged complaints",chart,
        f"{rate(issue[0],'rate','orders','n')} of low-rated written orders carry a nonreceipt cue.",
        "Validate a fresh random sample before expanding automated routing.",
        f"Multiple themes can apply to each comment. The later holdout has {nlp[0]['test_n']} manually labeled reviews and was enriched for rare themes. Precision can differ under natural prevalence. Keyword baseline and logistic scores are available in DuckDB. Negation such as não chegou remains meaningful. Review uncertain cases before routing work.",
        "DuckDB  /  ml_themes, ml_nlp_metrics  /  multi-label cues")

    chart=horizontal("finding_03_quality",[f"{title(r['category'])} (n={num(r['on_time_rated_n'])})" for r in m["quality"]],
        [r["on_time_low_rate"] for r in m["quality"]],"Share of rated on-time single-item orders with 1–2 stars",
        [pct(r["on_time_low_rate"]) for r in m["quality"]])
    d.finding(f"{cat} draws poor ratings even on time",chart,
        f"{rate(q,'on_time_low_rate','on_time_low_n','on_time_rated_n')} on time. With late orders included, {rate(q,'all_low_rate','all_low_n','all_rated_n')}.",
        "Review the top seller’s cases and listings. Check returns and support records before changing assortment.",
        f"One item provides a clear category link. A leading seller contributes {num(seller['low_n'])} of the category's {num(q['on_time_low_n'])} on-time low ratings. The NLP flags {num(m['category_text'][0]['defects'])} defect cues among {num(m['category_text'][0]['n'])} written low ratings in this cohort. Seller mix, listing mismatch and packaging remain plausible hypotheses.",
        "DuckDB  /  product_quality, product_seller_concentration  /  on-time n ≥ 100")

    chart=horizontal("finding_04_attribution",[r["attribution"] for r in attrib],[r["orders"] for r in attrib],
        f"Poor ratings grouped by recorded lateness or text cues  ·  n={num(unk['n'])}",[f"{pct(r['share'])} ({num(r['orders'])})" for r in attrib])
    d.finding("Recorded evidence leaves many poor ratings unexplained",chart,
        f"Text alone leaves {rate(text_unknown,'share','orders','n')} of poor ratings unexplained.",
        "Keep unknown visible and verify the evidence before assigning responsibility.",
        "The workbook and these bars use recorded lateness and review text as evidence. A text-only definition raises unknown further. Both definitions retain mutually exclusive buckets. Low ratings and delivery delays are associated, while some reported nonreceipt appears in nominally on-time records. The cues help prioritize investigation and require case evidence before assigning responsibility.",
        "DuckDB  /  ml_attribution, rating_delivery, ml_themes")

    chart=horizontal("finding_05_experience",[f"Cluster {r['cluster']} (rated n={num(r['rated'])})" for r in clusters],
        [r["low_rate"] for r in clusters],"Share of rated orders with 1–2 stars",[pct(r["low_rate"]) for r in clusters])
    d.finding("A small order cluster has a high low-rating rate",chart,
        f"{rate(c1,'low_rate','low','rated')} in the highest-risk group. {rate(c2,'low_rate','low','rated')} in the largest group.",
        "Inspect multi-seller cases. Keep service routing tied to observable order events.",
        "Stars were excluded from k-means and added afterward for profiling. The high-rate group is small and has more sellers per order on average. Monthly stability varies, so a new workflow based solely on the segment would be premature. Review the operational event history and track canceled and undelivered orders in their own cohort.",
        "DuckDB  /  ml_cluster_profiles, ml_cluster_stability")

    chart=horizontal("finding_06_forecast",["Same weekday last week","Holt–Winters"],[wd["mae"],hw["mae"]],
        f"Mean absolute error in orders/day  ·  n={wd['n']} forecast days",[f"{wd['mae']:.1f}",f"{hw['mae']:.1f}"])
    d.finding("Seasonal smoothing improves the historical forecast" if hw["mae"]<wd["mae"] else "The weekday rule is the safer staffing baseline",chart,
        f"Daily error moved from {wd['mae']:.1f} to {hw['mae']:.1f} over {wd['origins']} rolling starts.",
        "Backtest against current order logs before changing staffing targets.",
        "Each origin uses earlier days to forecast the next seven. A same-weekday value is a practical baseline because order patterns recur within the week. Merchandise BRL was tested as a second target. The archived end months have sparse coverage, and the sample cannot support current platform-wide staffing totals without a fresh population.",
        "DuckDB  /  ml_forecast_metrics  /  seven-day rolling-origin evaluation")

    chart=horizontal("finding_07_checkout",[r["model"] for r in risk],[r["late_captured_per_day"] for r in risk],
        f"True late orders captured per day  ·  up to 50 flags  ·  {best['days']} test days",[f"{r['late_captured_per_day']:.1f}" for r in risk],
        [BERRY if r is best else DUST for r in risk])
    d.finding("The basic checkout model earns a shadow trial",chart,
        f"{best['model']} found {best['late_captured_per_day']:.2f} late/day. FIFO found {fifo['late_captured_per_day']:.2f}.",
        "Test a shadow queue. Hold additional features to the same operational hurdle.",
        f"The best model caught {num(best['true_late'])} actually late orders among {num(best['alerts'])} alerts. Inputs are tied to checkout, with past outcomes restricted to orders already completed. Distance, history and holiday additions face the same holdout and often bring operational cost. Prioritization results alone cannot establish an improvement from contacting a customer.",
        "DuckDB  /  ml_late_metrics  /  historical chronological holdout")

    d.rows("The existing team can start with limited scope",[
        ("Logistics Ops",f"A 20% relative reduction would avoid about {avoided:.1f} late deliveries/month at historical volumes."),
        ("Marketplace Quality",f"Audit {cat.lower()} at the leading seller. Check returns, packaging and listing details."),
        ("CX Ops","Start with manual routing of written complaints. Keep unknown visible and sample false flags."),
        ("Analytics",f"Shadow-test {best['model'].lower()}. It caught {risk_gain:+.2f} additional late orders/day vs FIFO in the holdout."),
    ],"Commit operating time to the lane and the quality audit first. The pilot scenario assumes similar monthly exposure to the observed window. The analytics trial can run in the background and does not require contacting customers. Customer operations should label and verify a small queue so managers can distinguish actual routing improvements from shifts in written feedback.",
    "Scenario details, owner, effort, risk and timeline in docs/recommendations.md")
    d.cards("Fund the lane pilot before expanding model deployment",[
        ("Fund first",f"Confirm the bottleneck on {lane}. Inspect a small group of {cat.lower()} listings and complaints."),
        ("Test with low effort","Use manual issue tags. Shadow a fixed-capacity checkout queue and compare it with FIFO."),
        ("Defer rollout","Platform-wide promise changes and category delisting require stronger evidence. Forecasts need current order coverage."),
    ],"The choices balance impact, confidence and staff effort. A large category difference can be dominated by one seller, so auditing the category wholesale would waste time. A small shadow test is cheaper than integrating a model into an operating system. The checkout baseline performed differently across holdout months, and the findings need a current fuller observation period.")
    d.cards("Current volume and shipment mix could change the priority",[
        ("Sample coverage","Use current unsampled order logs and check whether the same lanes and categories rank high."),
        ("Alternative causes","Carrier-stage delays can reflect route mix, geography or missing scans. Compare similar orders."),
        ("Evidence that changes the call","Reprioritize if the current lane burden moves or returns show a different root cause."),
    ],"The public sample is historical and selected. Data gaps include scan coverage, precise carrier assignment, return reasons, true realized losses and profit. We use complete stages, within-category ratings and seller concentration as rival checks. A new operating population with different volumes or product mix can change the priorities. The level of evidence needed grows with the breadth of the change.")
    d.rows("A matched pilot tests speed and promise reliability together",[
        ("Weeks 1–2","Confirm the delay with shipment scan data. Match comparable seller or pickup-day groups."),
        ("Weeks 3–6","Randomize operating groups where possible. Keep the promise policy fixed and follow them through delivery."),
        ("Success and guardrails","Improve late rate and actual P90. Monitor freight, cancellations, response coverage and missing scans."),
        ("Decision at review","Measure effects and uncertainty. Check lane mix and promise length before expanding or stopping."),
    ],"Assign treatment at the smallest operational group where a pickup or transit change can be isolated, such as seller by pickup day. Define a relevant comparison, baseline and minimum effect in advance. Track intention-to-treat results and monitor missing outcomes in both arms. If late rate rises, investigate measurement and mix before interpreting either an operational benefit or a failure.")
    d.cards("The same measures support SLA and service analytics",[
        ("SLA clock","Define the start, due date and completion event. Track overdue open work alongside completed late work."),
        ("Service queue","Rank cases by severity, volume and capacity. Measure results at the number of cases staff can handle."),
        ("Feedback loop","Record the reason, owner, action and resolution. Link the actions back to the original orders."),
    ],"This structure transfers to customer service tickets and SLA tracking. Define the grain and due-date rules before computing a rate. Separate event initiation from outcome resolution. Rank the workload with a metric that fits staffing and log enough evidence to evaluate whether follow-up caused a change. Compare cohorts only after confirming that their clocks and missing outcomes are comparable.")

    previews=[
        ("The executive view sets the operating context","preview_executive.png","Slice workload, merchandise value, delivery and ratings with the same filters."),
        ("The delivery view narrows the lane shortlist","preview_delivery.png","Compare actual days, promise and late volume before selecting a lane."),
        ("The customer view narrows the quality audit","preview_customer.png","Cross-check category sample sizes, review signals and unknown attribution."),
    ]
    for heading,name,caption in previews:
        p=ROOT/"excel"/name
        if p.is_file():
            d.screenshot(heading,p,caption,
                f"{caption} This shows the default historical view. Open the workbook and pick a month, state or category to recompute the filtered measures. Check the displayed counts and denominators before comparing groups. The workbook and this slide use the shared database. The Definitions sheet specifies eligibility.")
        elif not draft:
            raise FileNotFoundError(p)

    stage_rows=m["stages"]
    chart=grouped("appendix_delivery_stages",[f"{r['stage']} (n={num(r['n'])})" for r in stage_rows],
        [("P50",[r["p50_days"] for r in stage_rows]),("P90",[r["p90_days"] for r in stage_rows])],"Elapsed days · complete cases")
    am=next(r for r in m["states"] if r["customer_state"]=="AM")
    d.finding("The long tail remains after restricting to complete cases",chart,
        f"AM averaged {am['avg_actual_days']:.1f} actual days and {am['avg_promised_days']:.1f} promised.",
        f"Track actual days beside AM’s {rate(am,'late_rate','late_orders','late_n')} late rate.",
        "Show why an on-time rate can improve without operational speed improving. In the stage plot the same good-event cohort backs all three stages. The median is a typical shipment, and the 90th percentile makes the slower tail visible. Compare similar shipments and check whether pacing, deadlines or measurement creates the difference.",
        "DuckDB  /  delivery_stage_complete, delivery_state")

    d.rows("The audit records the joins and excluded observations",[
        ("Coverage",f"{num(scope['text_n'])} orders have selected review text. {num(scope['unrated'])} are unrated within the reporting window."),
        ("Keys","Order, item, review and payment key rules are recorded. One-to-many inputs roll up before joining."),
        ("Timing","Stage durations require valid timestamp pairs. Lateness uses calendar dates and scoped delivered orders."),
        ("Limitations","Historical review-heavy sample. Financial adjustments, operational costs, carrier scans and returns require more records."),
    ],"Start with the grain and show the sequence of reconciled counts. Distinct orders must stay constant after left joins to rollups. The raw quality log profiles nulls, duplicates and timestamp exceptions. This appendix explains why the forecast, retrospective delivery, ratings and raw counts use different denominators. The exported model diagram and SQL allow this to be audited.",section="APPENDIX")

    d.rows("The KPI rules use the same DuckDB snapshot as Excel",[
        ("Merchandise value","Item prices in BRL by purchase date. Freight and financial adjustments are outside the metric."),
        ("Late rate","Deliveries after their promised calendar date / delivered orders eligible for this date comparison."),
        ("Low-rating rate","Orders given 1–2 stars / rated orders. Category quality additionally requires eligible single-item orders."),
        ("Delay and time","Excess days are summed across late orders. P50 and P90 refer to eligible elapsed days."),
    ],"The workbook rollups keep additive numerators and denominators. Recompute ratios after filtering so that small groups do not carry the same influence as large groups. Time percentiles are computed from durations at the specified grain. A missing or impossible timestamp can reduce the metric denominator, so the source coverage and definitions are part of the interpretation.",section="APPENDIX")

    non=next(r for r in nlp if r["theme"]=="never_arrived")
    kw=next(r for r in m["nlp"] if r["theme"]=="never_arrived" and r["model"]=="Keywords")
    d.rows("Practical baselines determine how far each model goes",[
        ("Review NLP",f"Nonreceipt logistic P/R {pct(non['precision'])}/{pct(non['recall'])}, actual positives n={non['positives']}, flags n={non['predicted_n']}. Keyword F1 {kw['f1']:.2f}."),
        ("Clustering","Inspect size and stability by month. A multi-seller rule is easier to explain when it gives the same grouping."),
        ("Forecast",f"Same weekday vs Holt–Winters over {wd['n']} forecast days. Use MAE in orders/day and report BRL separately."),
        ("Checkout queue",f"Compare feature adds on {best['days']} temporal test days and up to 50 slots/day. Keep coverage visible."),
    ],"Each model has a decision-appropriate acceptance test. An NLP benchmark checks individual themes against manually tagged reviews. A cluster earns use if it is stable and adds something an observable rule cannot explain. Forecast and late-delivery tests keep the time direction intact. For a capacity-limited queue the correct metric is the count of true delays among the orders staff can review.",section="APPENDIX")
    chart=grouped("appendix_nlp_validation",[f"{title(r['theme'])} (positive n={r['positives']})" for r in nlp],
        [("Precision",[100*(r["precision"] or 0) for r in nlp]),("Recall",[100*(r["recall"] or 0) for r in nlp])],
        "TF-IDF and logistic regression  ·  later test %",False)
    d.finding("Theme detection needs per-label evaluation",chart,
        f"Manual test n={nlp[0]['test_n']}. Precision uses predicted tags. Recall uses human positives.",
        "Compare the keyword rule and logistic model on a naturally sampled batch before live routing.",
        "This plot shows how model performance varies across themes. The denominator shown next to the label is the number of actual positives in the hand-labeled held-out set. Predicted-tag counts are kept in DuckDB. Precision may differ in a queue with lower prevalence. A manually reviewed shadow trial is the next practical way to estimate routing effort and errors.",
        "DuckDB  /  ml_nlp_metrics  /  rare themes enriched in manual holdout")
    d.save()
    write_recommendations(m,l,stage,q,seller,unk,avoided,stars,quality_excess,risk_gain)
    print(f"Built {len(d.file.slides)} slides.")

def write_recommendations(m,l,s,q,seller,u,avoided,stars,q_excess,risk_gain):
    lane,cat=l["lane"],title(q["category"])
    text=f"""# Recommendations

| Action | Owner | Impact | Effort | Risk | Success metric | Timeline |
|---|---|---|---|---|---|---|
| Audit {lane} and test a targeted delivery-stage change | Logistics Ops | About {avoided:.1f} fewer late orders/month at a 20% relative reduction scenario | Medium, one lane lead and one analyst | Carrier-stage duration may reflect route mix and scan gaps | Late rate and actual P90 fall at fixed promise policy. Monitor freight, cancellation and scan coverage. | 2-week diagnosis and 4-week pilot |
| Audit the leading seller’s {cat.lower()} products and listings | Marketplace Quality | {num(q['on_time_low_n'])} observed low ratings. {q_excess:.1f} above pooled expectation screens for cases to inspect. | Low, targeted cases | Seller mix and ambiguous defect signals | Verified listing discrepancies or defects among audited cases. Track future low stars and returns. | 2-week audit and 4-week follow-up |
| Manually tag and route a small Portuguese review queue | CX Ops | Reveal reasons for the cases with sufficient text | Low | Unknown is {rate(u,'share','orders','n')}. Rare theme precision is uncertain. | Tag agreement, correct routing, unknown share and minutes per case | 2-week manual trial |
| Shadow-test the basic checkout queue | Logistics Analytics | {risk_gain:+.2f} extra identified late orders/day vs FIFO historically | Low to test | Gain varies by month. Daily ranking requires the complete day’s queue. | True late cases captured per day, coverage and wasted slots | 2–4 weeks with current data |

## Evidence and conditions

**Delivery.** {lane} has {num(l['excess_late_days'])} excess days and {rate(l,'late_rate','late_orders','late_n')} late. Its longest stage P90 is {s['p90_days']:.1f} days for {s['stage'].lower()} (n={num(s['n'])}). Compare same-origin alternatives and verify carrier scans before changing routing. Actual time and promised time can move independently.

**Quality.** {cat} has {rate(q,'on_time_low_rate','on_time_low_n','on_time_rated_n')} low-star ratings in the eligible on-time cohort and {rate(q,'all_low_rate','all_low_n','all_rated_n')} when late deliveries are included. The leading seller has {num(seller['low_n'])} of the on-time low ratings in {num(seller['n'])} orders. Listing mismatch, packaging and product mix need direct inspection and return reasons.

**Reviews.** Text supports triage for a subset of cases. Late arrival, nonreceipt and item complaints can co-occur. Unknown remains a valid answer. Recheck the rubric and model on a new naturally sampled set before automating decisions.

**Clustering and forecast.** Multi-seller segmentation offers an observable operating flag. The unstable month and small cluster are reasons to keep k-means exploratory. The historical daily forecast helps test methodology. Modern workforce allocations need complete current orders, promotion dates and outcomes.

**Checkout.** Test the basic model in shadow mode using current operational intake. August drives much of the historical gain. Additive geography, history and holiday features face the same business hurdle. Monitor unresolved and canceled records outside the retrospective delivery cohort.

## Arithmetic and pilot

{num(l['late_orders'])} late orders × 20% relative reduction ÷ {m['scope'][0]['months']} observed months = {avoided:.2f} avoided late orders/month if volume remains comparable. Applying the observed late-versus-on-time rated-order gap on that lane to the avoided orders gives {stars:.2f} fewer low ratings/month as a scenario. The relationship must hold in a controlled pilot for this estimate to transfer.

{num(q['on_time_low_n'])} observed low ratings − {num(q['on_time_rated_n'])} rated orders × the pooled rate gives {q_excess:.1f} excess low ratings against the described benchmark.

Randomize comparable seller-by-pickup-day groups where practical. Pre-register the change, units, expected effect and guardrails. Use assignment as the basis for analysis, wait until outcomes mature, and measure late rate and actual P90 with scan completeness. If the late rate rises, pause expansion and check promise length, group balance, coverage and realized stage times. Update the priority if current unsampled order or return data changes the picture.

Defer broad routing or promise changes, automated assignment of blame, and mass delisting. Profit, return rates and the true cost of delay require financial, support and carrier records.

Source queries and chart values are in outputs/slide_metric_trace.json.
"""
    (ROOT/"docs/recommendations.md").write_text(text,encoding="utf-8")
