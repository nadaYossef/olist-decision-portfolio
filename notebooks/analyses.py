"""Rebuild the Olist model analyses, SQL result tables and CSV exports."""
from pathlib import Path
import argparse
import json
import os
import sys
import warnings

ROOT = Path(__file__).resolve().parents[1]
runtime = ROOT / (".runtime314" if sys.version_info[:2] == (3, 14) else ".runtime")
if runtime.is_dir():
    sys.path.insert(0, str(runtime))
if sys.version_info[:2] == (3, 12) and (ROOT / ".runtime-duckdb").is_dir():
    sys.path.insert(0, str(ROOT / ".runtime-duckdb"))
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")

import duckdb
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import adjusted_rand_score, precision_recall_fscore_support, silhouette_score
from sklearn.multiclass import OneVsRestClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from statsmodels.tsa.holtwinters import ExponentialSmoothing
from statsmodels.tools.sm_exceptions import ConvergenceWarning
from review_sampling import THEMES, CODE, add_text, keyword_flags, normalized, load_reviews, sample_review

DB = ROOT / "outputs" / "olist.duckdb"
OUT = ROOT / "outputs"
SUPPORT = ROOT / "notebooks"
LATE_LABELS = ["Delivery signal", "Product signal", "Both signals", "Unknown"]


def review_experiment(db):
    raw = db.sql("SELECT * FROM raw.order_reviews").df()
    sample = sample_review(load_reviews(raw))
    hand = pd.read_csv(SUPPORT / "review_annotation_sample.csv", parse_dates=["date"])
    keys = ["sample_id", "order_id", "split", "text"]
    pd.testing.assert_frame_equal(sample[keys].reset_index(drop=True), hand[keys].reset_index(drop=True))
    annotation = (SUPPORT / "review_labels.txt").read_text(encoding="utf-8").split()
    assert len(sample) == len(annotation) == 300
    assert sample["order_id"].is_unique
    train = sample["split"].eq("train")
    assert sample.loc[train, "date"].max() < sample.loc[~train, "date"].min()
    sample["annotation"] = annotation
    y = np.array([[int(code in tag) for code in CODE] for tag in annotation])
    assert np.all((y[train].sum(0) > 0) & (y[~train].sum(0) > 0))
    for j, theme in enumerate(THEMES):
        sample[theme] = y[:, j]

    pipeline = make_pipeline(
        TfidfVectorizer(preprocessor=normalized, ngram_range=(1, 2), sublinear_tf=True),
        OneVsRestClassifier(LogisticRegression(C=2.0, class_weight="balanced", max_iter=800))
    )
    pipeline.fit(sample.loc[train, "text"], y[train])
    test_text = sample.loc[~train, "text"]
    key_predict = np.array(test_text.map(keyword_flags).tolist())
    lr_predict = pipeline.predict(test_text)
    scores = []
    metrics_test = y[~train]
    predictions = sample.loc[~train].copy()
    for method, pred in [("Keywords", key_predict), ("TF-IDF + logistic", lr_predict)]:
        precision, recall, f1, support = precision_recall_fscore_support(
            metrics_test, pred, average=None, zero_division=0
        )
        for j, theme in enumerate(THEMES):
            scores.append({
                "model": method, "theme": theme, "precision": precision[j],
                "recall": recall[j], "f1": f1[j], "positives": int(support[j]), "test_n": len(pred),
                "predicted_n": int(pred[:, j].sum()),
                "true_positive": int((pred[:, j] * metrics_test[:, j]).sum()),
            })
            predictions[f"{'keyword' if method == 'Keywords' else 'logistic'}_{theme}"] = pred[:, j]

    orders = add_text(db.sql("""
        SELECT order_id, review_score, review_comment_title, review_comment_message,
               review_answer_ts, is_late, is_low_rating, order_status, in_reporting_window,
               category, item_count
        FROM fact_orders
    """).df())
    flags = pd.DataFrame(orders["text"].map(keyword_flags).tolist(), columns=THEMES, index=orders.index)
    orders = pd.concat([orders, flags], axis=1)
    low = orders["is_low_rating"].fillna(0).astype(bool)
    delivery_text = orders["late_delivery"].eq(1) | orders["never_arrived"].eq(1)
    delivery = orders["is_late"].fillna(0).eq(1) | delivery_text
    product = orders["wrong_item"].eq(1) | orders["defective"].eq(1) | orders["description_mismatch"].eq(1)
    orders["attribution"] = np.select(
        [~low, delivery & product, delivery, product],
        ["Not low-rated", "Both signals", "Delivery signal", "Product signal"],
        default="Unknown"
    )
    orders["attribution_text_only"] = np.select(
        [~low, delivery_text & product, delivery_text, product],
        ["Not low-rated", "Both signals", "Delivery signal", "Product signal"],
        default="Unknown"
    )
    assert orders["order_id"].is_unique
    window = orders["in_reporting_window"]
    assert not orders.loc[orders["has_text"].eq(0), THEMES].to_numpy().any()
    assert sum(orders.loc[window, "attribution"].isin(LATE_LABELS)) == sum(low & window)

    attribution = []
    for cohort, selection in [("All low-rated", low & window), ("Written low-rated", low & window & orders["has_text"].eq(1))]:
        n = int(selection.sum())
        for definition, label in [("Recorded late or text cue", "attribution"), ("Text cues only", "attribution_text_only")]:
            for group in LATE_LABELS:
                count = int(orders.loc[selection, label].eq(group).sum())
                attribution.append({"cohort": cohort, "definition": definition, "attribution": group,
                                    "orders": count, "n": n, "share": count/n})
    customer_themes = []
    for mask, cohort in [(window & orders["has_text"].eq(1), "All written"),
                         (window & orders["has_text"].eq(1) & low, "Low-rated written"),
                         (window & orders["has_text"].eq(1) & low & orders["is_late"].eq(0) & orders["item_count"].eq(1),
                          "On-time single-item low-rated written")]:
        n = int(mask.sum())
        for theme in THEMES:
            count = int(orders.loc[mask, theme].sum())
            customer_themes.append({"cohort": cohort, "theme": theme, "orders": count, "n": n, "rate": count/n})
    return {
        "ml_review_orders": orders[["order_id", "review_score", "has_text", *THEMES, "attribution", "attribution_text_only"]],
        "ml_review_annotations": sample.drop(columns="text"),
        "ml_nlp_metrics": pd.DataFrame(scores),
        "ml_nlp_holdout": predictions.drop(columns="text"),
        "ml_attribution": pd.DataFrame(attribution),
        "ml_themes": pd.DataFrame(customer_themes),
    }


FEATURES = ["days_vs_promise", "freight_share", "item_count", "seller_count"]


def cluster_experience(db):
    d = db.sql("""
        SELECT order_id, purchase_date, purchase_month, order_status, item_count, seller_count,
               item_value, freight_value, days_vs_promise, is_late, is_low_rating
        FROM reporting_orders
    """).df()
    eligible = d["is_late"].notna() & (d["item_value"]+d["freight_value"]).gt(0) & d["item_count"].gt(0)
    d["freight_share"] = d["freight_value"] / (d["item_value"] + d["freight_value"])
    d["cluster"] = "Delivered without usable features"
    d.loc[~d["order_status"].eq("delivered"), "cluster"] = "Undelivered"
    d.loc[d["order_status"].eq("canceled"), "cluster"] = "Canceled"
    d.loc[d["order_status"].eq("unavailable"), "cluster"] = "Unavailable"
    base = eligible & d["purchase_date"].lt("2018-06-01")
    features = d.loc[eligible, FEATURES].astype(float)
    bounds = features.loc[base[eligible]].quantile([0.005, 0.995])
    feature_data = features.clip(bounds.loc[0.005], bounds.loc[0.995], axis=1)
    train = feature_data.loc[base[eligible]]
    scaler = StandardScaler().fit(train)
    train_x = scaler.transform(train)
    sample_x = scaler.transform(
        train.sample(n=min(2500, len(train)), random_state=64)
    )
    # Compare solutions on separation and minimum usable cluster size.
    compare = []
    fitted = {}
    for k in range(2, 7):
        model = KMeans(n_clusters=k, n_init=10, random_state=64).fit(train_x)
        occupancy = np.bincount(model.labels_, minlength=k) / len(train)
        compare.append({"k": k, "silhouette": silhouette_score(sample_x, model.predict(sample_x)),
                        "min_cluster_share": min(occupancy), "inertia": model.inertia_, "train_n": len(train),
                        "silhouette_n": len(sample_x)})
        fitted[k] = model
    grid = pd.DataFrame(compare)
    feasible = grid[grid["min_cluster_share"] >= .03]
    eligible_grid = feasible if len(feasible) else grid
    k = int(eligible_grid.sort_values(["silhouette", "k"], ascending=[False, True]).iloc[0]["k"])
    grid["selected"] = grid["k"].eq(k)
    model = fitted[k]
    order_index = np.argsort(model.cluster_centers_[:, 0])
    by_delay = {cluster: position + 1 for position, cluster in enumerate(order_index)}
    d.loc[eligible, "cluster"] = [f"C{by_delay[label]}" for label in model.predict(scaler.transform(feature_data))]
    profiles = d.groupby("cluster", observed=True).agg(
        orders=("order_id", "size"), rated=("is_low_rating", "count"), low=("is_low_rating", "sum"),
        eligible_delivery=("is_late", "count"), late=("is_late", "sum"),
        median_days_vs=("days_vs_promise", "median"), median_freight_share=("freight_share", "median"),
        mean_items=("item_count", "mean"), mean_sellers=("seller_count", "mean")
    ).reset_index()
    profiles["low_rate"] = profiles["low"] / profiles["rated"].replace(0, np.nan)
    profiles["late_rate"] = profiles["late"] / profiles["eligible_delivery"].replace(0, np.nan)
    stability = []
    monthly = d[eligible & ~base].groupby("purchase_month", observed=True).groups
    for month, idx in monthly.items():
        z = scaler.transform(feature_data.loc[idx])
        label = model.predict(z)
        local = KMeans(n_clusters=k, n_init=10, random_state=64).fit_predict(z)
        stability.append({
            "purchase_month": month, "n": len(idx), "adjusted_rand": adjusted_rand_score(label, local),
            "silhouette_fixed": silhouette_score(z, label, sample_size=min(2000,len(z)), random_state=64)
                                if len(set(label)) > 1 else np.nan,
        })
    assert len(d) == int(profiles["orders"].sum())
    return {"ml_cluster_selection": grid, "ml_cluster_profiles": profiles,
            "ml_cluster_stability": pd.DataFrame(stability),
            "ml_cluster_orders": d[["order_id", "cluster"]]}


def forecast_orders(db):
    daily = db.sql("""
        SELECT calendar_date, orders, item_value::DOUBLE AS merchandise_brl
        FROM kpi_daily WHERE in_reporting_window ORDER BY calendar_date
    """).df().set_index("calendar_date").asfreq("D")
    assert daily.notna().all().all()
    # Nonoverlapping seven-day windows. Each origin uses every prior day.
    origins = pd.date_range("2018-06-24", "2018-08-19", freq="W-SUN")
    out = []
    for series in daily:
        values = daily[series].astype(float)
        for origin in origins:
            train = values.loc[:origin]
            target = pd.date_range(origin+pd.Timedelta(days=1), periods=7)
            baseline = train.tail(7).to_numpy()
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ConvergenceWarning)
                fitted = ExponentialSmoothing(train, trend="add", damped_trend=True, seasonal="add",
                                              seasonal_periods=7, initialization_method="estimated").fit(
                                                  method="least_squares")
            converged = not any(isinstance(w.message, ConvergenceWarning) for w in caught)
            estimates = np.asarray(fitted.forecast(7)).clip(min=0)
            for horizon, date in enumerate(target, start=1):
                out.append({"series": series, "origin": origin, "date": date, "horizon": horizon,
                            "actual": float(values.loc[date]), "same_weekday": baseline[horizon-1],
                            "holt_winters": estimates[horizon-1], "fit_converged": converged})
    backtest = pd.DataFrame(out)
    metrics = []
    for series, rows in backtest.groupby("series"):
        for method in ("same_weekday", "holt_winters"):
            metrics.append({
                "series": series, "method": method, "mae": float((rows["actual"] - rows[method]).abs().mean()),
                "n": len(rows), "origins": rows["origin"].nunique(),
                "first_date": rows["date"].min(), "last_date": rows["date"].max(),
                "converged_fits": len(origins) if method == "same_weekday" else rows.loc[rows["fit_converged"], "origin"].nunique(),
            })
    assert len(backtest) == len(origins)*7*2
    return {"ml_forecast_metrics": pd.DataFrame(metrics), "ml_forecast_daily": backtest}


# National holidays classified as such in Brazilian federal Portarias 369/2016
# (2017) and 468/2017 (2018). Optional closure dates are excluded.
NATIONAL_HOLIDAYS = [
    "2017-01-01", "2017-04-14", "2017-04-21", "2017-05-01", "2017-09-07", "2017-10-12",
    "2017-11-02", "2017-11-15", "2017-12-25", "2018-01-01", "2018-03-30", "2018-04-21",
    "2018-05-01", "2018-09-07", "2018-10-12", "2018-11-02", "2018-11-15", "2018-12-25",
]


def checkout_geo(db):
    # One robust coordinate pair per five-digit prefix, with gross outliers clipped
    # by exclusion. This is a geographic proxy, not a shipment itinerary.
    g = db.sql("""
        WITH valid AS (
            SELECT lpad(geolocation_zip_code_prefix::VARCHAR, 5, '0') AS zip,
                   geolocation_lat::DOUBLE AS lat, geolocation_lng::DOUBLE AS lng
            FROM raw.geolocation
            WHERE geolocation_lat::DOUBLE BETWEEN -35 AND 6
              AND geolocation_lng::DOUBLE BETWEEN -74 AND -30
        )
        SELECT zip, median(lat) AS lat, median(lng) AS lng, count(*) AS geographic_records
        FROM (SELECT DISTINCT zip, lat, lng FROM valid)
        GROUP BY zip
    """).df()
    assert g["zip"].is_unique
    return g


def seller_late_features(orders, sellers):
    """Generate past-only seller rates for each of an order's sellers."""
    usable = orders.dropna(subset=["seller_id", "delivery_ts", "is_late"])
    histories = {}
    for seller, hist in usable.groupby("seller_id", observed=True):
        hist = hist.sort_values("delivery_ts")
        events = hist["delivery_ts"].to_numpy(dtype="datetime64[ns]")
        cumulative_late = np.r_[0, np.cumsum(hist["is_late"].to_numpy(dtype=int))]
        histories[seller] = events, cumulative_late
    seller_rates = np.full(len(sellers), np.nan)
    hist_sizes = np.full(len(sellers), np.nan)
    for seller, idx in sellers.groupby("seller_id", observed=True).groups.items():
        if seller not in histories:
            continue
        events, late_sum = histories[seller]
        checkouts = sellers.loc[idx, "purchase_ts"].to_numpy(dtype="datetime64[ns]")
        earliest = checkouts - np.timedelta64(30, "D")
        start = np.searchsorted(events, earliest, side="left")
        stop = np.searchsorted(events, checkouts, side="left")
        n = stop-start
        history_rate = np.divide(late_sum[stop]-late_sum[start], n,
                                 out=np.full(len(n), np.nan), where=n > 0)
        seller_rates[idx] = history_rate
        hist_sizes[idx] = n
        prior = stop > 0
        assert np.all(events[stop[prior]-1] < checkouts[prior])
    return seller_rates, hist_sizes


def checkout_features(db):
    orders = db.sql("""
        SELECT order_id, purchase_ts, purchase_date, item_count, seller_count, seller_id, promised_days,
               is_late, delivery_ts
        FROM fact_orders
        WHERE purchase_ts IS NOT NULL
    """).df()
    assert orders["order_id"].is_unique
    assert orders["purchase_ts"].notna().all()
    geo = checkout_geo(db)
    legs = db.sql("""
        SELECT DISTINCT i.order_id, i.seller_id, a.purchase_ts,
               lpad(s.seller_zip_code_prefix::VARCHAR, 5, '0') AS seller_zip,
               lpad(c.customer_zip_code_prefix::VARCHAR, 5, '0') AS customer_zip
        FROM fact_order_items i
        JOIN fact_orders a USING (order_id)
        JOIN dim_customer c USING (customer_id)
        JOIN dim_seller s ON i.seller_id=s.seller_id
        WHERE a.purchase_ts IS NOT NULL
    """).df()
    assert not legs.duplicated(["order_id", "seller_id"]).any()
    initial_legs = len(legs)
    for who in ["customer", "seller"]:
        z = geo[["zip","lat","lng"]].rename(columns={c: f"{who}_{c}" for c in ("zip", "lat", "lng")})
        legs = legs.merge(z, on=f"{who}_zip", how="left", validate="many_to_one")
        assert len(legs) == initial_legs
    from_lat, to_lat, from_lng, to_lng = [np.radians(legs[c]) for c in
                                          ["seller_lat", "customer_lat", "seller_lng", "customer_lng"]]
    p = np.sin((to_lat-from_lat)/2)**2 + np.cos(from_lat)*np.cos(to_lat)*np.sin((to_lng-from_lng)/2)**2
    legs["distance_km"] = 6371 * 2 * np.arcsin(np.sqrt(p.clip(0, 1)))
    legs["seller_recent_rate"], legs["seller_recent_n"] = seller_late_features(orders, legs)
    per_order = legs.groupby("order_id", observed=True).agg(
        max_distance_km=("distance_km", "max"), distance_links=("distance_km", "count"),
        seller_recent_rate=("seller_recent_rate", "max"), seller_recent_n=("seller_recent_n", "max")
    )
    checkout = orders.merge(per_order, on="order_id", how="left", validate="one_to_one")
    assert len(checkout) == len(orders) and checkout["order_id"].is_unique
    shopping_date = checkout["purchase_date"].to_numpy(dtype="datetime64[D]")
    holidays = np.array(NATIONAL_HOLIDAYS, dtype="datetime64[D]")
    time_to_holiday = (holidays[None, :] - shopping_date[:, None]).astype(int)
    checkout["nearest_national_holiday_days"] = np.abs(time_to_holiday).min(axis=1)
    checkout["holiday_in_next_7_days"] = ((time_to_holiday >= 0) & (time_to_holiday <= 7)).any(axis=1).astype(int)
    return checkout


def late_queue(db):
    checkout = checkout_features(db)
    train = checkout.loc[
        checkout["purchase_date"].between("2017-01-01","2018-04-30")
        & checkout["delivery_ts"].lt("2018-06-01")
        & checkout["is_late"].notna()
    ].copy()
    test = checkout.loc[checkout["purchase_date"].between("2018-06-01","2018-08-31")].copy()
    assert train["purchase_ts"].max() < test["purchase_ts"].min()
    assert train["delivery_ts"].max() < test["purchase_ts"].min()
    check = test[["purchase_date", "purchase_ts", "order_id", "is_late"]].copy()
    check["confirmed_late"] = check["is_late"].eq(1).fillna(False).astype("int64")
    check["outcome_unknown"] = check["is_late"].isna().astype("int64")
    baseline = ["promised_days", "item_count", "seller_count"]
    dist = ["max_distance_km", "distance_links"]
    history = ["seller_recent_rate", "seller_recent_n"]
    calendar = ["nearest_national_holiday_days", "holiday_in_next_7_days"]
    model_features = [
        ("Checkout baseline", baseline),
        ("+ distance", baseline+dist),
        ("+ seller history", baseline+dist+history),
        ("+ holiday", baseline+dist+history+calendar),
    ]
    check["FIFO"] = 0.0
    for name, features in model_features:
        estimator = HistGradientBoostingClassifier(
            max_iter=120, max_depth=4, learning_rate=.06, min_samples_leaf=75,
            l2_regularization=2., early_stopping=False, random_state=91
        )
        estimator.fit(train[features].astype(float), train["is_late"].astype(int))
        check[name] = estimator.predict_proba(test[features].astype(float))[:, 1]

    days, preds, all_scores = [], [], []
    all_days = sorted(check["purchase_date"].unique())
    for name in ["FIFO"] + [m for m, _ in model_features]:
        ranked = check.sort_values(["purchase_date", name, "purchase_ts", "order_id"],
                                   ascending=[True,False,True,True]).copy()
        ranked["rank"] = ranked.groupby("purchase_date", observed=True).cumcount()+1
        ranked["alert"] = ranked["rank"].le(50).astype("int64")
        alerts = ranked.loc[ranked["alert"].eq(1)]
        assert alerts.groupby("purchase_date").size().max() <= 50
        assert all(alerts["rank"].le(50))
        counts = alerts.groupby("purchase_date").agg(alerts=("order_id", "size"),
                                                      true_late=("confirmed_late", "sum"),
                                                      unresolved_alerts=("outcome_unknown", "sum"))
        counts["model"] = name
        for date, row in counts.iterrows():
            days.append({"purchase_date": date, **row.to_dict()})
        n_alerts = len(alerts)
        captured = int(alerts["confirmed_late"].sum())
        preds.append({
            "model": name, "alerts": n_alerts, "true_late": captured, "precision": captured/n_alerts,
            "late_captured_per_day": captured/len(all_days), "days": len(all_days),
            "test_orders": len(test), "eligible_late": int(check["confirmed_late"].sum()),
            "unresolved_alerts": int(alerts["outcome_unknown"].sum()), "train_n": len(train),
            "train_late": int(train["is_late"].sum()), "test_labeled": int(check["is_late"].notna().sum()),
        })
        all_scores.append(pd.DataFrame({
            "model": name, "purchase_date": ranked["purchase_date"], "order_id": ranked["order_id"],
            "risk_score": ranked[name], "is_late": ranked["is_late"], "rank": ranked["rank"], "alert": ranked["alert"]
        }))
    return {"ml_late_metrics": pd.DataFrame(preds), "ml_late_daily": pd.DataFrame(days),
            "ml_late_predictions": pd.concat(all_scores, ignore_index=True)}


MAIN_TABLES = [
    "ml_nlp_metrics", "ml_attribution", "ml_themes", "ml_cluster_selection", "ml_cluster_profiles",
    "ml_cluster_stability", "ml_forecast_metrics", "ml_late_metrics"
]


def verify(db):
    # Each re-computation groups underlying records without the estimator or
    # published summary. These checks fail on any count or denominator drift.
    checks = []
    linked = db.sql("""
        SELECT count(*) orders, count(DISTINCT m.order_id) distinct_orders,
               count(*) FILTER (WHERE m.review_score IS DISTINCT FROM o.review_score) wrong_score,
               count(*) FILTER (WHERE CAST(m.has_text AS BOOLEAN) IS DISTINCT FROM o.has_review_text) wrong_text
        FROM fact_orders o FULL JOIN ml_review_orders m USING (order_id)
    """).fetchall()[0]
    n_orders = db.sql("SELECT count(*) FROM fact_orders").fetchall()[0][0]
    assert linked == (n_orders, n_orders, 0, 0), linked
    checks.append(f"Order-level review link: {linked[0]:,} rows and distinct orders; 0 conflicting scores or text flags.")
    nlp_diff = db.sql("""
        WITH long_input AS (
            SELECT model, theme, positives, predicted_n, true_positive, precision, recall
            FROM ml_nlp_metrics
        )
        SELECT count(*) FROM long_input
        WHERE abs(precision - CASE WHEN predicted_n=0 THEN 0 ELSE true_positive::DOUBLE/predicted_n END) > 1e-12
           OR abs(recall - CASE WHEN positives=0 THEN 0 ELSE true_positive::DOUBLE/positives END) > 1e-12
    """).fetchall()[0][0]
    assert nlp_diff == 0
    holdout = db.sql("""
        SELECT count(*), count(DISTINCT order_id), min(date), max(date) FROM ml_nlp_holdout
    """).fetchall()[0]
    assert holdout[:2] == (100,100)
    checks.append(f"Portuguese NLP: {holdout[0]} unique held-out rows, {holdout[2]:%d %b}–{holdout[3]:%d %b %Y}; precision and recall reconcile.")
    attrib_diff = db.sql("""
        WITH counts AS (
            SELECT m.attribution, count(*) orders
            FROM reporting_orders o JOIN ml_review_orders m USING(order_id)
            WHERE o.is_low_rating = 1 GROUP BY m.attribution
        )
        SELECT count(*) FROM ml_attribution a LEFT JOIN counts c USING(attribution)
        WHERE a.cohort='All low-rated' AND a.definition='Recorded late or text cue'
          AND a.orders IS DISTINCT FROM c.orders
    """).fetchall()[0][0]
    assert attrib_diff == 0
    checks.append("Attribution independently recounted on reporting low-star orders by label in SQL.")
    mismatch_rates = db.sql("""
        WITH check_data AS (
          SELECT c.cluster, count(*) orders, count(o.is_low_rating) rated, sum(o.is_low_rating) low
          FROM reporting_orders o JOIN ml_cluster_orders c USING(order_id) GROUP BY c.cluster
        )
        SELECT count(*) FROM ml_cluster_profiles p JOIN check_data c USING(cluster)
        WHERE p.orders<>c.orders OR p.rated<>c.rated OR p.low<>c.low
    """).fetchall()[0][0]
    assert mismatch_rates == 0
    checks.append("Cluster population and low-rating denominator reproduced by DuckDB, using order assignments and canonical ratings.")
    fc_diff = db.sql("""
        WITH m AS (
            SELECT series, avg(abs(actual-same_weekday)) AS baseline,
                   avg(abs(actual-holt_winters)) AS ets, count(*) AS n
            FROM ml_forecast_daily GROUP BY series
        )
        SELECT count(*) FROM ml_forecast_metrics f JOIN m USING(series)
        WHERE f.n <> m.n OR abs(f.mae - CASE WHEN f.method='holt_winters' THEN m.ets ELSE m.baseline END) > 1e-9
    """).fetchall()[0][0]
    assert fc_diff == 0
    checks.append("Rolling forecast MAEs reconciled by independent SQL over absolute daily forecast errors.")
    queue_diff = db.sql("""
        WITH independent AS (
            SELECT model, count(*) alerts, count(*) FILTER(WHERE is_late=1) true_late
            FROM ml_late_predictions WHERE rank<=50 GROUP BY model
        )
        SELECT count(*) FROM ml_late_metrics a JOIN independent b USING(model)
        WHERE a.alerts<>b.alerts OR a.true_late<>b.true_late
    """).fetchall()[0][0]
    assert queue_diff == 0
    checks.append("Top-50 checkout yield and alerts replicated in SQL by rank and observed outcome. Seller history is strictly past-only.")
    article = (ROOT / "sql" / "model_metric_checks.sql").read_text(encoding="utf-8")
    result = [db.execute(statement).df() for statement in db.extract_statements(article)]
    compare = [
        (0, "ml_themes", ["cohort", "theme"]),
        (1, "ml_attribution", ["cohort", "definition", "attribution"]),
        (2, "ml_nlp_metrics", ["model", "theme"]),
        (3, "ml_cluster_profiles", ["cluster"]),
        (6, "ml_late_metrics", ["model"]),
    ]
    for i, table, keys in compare:
        independent = result[i]
        published = db.sql(f"SELECT * FROM {table}").df()
        columns = [c for c in independent if c in published]
        independent = independent[columns].sort_values(keys).reset_index(drop=True)
        published = published[columns].sort_values(keys).reset_index(drop=True)
        if table == "ml_cluster_profiles":
            independent[["late", "low"]] = independent[["late", "low"]].fillna(0)
        pd.testing.assert_frame_equal(independent, published, check_dtype=False, atol=1e-9)
    checks.append("The nine SQL model metric and diagnostic statements executed independently. Five published summary tables reconcile on all shared fields.")
    return checks


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=DB)
    p.add_argument("--stage-only", action="store_true", help="Export CSV and staged DuckDB. Import later under exclusive lock.")
    p.add_argument("--publish-only", action="store_true", help="Load the completed staged tables into DuckDB, verify and publish summaries.")
    args = p.parse_args()
    stage = OUT / "model_staging.duckdb"
    if not args.publish_only:
        # Open read-only while models compute. Excel and deck builders can read too.
        with duckdb.connect(str(args.db), read_only=True) as db:
            tables = {}
            for analysis in (review_experiment, cluster_experience, forecast_orders, late_queue):
                print(f"Building {analysis.__name__}", flush=True)
                tables.update(analysis(db))
        with duckdb.connect(str(stage)) as db:
            for name, data in tables.items():
                db.register("stage_input", data)
                db.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM stage_input")
                db.unregister("stage_input")
            if args.stage_only:
                for name in tables:
                    export(db, name)
    if not args.stage_only:
        with duckdb.connect(str(args.db)) as db:
            stage_sql = str(stage).replace("'", "''")
            db.execute(f"ATTACH '{stage_sql}' AS model_stage (READ_ONLY)")
            table_names = [row[0] for row in db.sql("""
                SELECT table_name FROM information_schema.tables
                WHERE table_catalog='model_stage' AND table_name LIKE 'ml_%'
            """).fetchall()]
            assert all(name in table_names for name in MAIN_TABLES)
            db.begin()
            try:
                for name in table_names:
                    db.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM model_stage.{name}")
                checks = verify(db)
                db.commit()
            except BaseException:
                db.rollback()
                raise
            for name in table_names:
                export(db, name)
            summary = {name: json.loads(db.sql(f"SELECT * FROM {name}").df().to_json(orient="records", date_format="iso"))
                       for name in MAIN_TABLES}
            (OUT / "ml_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
            (ROOT / "docs" / "model_verification.md").write_text(
                "# Model verification\n\n" + "\n".join(f"- {line}" for line in checks) + "\n", encoding="utf-8"
            )
            print("\n".join(checks))
        stage.unlink(missing_ok=True)


def export(db, name):
    # Export from the persisted relation: consumers and workbook use its exact values.
    db.sql(f"SELECT * FROM {name}").df().to_csv(OUT / f"{name}.csv", index=False)


if __name__ == "__main__":
    main()

