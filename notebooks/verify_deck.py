
"""Check the published deck against its SQL trace and rendered PDF."""
from hashlib import sha256
from pathlib import Path
import json
import math
from zipfile import ZipFile
import duckdb
from pptx import Presentation
import pypdfium2 as pdfium

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"outputs"
DECK=ROOT/"deck"

def rows(conn,query,args):
    cur=conn.execute(query,args)
    columns=[c[0] for c in cur.description]
    return [dict(zip(columns,row)) for row in cur.fetchall()]

def normal(row):
    return json.dumps(row,sort_keys=True,default=str)

def main():
    trace=json.loads((OUT/"slide_metric_trace.json").read_text(encoding="utf-8"))
    count=values=0
    with duckdb.connect(str(OUT/"olist.duckdb"),read_only=True) as db:
        for name,source in trace["queries"].items():
            query,args=(source,[]) if isinstance(source,str) else (source["query"],[source["parameter"]])
            actual=rows(db,query,args)
            assert sorted(map(normal,actual))==sorted(map(normal,trace[name])),name
            count+=1
            values+=sum(len(row) for row in actual)
    path=DECK/"olist_executive_deck.pptx"
    p=Presentation(path)
    sounds=[s.notes_slide.notes_text_frame.text for s in p.slides]
    assert len(p.slides)>=23 and all(len(s.split())>=38 for s in sounds)
    charts=sorted(OUT.glob("finding_*.png"))+sorted(OUT.glob("appendix_*.png"))
    # Charts use exact bitmap bytes, while screenshots are cropped at embed time.
    with ZipFile(path) as z:
        pngs={sha256(z.read(name)).hexdigest() for name in z.namelist() if name.startswith("ppt/media/") and name.endswith(".png")}
    assert all(sha256(path.read_bytes()).hexdigest() in pngs for path in charts),[path.name for path in charts if sha256(path.read_bytes()).hexdigest() not in pngs]
    doc=pdfium.PdfDocument(DECK/"olist_executive_deck.pdf")
    assert len(doc)==len(p.slides)
    pages=[doc[i].get_textpage().get_text_range() for i in range(len(doc))]
    lane=trace["lanes"][0]
    quality=trace["quality"][0]
    unknown=next(r for r in trace["attribution"] if r["definition"]=="Recorded late or text cue" and r["attribution"]=="Unknown")
    view=json.loads((ROOT/"excel/olist_dashboard.qa.json").read_text(encoding="utf-8"))["All|All|All"]
    matched=[]
    def compare(sheet,address,value):
        actual=view[sheet][address]
        if isinstance(value,str) and not isinstance(actual,(float,int)):
            assert actual==value,(sheet,address,value,actual)
        else:
            assert math.isclose(float(actual),float(value),rel_tol=1e-10,abs_tol=1e-7),(sheet,address,value,actual)
        matched.append(f"{sheet}!{address}")
    for address,metric in zip(("B10","G10","M10","R10","W10"),("orders","item_value","avg_actual_days","late_rate","low_rating_rate")):
        compare("Dashboard_Executive",address,trace["kpi"][0][metric])
    for address,metric in zip(("B27","G27","J27","L27","N27","P27","R27"),
                              ("lane","late_n","late_orders","late_rate","avg_actual_days","avg_promised_days","excess_late_days")):
        compare("Dashboard_Delivery",address,lane[metric])
    for i,theme in enumerate(("late_delivery","never_arrived","wrong_item","defective","description_mismatch","praise"),2):
        row=next(r for r in trace["themes"] if r["cohort"]=="All written" and r["theme"]==theme)
        compare("Calc_Feedback",f"B{i}",row["orders"])
        compare("Calc_Feedback",f"C{i}",row["n"])
    for i,label in enumerate(("Delivery signal","Product signal","Both signals","Unknown"),8):
        row=next(r for r in trace["attribution"] if r["definition"]=="Recorded late or text cue" and r["attribution"]==label)
        compare("Calc_Feedback",f"B{i}",row["orders"])
        compare("Calc_Feedback",f"C{i}",row["n"])
    executive_tokens=[f"{lane['excess_late_days']:,.0f}",f"{lane['late_orders']:,.0f}",
                      f"{quality['on_time_low_rate']:.1%}",f"{quality['on_time_low_n']:,.0f}/{quality['on_time_rated_n']:,.0f}",
                      f"{unknown['share']:.1%}", f"{unknown['orders']:,.0f}/{unknown['n']:,.0f}"]
    assert all(token in pages[1] for token in executive_tokens),[t for t in executive_tokens if t not in pages[1]]
    check={"trace_queries":count,"trace_values":values,"slides":len(p.slides),"embedded_source_charts":len(charts),
           "executive_pdf_numbers_checked":executive_tokens,"has_notes_all_slides":True,"workbook_deck_matches":matched}
    (OUT/"deck_verification.json").write_text(json.dumps(check,indent=2),encoding="utf-8")
    print(json.dumps(check,indent=2))

if __name__=="__main__":
    main()
