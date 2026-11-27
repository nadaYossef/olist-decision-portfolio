"""Independently recompute the workbook's published default display from DuckDB."""
from pathlib import Path
import duckdb
from verify_dashboard import cached_cells

HERE = Path(__file__).resolve().parent
db_path = HERE.parent / "outputs" / "olist.duckdb"
workbook = HERE / "olist_dashboard.xlsx"
checks = {}


def add(sheet, row, letters, data):
    checks.setdefault(sheet, {}).update({letter + str(row): value for letter,value in zip(letters,data,strict=True)})


with duckdb.connect(str(db_path),read_only=True) as conn:
    # Match report outputs by using reporting dates directly, without the workbook scope expansion.
    conn.execute("""
        CREATE TEMP VIEW audit_orders AS
        SELECT * FROM fact_orders WHERE purchase_date >= DATE '2017-01-01'
                                  AND purchase_date < DATE '2018-09-01'
    """)
    totals = conn.execute("""
        SELECT count(DISTINCT order_id),sum(item_value)::DOUBLE,avg(actual_days),avg(is_late),avg(is_low_rating)
        FROM audit_orders
    """).fetchone()
    add("Dashboard_Executive",10,("B","G","M","R","W"),totals)
    for r,data in enumerate(conn.execute("""
        SELECT strftime(purchase_date,'%Y-%m') AS cohort,count(DISTINCT order_id),sum(item_value)::DOUBLE,
               avg(is_late),avg(is_low_rating),count(is_late)
        FROM audit_orders GROUP BY 1 ORDER BY 1
    """).fetchall(),2):
        add("Calc_Trend",r,("A","B","C","D","E","F"),data)
    for row,field in enumerate(("approval_days","handoff_days","transit_days"),10):
        add("Dashboard_Delivery",row,("K","P","U"),conn.execute(f"""
            SELECT count({field}),median({field}),quantile_cont({field},0.90) FROM audit_orders
        """).fetchone())
    for level,head in (("customer_state",17),("lane",27)):
        rows = conn.execute(f"""
            SELECT {level},count(is_late) AS compare_n,sum(is_late),avg(is_late),
                   avg(IF(is_late IS NOT NULL, actual_days,NULL)),
                   avg(IF(is_late IS NOT NULL, promised_days,NULL)),
                   sum(CASE WHEN is_late=1 THEN days_vs_promise WHEN is_late=0 THEN 0 ELSE NULL END) AS excess,
                   quantile_cont(approval_days,.9),quantile_cont(handoff_days,.9),quantile_cont(transit_days,.9)
            FROM audit_orders WHERE {level} IS NOT NULL
            GROUP BY {level} HAVING compare_n>0
            ORDER BY excess DESC,compare_n DESC,{level} LIMIT 7
        """).fetchall()
        for row,data in enumerate(rows,head):
            add("Dashboard_Delivery",row,("B","G","J","L","N","P","R","U","W","Z"),data)
    n_text, low_n = conn.execute("""
        SELECT sum(has_review_text::INT),count_if(is_low_rating=1) FROM audit_orders
    """).fetchone()
    flags=("late_delivery","never_arrived","wrong_item","defective","description_mismatch","praise")
    for row, flag in enumerate(flags,2):
        matched = conn.execute(f"""
            SELECT count(*) FROM audit_orders o JOIN ml_review_orders m USING(order_id)
            WHERE o.has_review_text AND m.{flag}=1
        """).fetchone()[0]
        add("Calc_Feedback",row,("B","C","D"),(matched,n_text,matched/n_text))
    for row, label in enumerate(("Delivery signal","Product signal","Both signals","Unknown"),8):
        matched = conn.execute("""
            SELECT count(*) FROM audit_orders o JOIN ml_review_orders m USING(order_id)
            WHERE is_low_rating=1 AND attribution=?
        """,[label]).fetchone()[0]
        add("Calc_Feedback",row,("B","C","D"),(matched,low_n,matched/low_n))
    ranked = conn.execute("""
        WITH categories AS (
            SELECT category,count_if(o.is_late=0 AND o.review_score IS NOT NULL) AS on_n,
                count_if(o.is_late=0 AND o.is_low_rating=1) AS on_low,
                count_if(o.review_score IS NOT NULL) AS incl_n,
                count_if(o.is_low_rating=1) AS incl_low,
                count_if(o.is_late=0 AND o.has_review_text) AS text_n,
                count_if(o.is_late=0 AND (m.defective=1 OR m.description_mismatch=1)) AS product_n
            FROM audit_orders o JOIN ml_review_orders m USING(order_id)
            WHERE o.item_count=1 AND o.category != 'Unknown' AND o.is_late IS NOT NULL
            GROUP BY category
        )
        SELECT category,on_n,on_low,on_low::DOUBLE/on_n AS low_rate,
               incl_n,incl_low::DOUBLE/incl_n,text_n,product_n
        FROM categories WHERE on_n>0 ORDER BY (on_n>=100) DESC, low_rate DESC,on_n DESC,category LIMIT 8
    """).fetchall()
    for row,data in enumerate(ranked,22):
        add("Dashboard_Customer",row,("B","I","M","P","S","V","Y","AA"),data)

cached_cells(workbook,checks)
