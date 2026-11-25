"""Rebuild examples/: run the real pipeline on a brief and keep its inputs and outputs side by side.

Run: .venv/bin/python scripts/build_examples.py

For each example it runs one auto-mode job in this process (same code path as `tdb run --mode auto`),
then copies:
  input/   the brief and the CSVs the job actually read
  output/  the three HTML previews, compare page, design/analysis/verification JSON,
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
from pathlib import Path
from xml.etree import ElementTree as ET

from tdb import jobs, paths, twb_validate

ROOT = paths.ROOT
DATASET = ROOT / "datasets" / "cash_recon.yaml"
EXAMPLES = {"cash_close_review": ROOT / "briefs" / "cash_recon_review_analyst.yaml"}
OUTPUT_FILES = ["compare.html", "preview_A.html", "preview_B.html", "preview_C.html",
                "designs.json", "analysis.json", "verification.json"]
CSVS = ["cash_items.csv", "close_status.csv"]


def scrub(text: str, data_dir: Path) -> str:
    """Replace absolute local paths with portable ones."""
    text = text.replace(str(data_dir), "examples/<name>/input")
    text = text.replace(str(ROOT) + "/", "").replace(str(ROOT), ".")
    return text.replace(str(Path.home()), "~")


def build(name: str, brief: Path) -> Path:
    job_id = jobs.submit(brief, DATASET, mode="auto", foreground=True)
    job = paths.jobs_dir() / job_id
    status = json.loads((job / "status.json").read_text())
    if status.get("state") != "handoff_ready":
        sys.exit(f"{name}: job {job_id} ended in state {status.get('state')}")
    analysis = json.loads((job / "analysis.json").read_text())
    if analysis["is_fixture"]:
        sys.exit(f"{name}: job used the synthetic demo fixture; the real export is missing")
    data_dir = Path(analysis["data_source"])

    dest = ROOT / "examples" / name
    shutil.rmtree(dest, ignore_errors=True)
    (dest / "input").mkdir(parents=True)
    (dest / "output" / "tableau").mkdir(parents=True)

    shutil.copy(brief, dest / "input" / "brief.yaml")
    for csv in CSVS:
        shutil.copy(data_dir / csv, dest / "input" / csv)

    for f in OUTPUT_FILES:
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
        shutil.copy(data_dir / f, dest / "output" / "tableau" / f)  # the CSVs the workbook opens sit next to it

    result = twb_validate.validate(dest / "output" / "tableau" / twb_src.name, portable=True)
    if not result["ok"]:
        sys.exit(f"{name}: shipped workbook fails validation: {twb_validate.summary(result)}")
    print(f"{name}: template {analysis['template']['name']} -> {dest.relative_to(ROOT)} (job {job_id})")
    return dest


def main() -> None:
    for name, brief in EXAMPLES.items():
        build(name, brief)


if __name__ == "__main__":
    main()
