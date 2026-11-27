"""Build the DuckDB facts, dimensions, quality checks and shared metric tables."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
for target in (ROOT / ".runtime-duckdb", ROOT / ".runtime"):
    if target.is_dir():
        sys.path.insert(0, str(target))
import duckdb

SOURCES = {
    "orders": ("olist_orders_dataset.csv", "order_id", "One placed order"),
    "order_items": ("olist_order_items_dataset.csv", "order_id, order_item_id", "One numbered order item"),
    "order_payments": ("olist_order_payments_dataset.csv", "order_id, payment_sequential", "One payment row within an order"),
    "order_reviews": ("olist_order_reviews_dataset.csv", "order_id, review_id", "One submitted review record within an order"),
    "customers": ("olist_customers_dataset.csv", "customer_id", "One order-scoped customer address record"),
    "sellers": ("olist_sellers_dataset.csv", "seller_id", "One seller"),
    "products": ("olist_products_dataset.csv", "product_id", "One product"),
    "geolocation": ("olist_geolocation_dataset.csv", "geolocation_zip_code_prefix", "One observed coordinate record for a ZIP prefix"),
    "category_translation": ("product_category_name_translation.csv", "product_category_name", "One translated Portuguese category"),
}
INT, TIMESTAMP, MONEY = "INTEGER", "TIMESTAMP", "DECIMAL(18,2)"
TYPES = {
    "orders": {
        name: TIMESTAMP
        for name in ("order_purchase_timestamp", "order_approved_at", "order_delivered_carrier_date",
                     "order_delivered_customer_date", "order_estimated_delivery_date")
    },
    "order_items": {"order_item_id": INT, "shipping_limit_date": TIMESTAMP, "price": MONEY, "freight_value": MONEY},
    "order_payments": {"payment_sequential": INT, "payment_installments": INT, "payment_value": MONEY},
    "order_reviews": {"review_score": INT, "review_creation_date": TIMESTAMP, "review_answer_timestamp": TIMESTAMP},
    "products": {
        name: INT for name in ("product_name_lenght", "product_description_lenght", "product_photos_qty",
                               "product_weight_g", "product_length_cm", "product_height_cm", "product_width_cm")
    },
    "geolocation": {"geolocation_lat": "DOUBLE", "geolocation_lng": "DOUBLE"},
}
EXPORTS = (
    "join_audit", "null_join_keys", "order_gap_audit", "review_coverage", "purchase_coverage", "kpi_daily",
    "kpi_overview", "kpi_executive", "kpi_monthly", "order_status_summary", "delivery_state", "delivery_lane",
    "delivery_route_type", "delivery_stage", "delivery_stage_complete", "delivery_state_stage", "delivery_lane_stage",
    "delivery_lane_monthly", "rating_delivery", "rating_delay_bins", "rating_rival_category", "rating_rival_summary",
    "product_quality", "product_concentration", "product_seller_concentration", "join_inflation_example",
    "lane_rj_mg_matched_seller", "lane_rj_mg_matched_month", "lane_rj_rating", "review_rule_sensitivity",
)


def ensure_data(root: Path, archive: Path | None) -> None:
    data = root / "data"
    data.mkdir(parents=True, exist_ok=True)
    missing = [f for f, _, _ in SOURCES.values() if not (data / f).exists()]
    if not missing:
        return
    archive = archive or root.parent / "archive.zip"
    if not archive.exists():
        raise FileNotFoundError(f"Put the Olist archive at {archive} or the nine CSVs in {data}")
    with zipfile.ZipFile(archive) as source:
        for filename in missing:
            (data / filename).write_bytes(source.read(filename))


def load_csvs(conn, root):
    conn.execute("CREATE SCHEMA IF NOT EXISTS raw")
    for name, (filename, _, _) in SOURCES.items():
        types = TYPES.get(name, {})
        cast_fields = ", ".join(f"CAST({key} AS {kind}) AS {key}" for key, kind in types.items())
        projection = f"* REPLACE ({cast_fields})" if cast_fields else "*"
        conn.execute(f"""
            CREATE OR REPLACE TABLE raw.{name} AS
            SELECT {projection}
            FROM read_csv(?, header = true, all_varchar = true)
        """, [str(root / "data" / filename)])
        print(f"Loaded {name}", flush=True)


def validate_joins(conn):
    counts = conn.execute("SELECT rows, distinct_orders FROM join_audit ORDER BY stage").fetchall()
    assert len(set(counts[:6])) == 1
    assert counts[-1][0] == counts[-1][1]
    for name, keys in [
        ("dim_customer", "customer_id"), ("dim_seller", "seller_id"), ("dim_product", "product_id"),
        ("dim_date", "calendar_date"), ("fact_order_items", "order_id, order_item_id"),
        ("fact_orders", "order_id"),
    ]:
        tally = conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        distinct = conn.execute(f"SELECT count(*) FROM (SELECT DISTINCT {keys} FROM {name})").fetchone()[0]
        assert tally == distinct, name
    a, b, c, price_a, price_b = conn.execute("""
        SELECT (SELECT count(*) FROM raw.order_items),
               (SELECT count(*) FROM order_items_enriched),
               (SELECT sum(item_count) FROM fact_orders),
               (SELECT sum(price) FROM raw.order_items),
               (SELECT sum(item_value) FROM fact_orders)
    """).fetchone()
    assert a == b == c, (a, b, c)
    assert price_a == price_b, (price_a, price_b)


def build(root: Path = ROOT, archive: Path | None = None) -> None:
    ensure_data(root, archive)
    for subdir in ("outputs", "docs"):
        (root / subdir).mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(root / "outputs" / "olist.duckdb")) as conn:
        conn.execute("SET threads = 4")
        conn.begin()
        try:
            load_csvs(conn, root)
            conn.execute((root / "sql" / "queries.sql").read_text(encoding="utf-8-sig"))
            validate_joins(conn)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        print("Order and star grains reconcile", flush=True)
        for name in EXPORTS:
            conn.table(name).write_csv(str(root / "outputs" / f"{name}.csv"), header=True)
        print("Executive KPI row:", conn.execute("SELECT * FROM kpi_executive").fetchone(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    build(ROOT, args.archive)

