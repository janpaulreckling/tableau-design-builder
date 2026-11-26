"""One headless validator for every .twb the tool ships: templates, working copies and examples.

Checks what makes a workbook fail to open or open broken in Tableau Desktop:
XML well-formedness, Tableau datatypes, fields that exist in the CSV the workbook reads,
balanced calculated-field formulas, fields declared per worksheet, KPI cards outside every filter
action, and dashboard zone geometry (unique ids, real sheets,
inside the canvas, no overlaps). A check passes only when it is exactly True; a failing check
carries the list of problems. Rendering itself still needs Tableau Desktop.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from . import twb_build

TYPES = {"integer", "real", "string", "date", "datetime", "boolean"}
BUILTIN_FIELDS = {"Multiple Values"}  # Tableau's own text field for Measure Values; never declared (Desktop-saved)
INFO_KEYS = ("floating_zones", "canvas_px", "no_hidden_zones")  # informational, not pass/fail


def _balanced(formula: str) -> bool:
    body = re.sub(r'"[^"]*"|\'[^\']*\'', "", formula)  # ignore brackets inside string literals
    return body.count("(") == body.count(")") and body.count("[") == body.count("]")


def validate(twb: Path, csv_dir: Path | None = None, portable: bool = False) -> dict[str, Any]:
    """Validate a workbook. `csv_dir` holds the CSV(s) it reads (defaults to its own folder when the
    connection is relative). `portable=True` also requires a relative data path and no local paths."""
    text = twb.read_text(encoding="utf-8")
    checks: dict[str, Any] = {}
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as e:
        return {"ok": False, "checks": {"well_formed_xml": [str(e)]}, "info": {}}
    checks["well_formed_xml"] = True

    bad_types = []
    for ds in root.iter("datasource"):
        for c in ds.findall("column"):
            if c.get("datatype") not in TYPES:
                bad_types.append(f"{c.get('name')}: {c.get('datatype')}")
    for rel in root.iter("relation"):  # the text connection's own column list (CSV schema)
        for cols in rel.findall("columns"):
            for c in cols.findall("column"):
                if c.get("datatype") not in TYPES:
                    bad_types.append(f"{rel.get('name')}.{c.get('name')}: {c.get('datatype')}")
    for mr in root.iter("metadata-record"):
        if mr.get("class") == "column" and mr.findtext("local-type") not in TYPES:
            bad_types.append(f"{mr.findtext('remote-name')}: {mr.findtext('local-type')}")
    checks["datatypes_valid"] = bad_types or True

    bad_formulas = [f"{c.get('name')}: {calc.get('formula')}"
                    for ds in root.iter("datasource") for c in ds.findall("column")
                    for calc in c.findall("calculation")
                    if calc.get("class") == "tableau" and not _balanced(calc.get("formula") or "")]
    checks["formulas_balanced"] = bad_formulas or True

    # A 'checkdropdown' filter card is a dropdown in Desktop but a clipped checkbox list on Tableau Public.
    dropdowns = sorted({z.get("param") or z.get("name") or "?" for z in root.iter("zone")
                        if z.get("mode") == "checkdropdown"})
    checks["no_dropdown_filters"] = dropdowns or True

    # A static mark colour in a pane that also maps colour through <encodings> overrides the palette (every mark one colour).
    overrides = []
    for ws in root.iter("worksheet"):
        for pane in ws.iter("pane"):
            if pane.find("encodings/color") is None:
                continue
            if any(f.get("attr") == "color" for sr in pane.iter("style-rule") if sr.get("element") == "mark"
                   for f in sr.findall("format")):
                overrides.append(str(ws.get("name")))
    checks["no_static_colour_override"] = sorted(set(overrides)) or True

    # every field a worksheet uses must be declared in its <datasource-dependencies>, or Desktop renders it empty
    undeclared: list[str] = []
    for ws in root.iter("worksheet"):
        view = ws.find("table/view")
        if view is None:
            continue
        declared = {c.get("name", "").strip("[]") for dep in view.findall("datasource-dependencies")
                    for c in (*dep.findall("column"), *dep.findall("column-instance"))}
        body = re.sub(r"<datasource-dependencies.*?</datasource-dependencies>", "",
                      ET.tostring(ws, encoding="unicode"), flags=re.S)
        refs = {u for u in re.findall(r"\[federated\.[^\]]+\]\.\[([^\]]+)\]", body)
                if not u.startswith(":") and u not in BUILTIN_FIELDS}
        undeclared += [f"{ws.get('name')}: {u}" for u in sorted(refs - declared)]
    checks["fields_declared"] = undeclared or True

    # brushing & linking: a filter action never starts on a KPI card and never filters one (the headline stays stable)
    kpis = {str(ws.get("name")) for ws in root.iter("worksheet") if str(ws.get("name")).startswith("KPI ")}
    kpi_filtered: list[str] = []
    for act in root.iter("action"):
        cmd, src = act.find("command"), act.find("source")
        if cmd is None or cmd.get("command") != "tsc:tsl-filter" or src is None or not src.get("worksheet"):
            continue
        exclude = {v for p in cmd.findall("param") if p.get("name") == "exclude"
                   for v in (p.get("value") or "").split(",")}
        if src.get("worksheet") in kpis:
            kpi_filtered.append(f"{act.get('caption')}: starts on {src.get('worksheet')}")
        kpi_filtered += [f"{act.get('caption')}: filters {k}" for k in sorted(kpis - exclude)]
    checks["kpi_cards_never_filtered"] = kpi_filtered or True

    # fields that exist in the CSV the workbook reads
    conns = [c for c in root.iter("connection") if c.get("class") == "textscan"]
    missing: list[str] = []
    for conn in conns:
        d = conn.get("directory") or "."
        base = csv_dir or (Path(d) if Path(d).is_absolute() else twb.parent / d)
        f = base / (conn.get("filename") or "")
        if not f.is_file():
            missing.append(f"data file not found: {f.name}")
            continue
        with f.open(newline="", encoding="utf-8-sig") as fh:
            header = set(next(csv.reader(fh), []))
        ws_text = text[text.find("<worksheets>"):] if "<worksheets>" in text else ""
        calc_text = " ".join(c.get("formula") or "" for c in root.iter("calculation"))
        top = root.find("datasources")
        for ds in (list(top) if top is not None else []):
            for c in ds.findall("column"):
                name = (c.get("name") or "").strip("[]")
                if c.find("calculation") is not None or name.startswith(":") or name in header:
                    continue
                pat = re.escape(name)
                used = re.search(rf"\[{pat}\]|:{pat}:", ws_text) or f"[{name}]" in calc_text
                if used:
                    missing.append(name)
        for mr in root.iter("metadata-record"):
            if mr.get("class") == "column" and mr.findtext("remote-name") not in header:
                missing.append(str(mr.findtext("remote-name")))
    checks["fields_in_csv"] = sorted(set(missing)) or True

    if portable:
        abs_dirs = [c.get("directory") for c in conns if Path(c.get("directory") or ".").is_absolute()]
        local = re.findall(r"/Users/[^'\"<\s]*", text)
        checks["portable_paths"] = (abs_dirs + local) or True

    info: dict[str, Any] = {}
    worksheets = set(re.findall(r"<worksheet name='([^']*)'", text))
    dashboards = list(re.finditer(r"<dashboard name='([^']*)'>", text))
    for m in dashboards:
        dash = m.group(1).replace("&apos;", "'")
        sz = re.search(r"<size [^>]*maxheight='(\d+)'[^>]*maxwidth='(\d+)'", text[m.end():m.end() + 2000])
        size = (int(sz.group(2)), int(sz.group(1))) if sz else (1200, 820)
        for k, v in twb_build.validate(text, dash, size, worksheets).items():
            key = k if len(dashboards) == 1 else f"{dash}: {k}"
            (info if k in INFO_KEYS else checks)[key] = v
    ok = all(v is True for v in checks.values())
    return {"ok": ok, "checks": checks, "info": info}


def summary(result: dict[str, Any]) -> str:
    failed = {k: v for k, v in result["checks"].items() if v is not True}
    return "PASSED" if result["ok"] else "FAILED: " + "; ".join(f"{k}={v}" for k, v in failed.items())
