
"""Assemble the two private learning files and package the verified deliverables."""
from pathlib import Path
import json
import re
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]
STUDY=ROOT/".study"
DOCS=ROOT/"docs"

def combine(paths):
    return "\n\n".join(p.read_text(encoding="utf-8-sig").strip() for p in paths)+"\n"

def private_files():
    units=["study_root_start.md","study_data.md","study_models.md","study_excel.md","study_root_end.md"]
    if not all((STUDY/name).is_file() for name in units):
        assert (STUDY/".how_i_thought_about_olist.md").is_file() and (STUDY/"notes_raw.md").is_file()
        return
    study=combine(STUDY/name for name in units)
    count=len(re.findall(r"\S+",study))
    assert 4000 <= count <= 5600,count
    target=STUDY/".how_i_thought_about_olist.md"
    if not target.is_file() or target.read_text(encoding="utf-8") != study:
        temporary=target.with_suffix(".tmp")
        temporary.write_text(study,encoding="utf-8")
        if target.exists():
            target.unlink()
        temporary.replace(target)
    raw=combine(STUDY/name for name in ("root_raw.md","sql_notes.md","ml_decisions.md","excel_raw.md"))
    raw += "\n## Final synthesis\n\n"
    raw += "The stage timing suggested a carrier scan audit. I preferred a matched seller check over attributing fault from transit time alone.\n"
    raw += "The top-rated-risk cluster was exactly the multi-seller flag. That made the simpler operating rule easier to defend.\n"
    raw += "I redrew the cluster chart after noticing status cohorts mixed with k-means labels. The stage legend was moved away from the longest bar.\n"
    raw += "I kept the workbook screenshots in the walkthrough and cropped only print margins so Excel remains the live tool.\n"
    (STUDY/"notes_raw.md").write_text(raw,encoding="utf-8")
    print(f"Compiled private study guide: {count} words")

def package():
    include_study={"notes_raw.md",".how_i_thought_about_olist.md"}
    dest=ROOT.parent/"Olist Decision Portfolio.zip"
    with ZipFile(dest,"w",ZIP_DEFLATED,compresslevel=5) as z:
        entry=ZipInfo(f"{ROOT.name}/.study/")
        entry.external_attr=0x12
        z.writestr(entry,b"")
        for directory in ("data","sql","notebooks","outputs","deck","excel","docs",".study"):
            for file in sorted((ROOT/directory).rglob("*")):
                if not file.is_file() or "__pycache__" in file.parts or file.suffix.lower() in {".pyc",".wal"}:
                    continue
                if directory==".study" and file.name not in include_study:
                    continue
                if file.name.startswith("~$") or file.name=="model_staging.duckdb":
                    continue
                arcname=f"{ROOT.name}/{file.relative_to(ROOT).as_posix()}"
                if directory==".study":
                    entry=ZipInfo.from_file(file,arcname)
                    entry.external_attr|=0x02
                    z.writestr(entry,file.read_bytes(),compress_type=ZIP_DEFLATED)
                else:
                    z.write(file,arcname)
    with ZipFile(dest) as z:
        assert z.testzip() is None
        print(f"Verified {len(z.namelist())} entries in {dest.name}")

if __name__=="__main__":
    private_files()
    package()
