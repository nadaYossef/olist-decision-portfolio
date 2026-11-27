
"""Rebuild Olist SQL, models, workbook, deck and checks from the project inputs."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

def run(name,*args):
    print(f"\n{Path(name).name}",flush=True)
    subprocess.run([sys.executable,"-X","utf8",str(ROOT/name),*(str(a) for a in args)],cwd=ROOT,check=True)

def powershell(script,*args):
    executable=shutil.which("pwsh")
    if not executable:
        raise SystemExit("PowerShell 7 and desktop Excel/PowerPoint are required for the native publish step.")
    subprocess.run([executable,"-NoProfile","-ExecutionPolicy","Bypass","-File",str(ROOT/script),*(str(a) for a in args)],
                   cwd=ROOT,check=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path,help="Explicit path to archive.zip if the data folder is empty")
    parser.add_argument("--analysis-only",action="store_true",help="Run SQL, audit and models without publishing Office files")
    parser.add_argument("--release-only",action="store_true",help="Verify and publish from the existing canonical database")
    args=parser.parse_args()
    if args.analysis_only and args.release_only:
        parser.error("Choose one mode.")
    if not args.release_only:
        arguments=("--archive",args.archive.resolve()) if args.archive else ()
        run("notebooks/run_sql.py",*arguments)
        run("notebooks/audit_data.py")
        run("notebooks/verify_data.py")
        run("notebooks/analyses.py")
    run("notebooks/verify_portfolio.py")
    if args.analysis_only:
        return
    run("excel/build_dashboard.py")
    workbook=ROOT/"excel"/"olist_dashboard.xlsx"
    render=ROOT/"excel"
    powershell("excel/verify_dashboard.ps1","-WorkbookPath",workbook,"-RenderDirectory",render)
    run("excel/verify_dashboard.py","--workbook",workbook,"--render-dir",render)
    run("excel/verify_report_queries.py")
    run("deck/build_deck.py")
    powershell("deck/render_deck.ps1")
    run("notebooks/render_pdf.py","deck/olist_executive_deck.pdf","deck/renders")
    run("notebooks/verify_deck.py")
    print("Built workbook and deck. Open the contact sheets to review the visual layout.")

if __name__=="__main__":
    main()
