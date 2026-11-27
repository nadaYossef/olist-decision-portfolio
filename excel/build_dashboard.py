
"""Build the interactive Excel decision dashboard from the canonical DuckDB."""
from __future__ import annotations

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

import duckdb
import xlsxwriter
from xlsxwriter.utility import xl_col_to_name, xl_rowcol_to_cell

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
DB = ROOT / "outputs" / "olist.duckdb"
FILE = HERE / "olist_dashboard.xlsx"
ALL = ("All", "All", "All")
MONTHS = [f"{y}-{m:02}" for y, end in ((2017, 12), (2018, 8)) for m in range(1, end + 1)]
THEMES = (
    ("late_delivery", "Late delivery"), ("never_arrived", "Never arrived"),
    ("wrong_item", "Wrong item"), ("defective", "Defective"),
    ("description_mismatch", "Description mismatch"), ("praise", "Praise"),
)
SIGNALS = ("Delivery signal", "Product signal", "Both signals", "Unknown")
STAGES = (("approval_days", "Purchase to approval"),
          ("handoff_days", "Approval to handoff"), ("transit_days", "Handoff to delivery"))
MAX_ROUTES = 7
MAX_CATEGORIES = 8
SEP = "|"
INK, BERRY, ROSE, BLUSH, CREAM, DUST = "#38222E", "#8E3B5A", "#E75480", "#FDE8EE", "#FFF8F5", "#D98695"
WHITE, MUTE, RULE, BLUE = "#FFFFFF", "#654653", "#EBD2DB", "#477565"
SQL_SOURCE = "https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce"


def make_scope(db):
    tables = {row[0] for row in db.execute("SHOW TABLES").fetchall()}
    if "ml_review_orders" not in tables:
        raise ValueError("Build and integrate ml_review_orders in outputs/olist.duckdb before Excel.")
    db.execute("""
        CREATE TEMP VIEW workbook_all_orders AS
        SELECT o.*, coalesce(m.has_text,0) AS has_text,
               coalesce(m.late_delivery,0) AS late_delivery, coalesce(m.never_arrived,0) AS never_arrived,
               coalesce(m.wrong_item,0) AS wrong_item, coalesce(m.defective,0) AS defective,
               coalesce(m.description_mismatch,0) AS description_mismatch, coalesce(m.praise,0) AS praise,
               coalesce(m.attribution,'Unknown') AS attribution
        FROM fact_orders o LEFT JOIN ml_review_orders m USING(order_id)
    """)
    db.execute("CREATE TEMP VIEW workbook_orders AS SELECT * FROM workbook_all_orders WHERE in_reporting_window")
    original, joined, distinct_orders, rating_conflicts = db.execute("""
        SELECT (SELECT count(*) FROM fact_orders), count(*), count(DISTINCT order_id),
               (SELECT count(*) FROM fact_orders o JOIN ml_review_orders m USING(order_id)
                WHERE o.review_score IS DISTINCT FROM m.review_score)
        FROM workbook_all_orders
    """).fetchone()
    assert original == joined == distinct_orders, (original, joined, distinct_orders)
    assert rating_conflicts == 0, f"ML scores disagree with canonical review for {rating_conflicts} orders"
    db.execute("""
        CREATE TEMP TABLE workbook_scopes AS
        SELECT o.order_id, o.item_value, o.customer_state, o.category, o.lane, o.item_count,
               o.actual_days, o.promised_days, o.days_vs_promise, o.is_late,
               o.approval_days, o.handoff_days, o.transit_days, o.review_score, o.is_low_rating,
               o.has_text, o.late_delivery, o.never_arrived, o.wrong_item, o.defective,
               o.description_mismatch, o.praise, o.attribution,
               p.val AS period_code, s.val AS state_code, c.val AS category_code
        FROM workbook_orders o
        CROSS JOIN LATERAL (VALUES ('All'), (year(o.purchase_date)::VARCHAR), (strftime(o.purchase_date,'%Y-%m'))) p(val)
        CROSS JOIN LATERAL (VALUES ('All'), (o.customer_state)) s(val)
        CROSS JOIN LATERAL (VALUES ('All'), (o.category)) c(val)
    """)


def summaries(db):
    measures = [
        "count(*) AS orders", "coalesce(sum(item_value),0) AS value_brl",
        "count(actual_days) AS actual_n", "avg(actual_days) AS actual_avg",
        "count(is_late) AS late_n", "coalesce(sum(is_late),0) AS late_orders",
        "count(review_score) AS rated_n", "coalesce(sum(is_low_rating),0) AS low_orders",
        "coalesce(sum(has_text),0) AS text_n",
    ]
    measures += [f"coalesce(sum({k}),0) AS {k}" for k, _ in THEMES]
    measures += [
        f"count(*) FILTER (WHERE is_low_rating=1 AND attribution='{label}') AS signal_{i}"
        for i,label in enumerate(SIGNALS)
    ]
    for k,_ in STAGES:
        measures += [f"count({k}) AS {k}_n", f"quantile_cont({k},.5) AS {k}_p50",
                     f"quantile_cont({k},.9) AS {k}_p90"]
    return db.execute(f"""
        SELECT period_code, state_code, category_code, {','.join(measures)}
        FROM workbook_scopes GROUP BY ALL ORDER BY period_code, state_code, category_code
    """).fetchdf()


def route_ranks(db, item):
    width = MAX_ROUTES
    condition = "lane IS NOT NULL" if item == "lane" else "customer_state IS NOT NULL"
    stage = ", ".join(
        f"quantile_cont({k},.5) AS {k}_p50, quantile_cont({k},.9) AS {k}_p90"
        for k,_ in STAGES
    )
    return db.execute(f"""
        WITH by_route AS (
            SELECT period_code, state_code, category_code, {item} AS route,
                   count(is_late) AS n, sum(is_late) AS late_orders,
                   avg(actual_days) FILTER (WHERE is_late IS NOT NULL) AS actual_avg,
                   avg(promised_days) FILTER (WHERE is_late IS NOT NULL) AS promised_avg,
                   SUM(greatest(days_vs_promise,0)) FILTER (WHERE is_late IS NOT NULL) AS delay_days,
                   {stage}
            FROM workbook_scopes WHERE {condition} GROUP BY ALL
        ), ranked AS (
            SELECT *, row_number() OVER (PARTITION BY period_code,state_code,category_code
                    ORDER BY delay_days DESC, n DESC, route) AS position
            FROM by_route WHERE n>0
        )
        SELECT period_code,state_code,category_code,position,route,n,late_orders,late_orders::DOUBLE/n AS late_rate,
               actual_avg,promised_avg,delay_days,approval_days_p50,approval_days_p90,
               handoff_days_p50,handoff_days_p90,transit_days_p50,transit_days_p90
        FROM ranked WHERE position<={width} ORDER BY period_code,state_code,category_code,position
    """).fetchdf()


def quality(db):
    return db.execute("""
        WITH base AS (
            SELECT period_code,state_code,category_code,category AS product_category,
              count(review_score) FILTER (WHERE is_late=0) AS on_time_n,
              count(*) FILTER (WHERE is_late=0 AND is_low_rating=1) AS on_time_low,
              count(review_score) FILTER (WHERE is_late IS NOT NULL) AS delivered_n,
              count(*) FILTER (WHERE is_late IS NOT NULL AND is_low_rating=1) AS delivered_low,
              count(*) FILTER (WHERE is_late=0 AND has_text=1) AS text_n,
              count(*) FILTER (WHERE is_late=0 AND (defective=1 OR description_mismatch=1)) AS product_theme_orders
            FROM workbook_scopes
            WHERE item_count=1 AND category<>'Unknown'
            GROUP BY ALL
        ), ranked AS (
            SELECT *, row_number() OVER (PARTITION BY period_code,state_code,category_code
                ORDER BY (on_time_n>=100) DESC,on_time_low::DOUBLE/on_time_n DESC,on_time_n DESC,product_category) AS position
            FROM base WHERE on_time_n>0
        )
        SELECT period_code,state_code,category_code,position,product_category,
               on_time_n,on_time_low,on_time_low::DOUBLE/on_time_n AS on_time_rate,delivered_n,
               delivered_low,delivered_low::DOUBLE/delivered_n AS delivered_rate,text_n,product_theme_orders
        FROM ranked WHERE position<=8 ORDER BY period_code,state_code,category_code,position
    """).fetchdf()


def clean_value(value):
    if value is None or str(value) in ("nan","NaT","<NA>"):
        return None
    return value.item() if hasattr(value,"item") and not isinstance(value,str) else value


def dump(ws, frame, formats, with_rank=False):
    cols = list(frame.columns)
    ws.hide_gridlines(2)
    ws.freeze_panes(1,1)
    ws.set_column(0,0,38)
    ws.set_column(1,len(cols)+1,16)
    ws.write_row(0,0,["Key"]+cols,formats["header"])
    result = {}
    for r,values in enumerate(frame.itertuples(index=False,name=None),1):
        values = tuple(clean_value(x) for x in values)
        keycols = values[:4] if with_rank else values[:3]
        key=SEP.join(map(str,keycols))
        ws.write_row(r,0,(key,*values))
        result[keycols]=dict(zip(cols,values))
    ws.autofilter(0,0,len(frame),len(cols))
    return result, {col:xl_col_to_name(i+1) for i,col in enumerate(cols)},len(frame)+1


def span(sheet,letter,n):
    return f"'{sheet}'!${letter}$2:${letter}${n}"


def dashboard_builder(db, output):
    make_scope(db)
    kpi = summaries(db)
    states = route_ranks(db,"customer_state")
    lanes = route_ranks(db,"lane")
    quality_data = quality(db)
    wb=xlsxwriter.Workbook(output,{"strings_to_urls":False,"strings_to_formulas":False})
    wb.set_properties({"title":"Olist customer experience decision dashboard","subject":"Delivery and customer experience","comments":"DuckDB reporting snapshot"})
    formats={}
    def style(name, **kwargs):
        formats[name]=wb.add_format({"font_name":"Aptos","font_color":INK,"valign":"vcenter",**kwargs})
    style("canvas",bg_color=CREAM)
    style("title",font_size=24,bold=True,font_color=BERRY,bg_color=CREAM)
    style("subtitle",font_size=10,font_color=MUTE,bg_color=CREAM)
    style("rule",bottom=1,bottom_color=RULE,bg_color=CREAM)
    style("filter_label",font_size=10,bold=True,font_color=BERRY,bg_color=CREAM)
    style("input",bg_color=BLUSH,font_color=BERRY,bold=True,border=1,border_color=DUST,align="left",num_format="@")
    style("linked",bg_color=WHITE,font_color=BERRY,align="left")
    style("card_label",font_size=11,bold=True,font_color=BERRY,bg_color=WHITE)
    style("card_note",font_size=9,font_color=MUTE,bg_color=WHITE)
    style("band",bold=True,font_size=12,font_color=BERRY,bg_color=BLUSH)
    style("header",bold=True,font_color=WHITE,bg_color=BERRY,text_wrap=True,align="center")
    style("note",font_size=9,font_color=MUTE,bg_color=CREAM,text_wrap=True)
    style("guide",font_size=11,bg_color=WHITE,text_wrap=True)
    style("edit",underline=True,font_color=BERRY,bold=True,bg_color=CREAM)
    fmts={"int":"#,##0","pct":"0.0%","days":"0.00","money":'"R$ "#,##0',"date":"yyyy-mm-dd","txt":"General"}
    for name,numfmt in fmts.items():
        style(name,font_size=10,num_format=numfmt,bg_color=WHITE)
        style("alt_"+name,font_size=10,num_format=numfmt,bg_color="#FCF0F4")
        style("card_"+name,font_size=24,bold=True,num_format=numfmt,bg_color=WHITE,font_color=INK)
    readme=wb.add_worksheet("README")
    exp=wb.add_worksheet("Dashboard_Executive")
    delivery=wb.add_worksheet("Dashboard_Delivery")
    cust=wb.add_worksheet("Dashboard_Customer")
    data=wb.add_worksheet("Data_Orders")
    ls=wb.add_worksheet("Lists")
    defs=wb.add_worksheet("Definitions")
    src={"Calc_Scope":(kpi,False),"Calc_State":(states,True),"Calc_Lane":(lanes,True),"Calc_Category":(quality_data,True)}
    refs={name:dump(wb.add_worksheet(name),frame,formats,ranked) for name,(frame,ranked) in src.items()}
    trend=wb.add_worksheet("Calc_Trend")
    trend.hide_gridlines(2)
    trend.freeze_panes(1,1)
    trend.set_column("A:F",19)
    trend.write_row("A1",["Month","Orders","Merchandise value","Late rate","Low-rating rate","N eligible"],formats["header"])

    periods=["All","2017","2018",*MONTHS]
    region_list=["All",*sorted(kpi.loc[kpi.state_code!="All","state_code"].dropna().unique())]
    category_list=["All",*sorted(kpi.loc[kpi.category_code!="All","category_code"].dropna().unique())]
    accepted_times={"All":(date(2017,1,1),date(2018,9,1)),
        "2017":(date(2017,1,1),date(2018,1,1)),"2018":(date(2018,1,1),date(2018,9,1))}
    for month in MONTHS:
        start=date.fromisoformat(month+"-01")
        accepted_times[month]=start,(start.replace(day=28)+timedelta(days=4)).replace(day=1)
    ls.hide_gridlines(2); ls.set_column("A:C",20); ls.set_column("D:E",30)
    ls.write_row("A1",["Period","Start (inclusive)","End (exclusive)","State","Category"],formats["header"])
    for i,p in enumerate(periods,1):
        ls.write_string(i,0,p); ls.write_datetime(i,1,accepted_times[p][0],formats["date"])
        ls.write_datetime(i,2,accepted_times[p][1],formats["date"])
    ls.write_column(1,3,region_list)
    ls.write_column(1,4,category_list)
    for n,col,size in (("ReportingPeriods","A",len(periods)),("ReportingStates","D",len(region_list)),("ReportingCategories","E",len(category_list))):
        wb.define_name(n,f"=Lists!${col}$2:${col}${size+1}")
    for n,cell in (("SelectedPeriod","B5"),("SelectedState","K5"),("SelectedCategory","Q5")):
        wb.define_name(n,f"=Dashboard_Executive!${cell[0]}${cell[1:]}")
    wb.define_name("SelectedStart",f'=INDEX(Lists!$B$2:$B${len(periods)+1},MATCH(SelectedPeriod,ReportingPeriods,0))')
    wb.define_name("SelectedEnd",f'=INDEX(Lists!$C$2:$C${len(periods)+1},MATCH(SelectedPeriod,ReportingPeriods,0))')
    wb.define_name("ScopeKey",'=SelectedPeriod&"|"&SelectedState&"|"&SelectedCategory')
    data_columns = [("order_id","Order ID",35),("purchase_date","Purchase date",14),("customer_state","State",10),
        ("category","Category",29),("order_status","Status",15),("customer_unique_id","Customer key",35),
        ("lane","Single-seller lane",19),("item_count","Items",8),("seller_count","Sellers",8),("item_value","Item value BRL",16),
        ("freight_value","Freight BRL",15),("payment_value","Payments BRL",16),("actual_days","Actual days",13),
        ("promised_days","Promised days",15),("approval_days","Approval days",15),("handoff_days","Handoff days",15),
        ("transit_days","Transit days",14),("days_vs_promise","Days vs promise",17),("is_late","Late flag",11),
        ("review_score","Stars",10),("has_text","Has written review",19),("attribution","Low-rating evidence",22)]
    data.hide_gridlines(2); data.freeze_panes(3,1)
    data.merge_range("A1:H1","Order detail  •  full archive including purchases outside the reporting window",formats["band"])
    data.merge_range("A2:H2","Source  •  Olist public CSVs, standardized and joined in DuckDB",formats["subtitle"])
    data.write_url("I2",SQL_SOURCE,formats["edit"],"Kaggle data card")
    cursor=db.execute("SELECT "+",".join(field for field,_,_ in data_columns)+" FROM workbook_all_orders ORDER BY purchase_ts,order_id")
    for i,(f,_,width) in enumerate(data_columns):
        data.set_column(i,i,width,formats["date"] if f=="purchase_date" else formats["days"] if f.endswith("_days") else None)
    row_number=3
    while batch:=cursor.fetchmany(4000):
        for row in batch:
            data.write_row(row_number,0,row)
            row_number+=1
    data.add_table(2,0,row_number-1,len(data_columns)-1,{"name":"OrdersData","style":"Table Style Medium 3",
        "columns":[{"header":label} for _,label,_ in data_columns]})
    order_get_range={key:f"Data_Orders!${xl_col_to_name(i)}$4:${xl_col_to_name(i)}${row_number}" for i,(key,_,_) in enumerate(data_columns)}
    scope_data,kcols,kn=refs["Calc_Scope"]
    row=scope_data[ALL]
    keycol=span("Calc_Scope","A",kn)
    def scope_sum(col,key="ScopeKey"):
        return f'SUMIFS({span("Calc_Scope",kcols[col],kn)},{keycol},{key})'
    def lookup(sheet,col,key="ScopeKey"):
        _, cols, n=refs[sheet]
        return f'INDEX({span(sheet,cols[col],n)},MATCH({key},{span(sheet,"A",n)},0))'
    def soft(expression):
        return f'=IFERROR({expression},"")'
    def blank_if_empty(expression,denominator):
        return f'=IFERROR(IF({denominator}=0,"",{expression}),"")'
    def rat(num,den):
        return row[num]/row[den] if row[den] else ""
    def merge(ws,r,c,end_c,value,fmt):
        ws.merge_range(r,c,r,end_c,value,formats[fmt])
    def mformula(ws,r,c,end_c,formula,value,fmt):
        merge(ws,r,c,end_c,"",fmt)
        ws.write_formula(r,c,formula,formats[fmt],"" if value is None else value)
    def width_formula(ws,r,c,w,formula,value,fmt):
        if w==1:
            ws.write_formula(r,c,formula,formats[fmt],"" if value is None else value)
        else:
            mformula(ws,r,c,c+w-1,formula,value,fmt)
    def layout(ws,title,subtitle,max_row):
        ws.hide_gridlines(2);ws.set_zoom(85);ws.set_tab_color(BERRY)
        ws.set_column_pixels(0,0,18)
        ws.set_column_pixels(1,27,43)
        ws.set_column_pixels(28,28,18)
        ws.set_default_row(16)
        for r in range(max_row+1):
            ws.write_row(r,0,[""]*29,formats["canvas"])
        ws.set_row(1,32)
        merge(ws,1,1,27,title,"title")
        merge(ws,2,1,27,subtitle,"subtitle")
        merge(ws,3,1,27,"","rule")
        for r in [4,5]: ws.set_row(r,19)
        ws.set_landscape();ws.set_paper(9);ws.fit_to_pages(1,1)
        ws.set_margins(.25,.25,.25,.25);ws.center_horizontally()
        ws.print_area(0,0,max_row,28)
        ws.set_footer("&LOlist public sample&R&P",{"margin":0.12})
    def filter_row(ws,editable):
        for label, col, end, param, name in (
            ("Purchase period",1,7,"SelectedPeriod","ReportingPeriods"),
            ("Customer state",10,14,"SelectedState","ReportingStates"),
            ("Order category",16,27,"SelectedCategory","ReportingCategories"),
        ):
            merge(ws,5,col,end,label,"filter_label")
            if editable:
                merge(ws,4,col,end,"All","input")
                ws.data_validation(4,col,4,col,{"validate":"list","source":"="+name,
                    "input_title":label,"input_message":"Pick a value from the list.",
                    "error_title":"Choose a list value","error_message":"Use the dropdown list."})
            else:
                mformula(ws,4,col,end,"="+param,"All","linked")
        if not editable:
            ws.write_url(6,1,"internal:'Dashboard_Executive'!B5",formats["edit"],"Edit filters on Executive")
    def tab_section(ws,r,title):
        merge(ws,r,1,27,title,"band")
    def card(ws,c,w,label,formula,value,numfmt,n_formula,n_value):
        merge(ws,8,c,c+w-1,label,"card_label")
        ws.merge_range(9,c,10,c+w-1,"",formats["card_"+numfmt])
        ws.write_formula(9,c,formula,formats["card_"+numfmt],value)
        mformula(ws,11,c,c+w-1,n_formula,n_value,"card_note")
    def make_chart(kind,title,labels,values,color,number_format,default_values,default_labels, width=570,height=205):
        chart=wb.add_chart({"type":kind})
        series={"categories":labels,"values":values,"categories_data":default_labels,
                "values_data":[None if val=="" else val for val in default_values],
                "name":title}
        if kind=="line":
            series.update(line={"color":color,"width":2.5},marker={"type":"circle","size":3,"border":{"color":color},"fill":{"color":color}})
        else:
            series.update(fill={"color":color},border={"none":True})
        chart.add_series(series)
        chart.show_blanks_as("gap")
        chart.set_title({"name":title,"name_font":{"name":"Aptos","size":13,"color":BERRY,"bold":True}})
        chart.set_legend({"none":True})
        chart.set_chartarea({"border":{"color":RULE},"fill":{"color":WHITE}})
        chart.set_plotarea({"border":{"none":True},"fill":{"color":WHITE}})
        grid={"visible":True,"line":{"color":RULE}}
        font={"name":"Aptos","size":9,"color":MUTE}
        chart.set_x_axis({"num_font":font,"interval_unit":3 if len(default_labels)>8 else 1,
                         "major_gridlines":grid if kind=="bar" else {"visible":False},"num_format":number_format if kind=="bar" else "General"})
        chart.set_y_axis({"num_font":font,"num_format":number_format if kind!="bar" else "General",
                         "major_gridlines":grid if kind!="bar" else {"visible":False},"reverse":kind=="bar"})
        chart.set_size({"width":width,"height":height})
        return chart
    # Executive cards use SUMIFS over unique keys and independent order-level COUNTIFS / AVERAGEIFS.
    date_filter=(f'{order_get_range["purchase_date"]},">="&SelectedStart,{order_get_range["purchase_date"]},"<"&SelectedEnd,'
                 f'{order_get_range["customer_state"]},IF(SelectedState="All","*",SelectedState),'
                 f'{order_get_range["category"]},IF(SelectedCategory="All","*",SelectedCategory)')
    layout(exp,"Olist customer experience","Executive dashboard   /   Purchase cohorts • Jan 2017 to Aug 2018 • public sample",35)
    filter_row(exp,True);exp.activate()
    exp.set_row(9,24);exp.set_row(10,14)
    card(exp,1,5,"Orders",f'=COUNTIFS({date_filter})',row["orders"],"int",'="Placed order count"',"Placed order count")
    card(exp,6,6,"Merchandise value",blank_if_empty(scope_sum("value_brl"),scope_sum("orders")),row["value_brl"],"money",'="BRL item prices"',"BRL item prices")
    card(exp,12,5,"Avg delivery days",soft(f'AVERAGEIFS({order_get_range["actual_days"]},{date_filter},{order_get_range["actual_days"]},">=0",{order_get_range["actual_days"]},"<>")'),row["actual_avg"],"days",f'="n = "&TEXT({scope_sum("actual_n")},"#,##0")',f'n = {row["actual_n"]:,}')
    card(exp,17,5,"Late rate",soft(f'{scope_sum("late_orders")}/{scope_sum("late_n")}'),rat("late_orders","late_n"),"pct",f'="n = "&TEXT({scope_sum("late_n")},"#,##0")',f'n = {row["late_n"]:,}')
    card(exp,22,6,"1–2 star rate",soft(f'{scope_sum("low_orders")}/{scope_sum("rated_n")}'),rat("low_orders","rated_n"),"pct",f'="n = "&TEXT({scope_sum("rated_n")},"#,##0")',f'n = {row["rated_n"]:,}')
    merge(exp,34,1,27,"Order and value include later cancellations. Delivery rate uses valid actual and promised dates. Rating rate uses one canonical score per rated order.","note")
    for idx,month in enumerate(MONTHS,1):
        r=idx+1
        cached=scope_data[(month,"All","All")]
        key=f'A{r}&"|"&SelectedState&"|"&SelectedCategory'
        active=f'OR(SelectedPeriod="All",SelectedPeriod=LEFT(A{r},4),SelectedPeriod=A{r})'
        trend.write_string(idx,0,month)
        for i,expr,val,fmt in (
            (1,scope_sum("orders",key),cached["orders"],"int"),
            (2,scope_sum("value_brl",key),cached["value_brl"],"money"),
            (3,scope_sum("late_orders",key)+"/"+scope_sum("late_n",key),cached["late_orders"]/cached["late_n"],"pct"),
            (4,scope_sum("low_orders",key)+"/"+scope_sum("rated_n",key),cached["low_orders"]/cached["rated_n"],"pct"),
            (5,scope_sum("late_n",key),cached["late_n"],"int"),
        ):
            trend.write_formula(idx,i,f'=IFERROR(IF({active},{expr},""),"")',formats[fmt],val)
    for column,anchor,title,color,fmt,fun in (
        (1,"B13","Order volume builds into 2018",ROSE,"#,##0",lambda d:d["orders"]),
        (2,"P13","Placed merchandise follows order volume",DUST,'"R$ "0,"k"',lambda d:d["value_brl"]),
        (3,"B23","Late deliveries vary by purchase month",BERRY,"0%",lambda d:d["late_orders"]/d["late_n"]),
        (4,"P23","Low ratings vary across purchase cohorts",BLUE,"0%",lambda d:d["low_orders"]/d["rated_n"]),
    ):
        c=make_chart("line",title,["Calc_Trend",1,0,len(MONTHS),0],["Calc_Trend",1,column,len(MONTHS),column],
                    color,fmt,[fun(scope_data[(m,"All","All")]) for m in MONTHS],MONTHS,width=548,height=203)
        exp.insert_chart(anchor,c,{"x_offset":3,"y_offset":3})
    # Delivery top groups include counts and a weighted load measure.
    layout(delivery,"Where orders slow down","Delivery dashboard   /   Comparable clock times • late = delivered after promised calendar date",36)
    filter_row(delivery,False)
    tab_section(delivery,7,"Journey stages  /  valid elapsed days")
    for rr,(stage,label) in enumerate(STAGES,9):
        merge(delivery,rr,1,9,label,"txt")
        for cc,w,ending,display in ((10,4,"n","int"),(15,4,"p50","days"),(20,4,"p90","days")):
            metric=f"{stage}_{ending}"
            expr=lookup("Calc_Scope",metric)
            if ending!="n":
                expr=f'IF({lookup("Calc_Scope",stage+"_n")}=0,"",{expr})'
            width_formula(delivery,rr,cc,w,soft(expr),row[metric],display)
    for c,w,title in [(1,9,"Stage"),(10,4,"Stage observations"),(15,4,"Median days"),(20,4,"P90 days")]:
        merge(delivery,8,c,c+w-1,title,"header")
    mformula(delivery,12,1,27,
        f'="Eligible with actual and promise  •  n = "&TEXT({scope_sum("late_n")},"#,##0")&"   |   Late orders = "&TEXT({scope_sum("late_orders")},"#,##0")',
        f'Eligible with actual and promise  •  n = {row["late_n"]:,}   |   Late orders = {row["late_orders"]:,}',"subtitle")
    route_schema=(
        ("route","Destination / lane",5,"txt"),("n","Eligible n",3,"int"),("late_orders","Late n",2,"int"),("late_rate","Late %",2,"pct"),
        ("actual_avg","Actual avg",2,"days"),("promised_avg","Promise avg",2,"days"),("delay_days","Days late",3,"int"),
        ("approval_days_p90","Approval P90",2,"days"),("handoff_days_p90","Handoff P90",3,"days"),
        ("transit_days_p90","Transit P90",3,"days"))
    for sheet_title,head,title in (("Calc_State",14,"Destination states  /  ranked by days late"),("Calc_Lane",24,"Single-seller state lanes  /  ranked by days late")):
        tab_section(delivery,head,title)
        delivery.set_row(head+1,25)
        col=1
        table=refs[sheet_title][0]
        for metric,label,w,fmt in route_schema:
            merge(delivery,head+1,col,col+w-1,label,"header")
            for pos in range(1,MAX_ROUTES+1):
                rr=head+1+pos
                d=table.get((*ALL,pos),{})
                route_key=f'ScopeKey&"|{pos}"'
                expr=lookup(sheet_title,metric,route_key)
                value=d.get(metric)
                missing_gap=metric.endswith("_p90")
                if missing_gap:
                    expr=f'IF(ISBLANK({expr}),"",{expr})'
                width_formula(delivery,rr,col,w,soft(expr),value,fmt if pos%2 else "alt_"+fmt)
            col+=w
        delivery.conditional_format(head+2,11,head+1+MAX_ROUTES,11,{"type":"3_color_scale","min_color":WHITE,"mid_color":BLUSH,"max_color":DUST})
        delivery.conditional_format(head+2,17,head+1+MAX_ROUTES,17,{"type":"3_color_scale","min_color":WHITE,"mid_color":BLUSH,"max_color":DUST})
    merge(delivery,34,1,27,"Days late = sum of positive calendar-day misses. Short samples (n < 100) are exploratory. Stage percentiles use each stage's valid records.","note")
    merge(delivery,35,1,27,"Calc_State and Calc_Lane include P50 and P90 for each stage. Actual and promised averages use the same eligible delivery cohort.","note")
    for rr in (16,26):
        low=wb.add_format({"font_color":"#754405","bg_color":"#FFF1D7"})
        delivery.conditional_format(rr,6,rr+MAX_ROUTES-1,6,{"type":"formula","criteria":f'=AND(ISNUMBER(G{rr+1}),G{rr+1}<100)',"format":low})
    # Complaint bars and low-rating signals use a common order universe with separate denominators.
    layout(cust,"What customers report","Customer dashboard   /   Written comments • low-rating evidence • product category review",37)
    filter_row(cust,False)
    mformula(cust,7,1,27,
        f'="Written-review base n = "&TEXT({scope_sum("text_n")},"#,##0")&"    |    Low-rated orders n = "&TEXT({scope_sum("low_orders")},"#,##0")',
        f'Written-review base n = {row["text_n"]:,}    |    Low-rated orders n = {row["low_orders"]:,}',"band")
    label_parts=[(label, key, "text_n") for key,label in THEMES]+[(label,f"signal_{i}","low_orders") for i,label in enumerate(SIGNALS)]
    chart_calc=wb.add_worksheet("Calc_Feedback")
    chart_calc.hide_gridlines(2); chart_calc.set_column("A:D",25)
    chart_calc.write_row(0,0,["Theme or evidence","Orders","Base n","Share"],formats["header"])
    for i,(label,key,den) in enumerate(label_parts,1):
        chart_calc.write_string(i,0,label)
        chart_calc.write_formula(i,1,"="+scope_sum(key),formats["int"],row[key])
        chart_calc.write_formula(i,2,"="+scope_sum(den),formats["int"],row[den])
        chart_calc.write_formula(i,3,f'=IFERROR(B{i+1}/C{i+1},"")',formats["pct"],rat(key,den))
    for first,last,anchor,title,color in ((1,6,"B9","Which themes appear in written feedback?",BERRY),(7,10,"P9","Who should review low-rating evidence?",DUST)):
        subset=label_parts[first-1:last]
        c=make_chart("bar",title,["Calc_Feedback",first,0,last,0],["Calc_Feedback",first,3,last,3],
             color,"0%",[rat(key,den) for _,key,den in subset],[label for label,_,_ in subset],548,209)
        cust.insert_chart(anchor,c,{"x_offset":3,"y_offset":4})
    tab_section(cust,19,"Category quality  /  single-item orders delivered on time")
    customer_fields=(("product_category","Category",7,"txt"),("on_time_n","On-time rated n",4,"int"),("on_time_low","On-time 1–2 stars",3,"int"),
        ("on_time_rate","On-time low %",3,"pct"),("delivered_n","Incl. late rated n",3,"int"),("delivered_rate","Incl. late low %",3,"pct"),
        ("text_n","On-time text n",2,"int"),("product_theme_orders","Defect / mismatch",2,"int"))
    cust.set_row(20,25)
    cc=1
    for metric,label,w,fmt in customer_fields:
        merge(cust,20,cc,cc+w-1,label,"header")
        for pos in range(1,MAX_CATEGORIES+1):
            rr=20+pos
            result=refs["Calc_Category"][0].get((*ALL,pos),{}).get(metric)
            width_formula(cust,rr,cc,w,soft(lookup("Calc_Category",metric,f'ScopeKey&"|{pos}"')),
                          result,fmt if pos%2 else "alt_"+fmt)
        cc+=w
    cust.conditional_format("I22:I29",{"type":"formula","criteria":"=AND(ISNUMBER(I22),I22<100)","format":low})
    merge(cust,31,1,27,"Themes use conservative keyword flags and can overlap. Low-rating evidence uses observed delivery status plus flagged text. Unknown means evidence was insufficient.","note")
    merge(cust,32,1,27,"Categories with n ≥ 100 rank first, then low-rating rate. Smaller cohorts are flagged. Defect / mismatch is an order count among written reviews, not verified defects.","note")

    def write_doc(ws,title,sections):
        ws.hide_gridlines(2);ws.set_tab_color(DUST);ws.set_column("A:A",3);ws.set_column("B:I",14)
        ws.set_landscape();ws.set_paper(9);ws.fit_to_pages(1,0)
        ws.merge_range("B2:I3",title,formats["title"])
        rr=4
        for label,content in sections:
            merge(ws,rr,1,8,label,"band")
            rr+=1
            ws.set_row(rr,32+15*(len(content)//125))
            merge(ws,rr,1,8,content,"guide")
            rr+=2
        ws.print_area(0,0,rr,9)
    write_doc(readme,"Olist decision dashboard",[
        ("Purpose","Review how delivery reliability and product experience relate to ratings in Olist’s anonymized historical marketplace sample."),
        ("Start with Executive","The three rose dropdowns control purchase period, customer state and the order’s category. Pick All, a year or an individual month in Purchase period. Delivery and Customer share these selections."),
        ("Dashboard map","Executive shows the five headline metrics and monthly trends. Delivery compares stages, destinations and single-seller lanes. Customer shows review themes, attribution signals and a category comparison."),
        ("Data and formulas","Data_Orders contains the full archive order table. Calc_Scope, Calc_State, Calc_Lane, Calc_Category, Calc_Trend and Calc_Feedback hold the reporting-window values that feed the live formulas and native charts. Lists stores the dropdown options."),
        ("Refresh the project","Run the project pipeline, then python excel/build_dashboard.py from the project folder. The builder reads outputs/olist.duckdb and rewrites this workbook. Close Excel before rebuilding. See docs/excel_dashboard_guide.md."),
        ("Compatibility","The dashboards use dropdowns and live formulas. This workbook contains no slicers or pivot tables. A separately supplied VBA module can be imported into a saved .xlsm copy for recalculation and PDF export."),
        ("Coverage and interpretation","Jan 2017 to Aug 2018 purchase cohorts. The public release is review-heavy and the September–October 2018 tail is sparse. Counts and model findings describe this sample. Evidence signals help route investigations and do not establish causation."),
    ])
    write_doc(defs,"Metric definitions",[
        ("Placed orders and merchandise value","Distinct orders by purchase date. Merchandise value (BRL) is the sum of item prices, excluding freight and including later cancellations. A record with no matched items contributes no merchandise value. Revenue, payouts and profit need settlement data."),
        ("Average actual delivery days","Mean (delivery timestamp minus purchase timestamp) / 24 hours for delivered orders with nonnegative interval. Report valid order count."),
        ("Promise and late rate","Estimated calendar days from purchase date to promised date. Late rate is orders delivered after promised calendar date over delivered orders with valid actual and promised dates. Days late sums positive signed date differences."),
        ("Stage percentiles","P50 and P90 are interpolated elapsed-day percentiles for valid stage intervals in delivered orders. Stages can have different valid n. Single-seller lanes use seller origin state and customer destination state."),
        ("Low-rating rate","Orders with 1 or 2 stars divided by orders with a canonical valid score. One rating per order. See assumptions for review selection."),
        ("Written themes","Orders flagged for a theme divided by orders with written text on the canonical review. Multi-label rules allow multiple themes per order."),
        ("Low-rating evidence","Shares among 1–2-star orders. Delivery and product signals are supporting evidence, and both may occur on one order. Unknown covers low-rated orders without either signal."),
        ("Quality review","Primary cohort is rated, single-item, on-time orders with mapped category. The sensitivity cohort adds late deliveries with valid estimates. Defect / mismatch counts deduplicated written orders flagged for either theme. Highlight denominators under 100."),
    ])
    wb.set_calc_mode("auto")
    for name in ("Calc_Scope","Calc_State","Calc_Lane","Calc_Category","Calc_Trend","Calc_Feedback","Lists"):
        wb.get_worksheet_by_name(name).set_tab_color(DUST)
    wb.close()
    for scope in [ALL,("2018-08","SP","health_beauty"),("2017","RJ","All")]:
        assert scope in scope_data,scope
    checks={}
    for scope in [ALL,("2018-08","SP","health_beauty"),("2017","RJ","All")]:
        s=scope_data[scope]
        p,state,category=scope
        query="""
            SELECT count(*),coalesce(sum(item_value),0),avg(actual_days),avg(is_late),avg(is_low_rating),
                   count(actual_days),count(is_late),count(review_score)
            FROM workbook_orders WHERE purchase_date>=? AND purchase_date<? AND (?='All' OR customer_state=?)
              AND (?='All' OR category=?)
        """
        expected=db.execute(query,[*accepted_times[p],state,state,category,category]).fetchone()
        for a,b in zip((s["orders"],s["value_brl"],s["actual_avg"],
                        s["late_orders"]/s["late_n"],s["low_orders"]/s["rated_n"],
                        s["actual_n"],s["late_n"],s["rated_n"]),expected,strict=True):
            assert abs(a-float(b))<.000001,(scope,a,b)
        expected_exec=dict(zip(("B10","G10","M10","R10","W10"),(float(v) for v in expected[:5]),strict=True))
        expected_del={}
        for rr,(stage,_) in enumerate(STAGES,10):
            stage_check=db.execute(f"""SELECT count({stage}),median({stage}),percentile_cont(.9) WITHIN GROUP (ORDER BY {stage})
                 FROM workbook_orders WHERE purchase_date>=? AND purchase_date<? AND (?='All' OR customer_state=?)
                   AND (?='All' OR category=?)""",[*accepted_times[p],state,state,category,category]).fetchone()
            expected_del.update(dict(zip((f"K{rr}",f"P{rr}",f"U{rr}"),stage_check,strict=True)))
        for report,head in (("Calc_State",14),("Calc_Lane",24)):
            d=refs[report][0].get((*scope,1),{})
            col=1
            for metric,_,w,_ in route_schema:
                expected_del[xl_rowcol_to_cell(head+2,col)]=d.get(metric)
                col+=w
        expected_cust={}
        for rr,(label,key,den) in enumerate(label_parts,2):
            expected_cust[f"B{rr}"]=s[key]
            expected_cust[f"C{rr}"]=s[den]
        checks[SEP.join(scope)]={"Dashboard_Executive":expected_exec,"Dashboard_Delivery":expected_del,"Calc_Feedback":expected_cust}
    output.with_suffix(".qa.json").write_text(json.dumps(checks,indent=2,ensure_ascii=False,default=float),encoding="utf-8")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DB)
    parser.add_argument("--output", type=Path, default=FILE)
    args = parser.parse_args()
    with duckdb.connect(str(args.database),read_only=True) as connection:
        dashboard_builder(connection, args.output)
    print(args.output)
