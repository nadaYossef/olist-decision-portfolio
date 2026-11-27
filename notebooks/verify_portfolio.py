
"""Independently reconcile public-facing metrics from the raw CSVs."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
import csv
import datetime as dt
import json
import math

import duckdb
import numpy as np

ROOT = Path(__file__).resolve().parents[1]

def raw(name):
    with (ROOT/"data"/f"olist_{name}_dataset.csv").open(encoding="utf-8",newline="") as file:
        yield from csv.DictReader(file)

def timestamp(string):
    return dt.datetime.fromisoformat(string) if string else None

def elapsed(start,end):
    return (end-start).total_seconds()/86400 if start and end and end>=start else None

def validate():
    orders = {r["order_id"]:r for r in raw("orders")}
    customers = {r["customer_id"]:r for r in raw("customers")}
    sellers = {r["seller_id"]:r for r in raw("sellers")}
    items_counts = Counter()
    payment_counts = Counter()
    item_cents = Counter()
    seller_for_order = {}
    for r in raw("order_items"):
        oid = r["order_id"]
        items_counts[oid] += 1
        item_cents[oid] += int(Decimal(r["price"])*100)
        seller_for_order.setdefault(oid,set()).add(r["seller_id"])
    for r in raw("order_payments"):
        payment_counts[r["order_id"]] += 1
    reviewed = set()
    text = set()
    for r in raw("order_reviews"):
        if r["review_score"]:
            reviewed.add(r["order_id"])
        if r["review_comment_title"].strip() or r["review_comment_message"].strip():
            text.add(r["order_id"])

    scopes = {k:r for k,r in orders.items() if "2017-01" <= r["order_purchase_timestamp"][:7] <= "2018-08"}
    dates, actuality, late = Counter(), [], []
    all_lane_metrics = {}
    all_state_metrics = {}
    placed_status = Counter()
    for oid,r in scopes.items():
        p = timestamp(r["order_purchase_timestamp"])
        a = timestamp(r["order_delivered_customer_date"])
        e = timestamp(r["order_estimated_delivery_date"])
        dates[r["order_purchase_timestamp"][:10]] += 1
        placed_status[r["order_status"]] += 1
        if r["order_status"] != "delivered" or not a or a < p:
            continue
        actuality.append(elapsed(p,a))
        if e and e.date() >= p.date():
            delta = (a.date()-e.date()).days
            late.append(delta)
            state=customers[r["customer_id"]]["customer_state"]
            all_state_metrics.setdefault(state,[]).append(delta)
            sellers_seen=seller_for_order.get(oid,set())
            if len(sellers_seen)==1:
                source=sellers[next(iter(sellers_seen))]["seller_state"]
                all_lane_metrics.setdefault((source,state),[]).append(delta)

    with duckdb.connect(str(ROOT/"outputs/olist.duckdb"),read_only=True) as con:
        def v(q): return con.execute(q).fetchone()[0]
        assert v("select count(*) from fact_orders")==len(orders)
        assert v("select count(distinct order_id) from fact_orders")==len(orders)
        assert v("select count(*) from fact_order_items")==sum(items_counts.values())
        assert v("select count(*) from reporting_orders")==len(scopes)
        examples = sorted(oid for oid in scopes if items_counts[oid]==payment_counts[oid]==2)
        example = examples[0]
        assert con.execute("select count(*) from fact_orders where order_id=?",[example]).fetchone()[0]==1
        # Check native output cohorts with table columns specified by the reporting schema.
        assert v("select sum(late_n) from delivery_state")==len(late)
        assert v("select sum(late_orders) from delivery_state")==sum(d>0 for d in late)
        assert v("select sum(excess_late_days) from delivery_state")==sum(max(d,0) for d in late)
        assert v("select sum(delivery_n) from delivery_state")==len(actuality)
        for s, count, lates, burden in con.execute("select customer_state,late_n,late_orders,excess_late_days from delivery_state").fetchall():
            vals=all_state_metrics.get(s,[])
            assert (count,lates,burden)==(len(vals),sum(d>0 for d in vals),sum(max(d,0) for d in vals))
        assert v("select sum(late_n) from delivery_lane")==sum(len(values) for values in all_lane_metrics.values())
        assert v("select sum(late_orders) from delivery_lane")==sum(d>0 for values in all_lane_metrics.values() for d in values)

    evidence = {
        "raw_orders":len(orders), "raw_items":sum(items_counts.values()),"raw_payment_rows":sum(payment_counts.values()),
        "raw_unique_people":len({r["customer_unique_id"] for r in customers.values()}),
        "raw_score_no_text":len((reviewed & set(orders))-text), "raw_no_linked_score":len(set(orders)-reviewed),
        "scope_orders":len(scopes), "scope_merchandise_brl":sum(item_cents[o] for o in scopes)/100,
        "eligible_delivered":len(actuality), "average_actual_days":float(np.mean(actuality)),
        "p90_actual_days":float(np.quantile(actuality,.9)), "late_n":len(late),"late_count":sum(d>0 for d in late),
        "late_days":sum(max(d,0) for d in late), "two_item_two_payment_order":example,
        "two_by_two_examples":len(examples),"status_counts":dict(placed_status),
        "verified":"Distinct fact orders, item fact rows, time cohort counts, full state denominators and numerators and excess days, single-seller lane totals, and known inflated-join example"
    }
    (ROOT/"outputs"/"independent_reconciliation.json").write_text(json.dumps(evidence,indent=2),encoding="utf-8")
    print(json.dumps(evidence,indent=2))

if __name__=="__main__":
    validate()
