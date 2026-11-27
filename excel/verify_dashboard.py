"""Scan all saved cells and compare Excel/LibreOffice cached defaults to DuckDB."""
import argparse
import json
import math
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import pypdfium2

NS = {"xls":"http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = {"r":"http://schemas.openxmlformats.org/package/2006/relationships"}
ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

def cached_cells(path, expected):
    errors = []
    seen = 0
    checked = 0
    with ZipFile(path) as z:
        strings = (
            ["".join(n.text or "" for n in si.findall(".//xls:t",NS)) for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
            if "xl/sharedStrings.xml" in z.namelist() else []
        )
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        relationships = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        targets = {r.get("Id"): r.get("Target").lstrip("/") for r in relationships}
        for sheet in wb.findall("xls:sheets/xls:sheet", NS):
            name = sheet.get("name")
            target = targets[sheet.get(ID)]
            if not target.startswith("xl/"):
                target = "xl/" + target
            pool = expected.get(name,{})
            validated = set()
            with z.open(target) as f:
                for _, e in ET.iterparse(f,events=("end",)):
                    if e.tag.endswith("}c"):
                        seen += 1
                        address = e.get("r")
                        typ = e.get("t")
                        raw = e.findtext("xls:v",namespaces=NS)
                        if typ == "e":
                            errors.append((name,address,raw))
                        if address in pool:
                            value = pool[address]
                            actual = strings[int(raw)] if typ=="s" and raw is not None else raw
                            if value is None:
                                assert actual in ("",None),(name,address,value,actual)
                            elif isinstance(value,(float,int)):
                                assert actual is not None and math.isclose(float(actual),value,rel_tol=1e-12,abs_tol=1e-6),(name,address,value,actual)
                            else:
                                assert value==actual,(name,address,value,actual)
                            validated.add(address)
                            checked+=1
                        e.clear()
                    elif e.tag.endswith("}row"):
                        e.clear()
            assert validated == set(pool),(name,sorted(set(pool)-validated))
    assert not errors,errors[:10]
    print(path.name, f"scanned {seen:,} cells, checked {checked} default values, zero errors")

def png(directory):
    for stem in ("preview_executive","preview_delivery","preview_customer"):
        pdf = directory / f"{stem}.pdf"
        with pypdfium2.PdfDocument(pdf) as document:
            assert len(document)==1, (pdf,len(document))
            document[0].render(scale=1.65).to_pil().save(directory/f"{stem}.png")
        print(stem)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workbook", type=Path)
    parser.add_argument("--expected",type=Path)
    parser.add_argument("--render-dir",type=Path)
    args=parser.parse_args()
    if args.workbook:
        expected_path=args.expected or args.workbook.with_suffix(".qa.json")
        expected=json.loads(expected_path.read_text(encoding="utf-8"))
        cached_cells(args.workbook,expected["All|All|All"])
    if args.render_dir:
        png(args.render_dir)
