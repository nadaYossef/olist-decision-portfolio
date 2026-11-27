
"""Render a report and contact sheets for visual review."""
import argparse
from pathlib import Path
import pypdfium2 as pdfium
from PIL import Image, ImageOps, ImageDraw

parser = argparse.ArgumentParser()
parser.add_argument("pdf",type=Path)
parser.add_argument("destination",type=Path)
args = parser.parse_args()
args.destination.mkdir(parents=True,exist_ok=True)
with pdfium.PdfDocument(args.pdf) as doc:
    sheets = []
    for i, page in enumerate(doc, 1):
        image = page.render(scale=1.52).to_pil().convert("RGB")
        image.save(args.destination/f"page-{i:02}.png")
        thumb = ImageOps.contain(image,(490,277))
        if (i-1)%6 == 0:
            sheets.append(Image.new("RGB",(1020,909),"#EBD9DF"))
        x,y = 10+((i-1)%2)*510, 9+((i-1)%6//2)*303
        sheets[-1].paste(thumb,(x,y))
        ImageDraw.Draw(sheets[-1]).text((x,y+279),f"Page {i}",fill="#231520")
    for i,sheet in enumerate(sheets,1):
        sheet.save(args.destination/f"contact-{i:02}.png")
    print(f"Rendered {len(doc)} pages")
