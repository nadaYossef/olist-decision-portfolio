"""Profile every input and render the star-schema diagram from fixed table grains."""
from pathlib import Path

from run_sql import ROOT, SOURCES, TYPES, duckdb


def markdown_rows(rows):
    def display(value):
        return f"{value:,}" if isinstance(value, int) else str(value)
    return "\n".join("| " + " | ".join(map(display, row)) + " |" for row in rows)


def profile(conn, root=ROOT):
    shape, nulls, dates = [], [], []
    for name, (_, keys, grain) in SOURCES.items():
        source = f"raw.{name}"
        n = conn.execute(f"SELECT count(*) FROM {source}").fetchone()[0]
        unique_rows = conn.execute(f"SELECT count(*) FROM (SELECT DISTINCT * FROM {source})").fetchone()[0]
        distinct_keys = conn.execute(f"SELECT count(*) FROM (SELECT DISTINCT {keys} FROM {source})").fetchone()[0]
        missing_key_where = " OR ".join(f"{key} IS NULL" for key in keys.split(", "))
        missing_keys = conn.execute(f"SELECT count(*) FROM {source} WHERE {missing_key_where}").fetchone()[0]
        headers = [row[0] for row in conn.execute(f"DESCRIBE {source}").fetchall()]
        count_nulls = ", ".join(f'count(*) - count("{col}")' for col in headers)
        missing = conn.execute(f"SELECT {count_nulls} FROM {source}").fetchone()
        fields = ", ".join(f"{key} {total:,}" for key, total in zip(headers, missing) if total) or "0 across all columns"
        for field, kind in TYPES.get(name, {}).items():
            if kind == "TIMESTAMP":
                start, end = conn.execute(f"SELECT min({field}), max({field}) FROM {source}").fetchone()
                dates.append((f"{name}.{field}", start, end))
        shape.append((name, grain, keys, n, distinct_keys, missing_keys, n - unique_rows))
        nulls.append((name, fields))
    joins = conn.execute("SELECT * FROM join_audit ORDER BY stage").fetchall()
    anti_joins = conn.execute("SELECT * FROM null_join_keys").fetchall()
    orders, with_review, rated, rating_only, no_rating, multi_review, canonical_text = conn.execute(
        "SELECT * FROM review_coverage"
    ).fetchone()
    neg_approval, neg_handoff, neg_transit, neg_total, missing_delivery, neg_estimate, missing_lateness = conn.execute(
        "SELECT * FROM order_gap_audit"
    ).fetchone()
    neg_review = conn.execute("""
        SELECT count(*) FROM raw.order_reviews WHERE review_answer_timestamp < review_creation_date
    """).fetchone()[0]
    neg_ship = conn.execute("""
        SELECT count(*) FROM raw.order_items i JOIN raw.orders o USING (order_id)
        WHERE i.shipping_limit_date < o.order_purchase_timestamp
    """).fetchone()[0]
    sparse = conn.execute("""
        SELECT strftime(purchase_month, '%Y-%m'), observed_dates, calendar_days, orders, delivered_status
        FROM purchase_coverage
        WHERE purchase_month < DATE '2017-01-01' OR purchase_month >= DATE '2018-09-01'
        ORDER BY purchase_month
    """).fetchall()
    status = conn.execute("""
        SELECT order_status, orders, rated_orders, low_rating_orders FROM order_status_summary
    """).fetchall()
    people, repeat = conn.execute("""
        WITH people AS (SELECT customer_unique_id, count(*) AS n FROM dim_customer GROUP BY 1)
        SELECT count(*), count(*) FILTER (WHERE n > 1) FROM people
    """).fetchone()
    multizip = conn.execute("""
        SELECT count(*) FROM (
            SELECT geolocation_zip_code_prefix FROM raw.geolocation GROUP BY 1 HAVING count(*) > 1
        )
    """).fetchone()[0]
    multi_id = conn.execute("""
        SELECT count(*) FROM (SELECT review_id FROM raw.order_reviews GROUP BY 1 HAVING count(*) > 1)
    """).fetchone()[0]
    inflation_id, item_n, payment_n, multiplied = conn.execute("SELECT * FROM join_inflation_example").fetchone()
    content = f"""# Olist data quality log

Source CSVs came from the local public [Olist Kaggle archive](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce). Checks below profile the full archive unless a reporting filter is named.

## Grain and keys

| Source table | Grain | Candidate key or lookup field | Rows | Distinct keys | Rows with a null key | Exact duplicate rows |
|---|---|---|---:|---:|---:|---:|
{markdown_rows(shape)}

ZIP prefix is a lookup field with repetition. There are {multizip:,} prefixes with more than one row. Keep the five characters as a string and use one checked representative point per prefix for approximate distance. Review IDs repeat on {multi_id:,} distinct IDs. The review composite above is an audit key. The separate order-level review rollup selects one scored submission per order.

CUSTOMER_ID joins the order to its customer address record. CUSTOMER_UNIQUE_ID identifies the shopper across orders. There are {people:,} such IDs and {repeat:,} appear on multiple address records. Customer retention estimates depend on the sampling and length of the observation window.

## Nulls by column

Only positive counts are listed. Unlisted columns have zero SQL nulls. DuckDB maps blank CSV fields to SQL NULL. Text presence also tests whitespace explicitly.

| Source table | Null fields and counts |
|---|---|
{markdown_rows(nulls)}

## Date and timestamp ranges

| Source timestamp | Minimum | Maximum |
|---|---|---|
{markdown_rows(dates)}

Timestamps are treated as naive source times. Across orders, approval preceded purchase on {neg_approval:,}, handoff preceded approval on {neg_handoff:,}, and delivery preceded handoff on {neg_transit:,}. Delivery preceded purchase on {neg_total:,}. Delivered status had missing actual delivery on {missing_delivery:,}. An estimate preceded purchase calendar date on {neg_estimate:,}. In all, {missing_lateness:,} delivered-status rows lack a valid lateness outcome. In the child records, {neg_review:,} review answers precede their creation date and {neg_ship:,} shipping limits precede order purchase. Invalid intervals stay out of their own stage denominators. A paired complete-case stage comparison checks whether missing phases change the story.

## Timing coverage and review sampling

| Purchase month | Dates observed | Calendar days | Orders | Delivered-status orders |
|---|---:|---:|---:|---:|
{markdown_rows(sparse)}

The reporting cohort is purchase dates from 2017-01-01 through 2018-08-31 inclusive. The sparse dates at both ends make them unsuitable for demand-trend claims. The full fact still includes them. The dataset creator described sampling from orders with reviews. Across all {orders:,} orders, {with_review:,} have a matching review row, {rated:,} a valid rating, {rating_only:,} a rating but no written title or message on any review, and {no_rating:,} no valid rating. {multi_review:,} orders have multiple review records. Select one by earliest answer time among scored submissions with deterministic tie-breaks. There are {canonical_text:,} canonical rated reviews with text. [Olist creator's Q&A](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce/discussion/66466)

### Order status in the reporting window

| Status | Orders | Rated orders | 1–2 star orders |
|---|---:|---:|---:|
{markdown_rows(status)}

Low ratings use all rated orders, including canceled and incomplete orders. Actual durations and lateness require delivered status and valid timing. Placed merchandise value sums listed item prices. Freight, refunds, discounts, platform fees and costs each require their own measures.

## Join controls

| Stage | Rows | Distinct orders |
|---|---:|---:|
{markdown_rows(joins)}

| Anti-join | Rows without a match |
|---|---:|
{markdown_rows(anti_joins)}

Order {inflation_id} has {item_n} item rows and {payment_n} payment rows. Joining both children directly produces {multiplied} rows. Summarizing items and payments before joining produces one order row. Left joins retain orders without a matching item, payment, or review.

## Data model

[Star schema diagram](../outputs/model_diagram.png)

The order fact has one row per order ID, including rolled-up items, payments and review. The item fact has one row per order ID and item ID with separate seller and product keys. The customer dimension has one row per order-scoped address. Seller and product dimensions each have one row per ID. The date dimension has one row per calendar date in the purchase calendar. Item-grain analysis can use the order relation for customer and purchase date. Use item grain when allocating listed merchandise value by product or seller. Order-level category assigns a category to single-category carts, with a separate bucket for mixed carts.

The cardinality checks adapt the bundled *SQL* reference, PDF pp. 81–83 and 120–133. The audit approach follows IIBA's *Guide to Business Data Analytics*, PDF pp. 38–51 and 55–58.
"""
    (root / "docs" / "data_quality_log.md").write_text(content, encoding="utf-8")


def render_model(root=ROOT):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1500, 870), "#FFF8F5")
    draw = ImageDraw.Draw(image)
    berry, muted = "#53293B", "#715161"
    windows_fonts = Path("C:/Windows/Fonts")
    def font(size, bold=False):
        path = windows_fonts / ("segoeuib.ttf" if bold else "segoeui.ttf")
        return ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default(size=size)

    draw.text((78, 57), "Olist analytics data model", font=font(59, True), fill=berry)
    draw.text((80, 137), "Two fact grains supported by four dimensions", font=font(28), fill=muted)
    boxes = {
        "dim_date": (75, 286, 370, 414),
        "dim_customer": (75, 474, 370, 602),
        "fact_orders": (500, 303, 940, 453),
        "fact_order_items": (500, 554, 940, 704),
        "dim_seller": (1090, 368, 1425, 496),
        "dim_product": (1090, 582, 1425, 710),
    }
    labels = {
        "dim_date": ("One row per calendar day", "calendar_date"),
        "dim_customer": ("One address per order", "customer_id"),
        "fact_orders": ("One row per order", "order_id"),
        "fact_order_items": ("One row per numbered item", "order_id + order_item_id"),
        "dim_seller": ("One row per seller", "seller_id"),
        "dim_product": ("One row per product", "product_id"),
    }
    connectors = (
        ((370, 350), (500, 350)),
        ((370, 537), (430, 537), (430, 401), (500, 401)),
        ((720, 453), (720, 554)),
        ((1090, 416), (940, 416)),
        ((1090, 453), (1022, 453), (1022, 602), (940, 602)),
        ((1090, 645), (940, 645)),
    )
    for route in connectors:
        draw.line(route, fill="#976277", width=4)
        for x, y in (route[0], route[-1]):
            draw.ellipse((x-5, y-5, x+5, y+5), fill="#976277")
    for name, (x1, y1, x2, y2) in boxes.items():
        fact = name.startswith("fact")
        fill = "#8E3B5A" if fact else "#FDE8EE"
        ink = "#FFFFFF" if fact else berry
        draw.rounded_rectangle((x1, y1, x2, y2), 18, fill=fill, outline="#BD8396", width=2)
        draw.text((x1+23, y1+15), name, font=font(33 if not fact else 41, True), fill=ink)
        draw.text((x1+23, y1+61 if not fact else y1+70), labels[name][0], font=font(23), fill=ink)
        draw.text((x1+23, y1+92 if not fact else y1+106), labels[name][1], font=font(19), fill=ink)
    draw.text((756, 481), "Order to items", font=font(22, True), fill=berry)
    draw.text((80, 786), "Roll up items, payments, and review selection before the order join.", font=font(25), fill=berry)
    image.save(root / "outputs" / "model_diagram.png")


if __name__ == "__main__":
    with duckdb.connect(str(ROOT / "outputs" / "olist.duckdb"), read_only=True) as connection:
        profile(connection)
    render_model()

