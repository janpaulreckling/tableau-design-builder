"""Rebuild examples/: run the real pipeline on a brief and keep its inputs and outputs side by side.

Run: .venv/bin/python scripts/build_examples.py

For each example it runs one auto-mode job in this process (same code path as `tdb run --mode auto`),
then copies:
  input/   the brief and the CSVs the job actually read
  output/  the three HTML previews, compare page, design/analysis/verification JSON (cash example; the
           sales and variance examples have one layout, so only analysis/verification JSON),
           and tableau/ = the workbook built from the matched template, its handoff, and the CSV(s) it opens
Machine-specific absolute paths are rewritten to repo-relative ones, and the workbook's
text connection points at '.' (the CSVs sit next to it), so the folder opens on any machine.
Fails if the job fell back to the synthetic demo fixture or the shipped workbook fails validation
(src/tdb/twb_validate.py, including the portable-path check).
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

from tdb import jobs, paths, twb_validate

ROOT = paths.ROOT
# name -> (brief, dataset contract, CSVs the job reads, job output files to keep)
CASH_OUT = ["compare.html", "preview_A.html", "preview_B.html", "preview_C.html",
            "designs.json", "analysis.json", "verification.json"]
EXAMPLES = {
    "cash_close_review": (ROOT / "briefs" / "cash_recon_review_analyst.yaml", ROOT / "datasets" / "cash_recon.yaml",
                          ["cash_items.csv", "close_status.csv"], CASH_OUT),
    "sales_growth": (ROOT / "briefs" / "sales_growth_leadership.yaml", ROOT / "datasets" / "sales_orders.yaml",
                     ["sales_orders.csv"], ["analysis.json", "verification.json"]),
    "finance_variance": (ROOT / "briefs" / "finance_variance_cfo.yaml", ROOT / "datasets" / "budget_actuals.yaml",
                         ["budget_actuals.csv"], ["analysis.json", "verification.json"]),
    "ops_sla": (ROOT / "briefs" / "ops_sla_support_lead.yaml", ROOT / "datasets" / "support_tickets.yaml",
                ["support_tickets.csv"], ["analysis.json", "verification.json"]),
    "ops_sla_uci": (ROOT / "briefs" / "ops_sla_uci_incidents.yaml", ROOT / "datasets" / "uci_incidents.yaml",
                    ["support_tickets.csv"], ["analysis.json", "verification.json"]),
    "ar_aging": (ROOT / "briefs" / "ar_aging_controller.yaml", ROOT / "datasets" / "open_invoices.yaml",
                 ["open_invoices.csv"], ["analysis.json", "verification.json"]),
    "pnl_margin": (ROOT / "briefs" / "pnl_margin_cfo.yaml", ROOT / "datasets" / "pnl_lines.yaml",
                   ["pnl_lines.csv"], ["analysis.json", "verification.json"]),
    "saas_retention": (ROOT / "briefs" / "saas_retention_cro.yaml", ROOT / "datasets" / "mrr_by_customer.yaml",
                       ["mrr_by_customer.csv"], ["analysis.json", "verification.json"]),
    "sales_pipeline": (ROOT / "briefs" / "sales_pipeline_cro.yaml", ROOT / "datasets" / "pipeline_opps.yaml",
                       ["pipeline_opps.csv"], ["analysis.json", "verification.json"]),
}


def scrub(text: str, data_dir: Path) -> str:
    """Replace absolute local paths with portable ones."""
    text = text.replace(str(data_dir), "examples/<name>/input")
    text = text.replace(str(ROOT) + "/", "").replace(str(ROOT), ".")
    return text.replace(str(Path.home()), "~")


def build(name: str, brief: Path, dataset: Path, csvs: list[str], output_files: list[str]) -> Path:
    job_id = jobs.submit(brief, dataset, mode="auto", foreground=True)
    job = paths.jobs_dir() / job_id
    status = json.loads((job / "status.json").read_text())
    if status.get("state") != "handoff_ready":
        sys.exit(f"{name}: job {job_id} ended in state {status.get('state')}")
    analysis = json.loads((job / "analysis.json").read_text())
    if analysis["is_fixture"]:
        sys.exit(f"{name}: job used the synthetic demo fixture; the real export is missing")
    data_dir = Path(analysis["data_source"])
    # the job may read its data from inside the example folder that is rebuilt below: stage it first
    staged = Path(tempfile.mkdtemp(prefix="tdb-example-"))
    for f in csvs:
        shutil.copy(data_dir / f, staged / f)

    dest = ROOT / "examples" / name
    readme = dest / "README.md"  # hand-written (e.g. data source and licence): survives the rebuild
    readme_text = readme.read_text(encoding="utf-8") if readme.exists() else None
    shutil.rmtree(dest, ignore_errors=True)
    (dest / "input").mkdir(parents=True)
    (dest / "output" / "tableau").mkdir(parents=True)

    # the workbook opens the job's CSV copy (adds the rank columns from src/tdb/derive.py); input/ keeps the raw file
    wb_data = Path(analysis.get("workbook_data") or data_dir)
    for f in csvs:
        shutil.copy(wb_data / f, staged / ("wb_" + f))

    if readme_text is not None:
        readme.write_text(readme_text, encoding="utf-8")
    shutil.copy(brief, dest / "input" / "brief.yaml")
    for csv in csvs:
        shutil.copy(staged / csv, dest / "input" / csv)

    for f in output_files:
        (dest / "output" / f).write_text(scrub((job / f).read_text(encoding="utf-8"), data_dir).replace(
            "examples/<name>", f"examples/{name}"), encoding="utf-8")
    for f in ["handoff.md", "handoff.json"]:
        (dest / "output" / "tableau" / f).write_text(scrub((job / "tableau" / f).read_text(encoding="utf-8"), data_dir)
                                                     .replace("examples/<name>", f"examples/{name}"), encoding="utf-8")

    twb_src = Path(status["working_copy"])
    twb = twb_src.read_text(encoding="utf-8")
    twb, n = re.subn(r"(<connection class='textscan' directory=')[^']*(')", r"\1.\2", twb)
    if n == 0:
        sys.exit(f"{name}: no text-file connection found in {twb_src.name}")
    if str(Path.home()) in twb:
        sys.exit(f"{name}: workbook still contains an absolute local path")
    (dest / "output" / "tableau" / twb_src.name).write_text(twb, encoding="utf-8")
    root = ET.fromstring(twb.encode("utf-8"))  # must stay well-formed after the rewrite
    for f in sorted({c.get("filename", "") for c in root.iter("connection") if c.get("class") == "textscan"}):
        shutil.copy(staged / ("wb_" + f), dest / "output" / "tableau" / f)  # the CSVs the workbook opens sit next to it

    result = twb_validate.validate(dest / "output" / "tableau" / twb_src.name, portable=True)
    if not result["ok"]:
        sys.exit(f"{name}: shipped workbook fails validation: {twb_validate.summary(result)}")
    shutil.rmtree(staged, ignore_errors=True)
    print(f"{name}: template {analysis['template']['name']} -> {dest.relative_to(ROOT)} (job {job_id})")
    return dest


def main() -> None:
    for name, (brief, dataset, csvs, output_files) in EXAMPLES.items():
        build(name, brief, dataset, csvs, output_files)


if __name__ == "__main__":
    main()
