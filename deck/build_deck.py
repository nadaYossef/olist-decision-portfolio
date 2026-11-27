
"""Build the executive slides and figures from the shared database."""
import argparse
from io import BytesIO
import json
import math
import textwrap
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter, StrMethodFormatter
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
DECK = ROOT / "deck"
BLUSH, ROSE, BERRY, CREAM, DUST = "#FDE8EE", "#E75480", "#8E3B5A", "#FFF8F5", "#D98695"
INK, MUTED, GRID, TEAL = "#361F2B", "#684F5B", "#E8CED8", "#256960"
CONF = {"JAN2017": "Jan 2017", "AUG2018": "Aug 2018"}
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 11, "text.color": INK,
    "axes.labelcolor": INK, "axes.edgecolor": GRID, "xtick.color": INK,
    "ytick.color": INK, "axes.spines.top": False, "axes.spines.right": False,
    "figure.facecolor": CREAM, "axes.facecolor": CREAM, "axes.axisbelow": True,
})

def px(h):
    return RGBColor.from_string(h.strip("#"))

def pct(x):
    return f"{x:.1%}"

def num(x):
    return f"{x:,.0f}"

def save_chart(fig, key):
    path = OUT / f"{key}.png"
    fig.savefig(path, dpi=178, facecolor=CREAM, bbox_inches="tight", pad_inches=.23)
    plt.close(fig)
    return path

def horizontal(key, labels, values, xlabel, exact=None, colors=None):
    fig, ax = plt.subplots(figsize=(8.2, 3.85), layout="constrained")
    y = list(range(len(labels)))
    scale = max(max(values), .001)
    ax.barh(y, values, color=colors or [BERRY] + [DUST] * (len(labels)-1), height=.56)
    ax.set_yticks(y, labels)
    ax.invert_yaxis()
    ax.set_xlim(0, scale * 1.29)
    ax.set_xlabel(xlabel)
    if "Share of" in xlabel or ("%" in xlabel and scale <= 1):
        ax.xaxis.set_major_formatter(PercentFormatter(xmax=1,decimals=0))
    else:
        ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}") if scale >= 10 else StrMethodFormatter("{x:.1f}"))
    ax.xaxis.grid(color=GRID, alpha=.65)
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)
    for i, value in enumerate(values):
        label = exact[i] if exact else num(value)
        ax.text(value + scale * .027, i, label, va="center", size=10, color=INK, weight="bold")
    return save_chart(fig, key)

def grouped(key, labels, columns, xlabel, numbers=True):
    fig, ax = plt.subplots(figsize=(8.2, 3.9), layout="constrained")
    y = list(range(len(labels)))
    maxval = max(max(values) for _, values in columns)
    width = .66 / len(columns)
    for j, (label, values) in enumerate(columns):
        positions = [i + (j-(len(columns)-1)/2)*width for i in y]
        ax.barh(positions, values, height=width*.85, color=[BERRY, DUST, TEAL][j], label=label)
        if numbers:
            for a,b in zip(positions,values):
                ax.text(b + maxval*.014,a,f"{b:.1f}",va="center",size=9)
    ax.set_yticks(y,labels)
    ax.set_xlim(0,maxval*1.15 if maxval else 1)
    ax.invert_yaxis()
    ax.xaxis.grid(color=GRID,alpha=.65)
    ax.tick_params(axis="y",length=0)
    ax.spines["left"].set_visible(False)
    ax.set_xlabel(xlabel)
    ax.legend(loc="upper right", frameon=False)
    return save_chart(fig,key)

def box(slide, x,y,w,h, fill=CREAM, rounded=True):
    s = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE,
                               Inches(x),Inches(y),Inches(w),Inches(h))
    s.fill.solid()
    s.fill.fore_color.rgb = px(fill)
    s.line.fill.background()
    if rounded:
        s.adjustments[0] = .12
    return s

def txt(slide, text, x,y,w,h, size=20, color=INK, bold=False, align=PP_ALIGN.LEFT):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = shape.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0)
    tf.margin_top = tf.margin_bottom = Inches(0)
    for i, line in enumerate(text.split("\n")):
        p = tf.paragraphs[0] if i==0 else tf.add_paragraph()
        p.text = line
        p.alignment = align
        p.space_after = Pt(6 if len(text.split("\n")) > 1 else 0)
        p.font.name = "Aptos"
        p.font.size = Pt(size)
        p.font.bold = bold
        p.font.color.rgb = px(color)
    return shape

def fit_picture(slide,path,x,y,w,h,crop_dashboard=False):
    with Image.open(path) as im:
        source=str(path)
        if crop_dashboard:
            sw,sh=im.size
            bounds=(int(sw*.045),int(sh*.045),int(sw*.955),int(sh*.83))
            im=im.crop(bounds)
            source=BytesIO()
            im.save(source,format="PNG")
            source.seek(0)
        iw,ih=im.size
    factor=min(w/iw,h/ih)
    nw,nh=iw*factor,ih*factor
    slide.shapes.add_picture(source,Inches(x+(w-nw)/2),Inches(y+(h-nh)/2),
                             width=Inches(nw),height=Inches(nh))

class Deck:
    def __init__(self):
        self.file = Presentation()
        self.file.slide_width = Inches(13.333)
        self.file.slide_height = Inches(7.5)

    def slide(self, title, notes, source="", section="EXECUTIVE BRIEF", cover=False):
        slide = self.file.slides.add_slide(self.file.slide_layouts[6])
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = px(BLUSH)
        txt(slide, section, .62,.38,11,.22,11,BERRY,True)
        if not cover:
            txt(slide,title,.62,.74,12.06,1.18,32,INK,True)
        box(slide,.62,7.02,12.1,.016,GRID,False)
        txt(slide,source or "Olist historical case study  /  Jan 2017–Aug 2018 purchase cohort",
            .62,7.12,11.55,.23,10,MUTED)
        txt(slide,f"{len(self.file.slides):02}",12.13,7.10,.53,.26,11,BERRY,True,PP_ALIGN.RIGHT)
        slide.notes_slide.notes_text_frame.text = notes
        return slide

    def finding(self,title,chart,implication,action,notes,source):
        s=self.slide(title,notes,source,section="FINDINGS")
        box(s,.62,2.04,8.20,4.68)
        fit_picture(s,chart,.72,2.15,8.0,4.43)
        box(s,9.04,2.04,3.67,4.68)
        txt(s,"SO WHAT",9.29,2.33,3.15,.23,11,BERRY,True)
        txt(s,implication,9.29,2.73,3.09,1.33,19,INK)
        txt(s,"RECOMMENDATION",9.29,4.33,3.12,.23,11,BERRY,True)
        txt(s,action,9.29,4.73,3.09,1.61,19,INK)

    def cards(self,title,cards,notes,source="",section="OPERATIONS DECISIONS"):
        s=self.slide(title,notes,source,section)
        w=3.91
        for i,(heading,body) in enumerate(cards):
            x=.62+i*4.09
            box(s,x,2.10,w,4.44)
            box(s,x+.23,2.40,.48,.066,ROSE,False)
            txt(s,heading,x+.23,2.66,w-.46,.89,22,BERRY,True)
            txt(s,body,x+.23,3.63,w-.46,2.65,19,INK)
        return s

    def rows(self,title,rows,notes,source="",section="OPERATIONS DECISIONS"):
        s=self.slide(title,notes,source,section)
        for i,(label,value) in enumerate(rows):
            y=2.04+i*1.17
            box(s,.62,y,12.08,1.0)
            txt(s,label,.90,y+.16,3.07,.70,18,BERRY,True)
            txt(s,value,4.02,y+.16,8.35,.74,18,INK)
        return s

    def screenshot(self,title,path,caption,notes):
        s=self.slide(title,notes,"Workbook snapshot  /  use live filters in Excel",section="DASHBOARD WALKTHROUGH")
        box(s,.62,2.02,12.08,4.90)
        fit_picture(s,path,.83,2.08,11.65,4.36,crop_dashboard=True)
        txt(s,caption,1.08,6.49,11.19,.34,14,BERRY,True,PP_ALIGN.CENTER)

    def save(self):
        self.file.save(DECK/"olist_executive_deck.pptx")

def db_rows(db,query,args=None):
    cursor=db.execute(query,args or [])
    fields=[c[0] for c in cursor.description]
    return [dict(zip(fields,row)) for row in cursor.fetchall()]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--draft", action="store_true", help="allow workbook previews to be absent")
    args=parser.parse_args()
    from executive_story import build
    with duckdb.connect(str(OUT/"olist.duckdb"),read_only=True) as db:
        build(db,args.draft)

if __name__=="__main__":
    main()
