"""Tableau handoff.

`build_native` (auto mode) delivers the matched template's own layout: a copy of the blueprint
from /templates with its data connection pointed at the dataset, plus validation and a checklist.

`build` (`tdb choose A|B|C`) rebuilds one design's layout inside a copy of the template and writes
a precise spec: sheet mapping, chart types, zone geometry, interaction rules, preserved calculations.
A rebuild re-zones the dashboard, so a styled template loses part of its card styling.

Templates are never written; every output is a separate working copy. Tableau rendering stays
UNVERIFIED until someone opens it (`tdb inspect-tableau`).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from . import data as D
from . import paths, twb_build, twb_validate, workbook

MARK_FOR_KIND = {
    "kpi_band": "Text (BANs: one measure per sheet or Measure Names on Columns)",
    "kpi_strip": "Text (compact BANs)",
    "action_table": "Text table, sorted by severity rank then age desc",
    "top_n_table": "Text table with Top-N filter (5 by SUM(amount), review rows only)",
    "ranked_bars": "Bar, horizontal, sorted descending, value labels on",
    "column_bars": "Bar, vertical, aging buckets in canonical order",
    "headline": "Text sheet driven by a string calculation (or a Text object fed by BAN sheets)",
    "part_to_whole": "Bar, stacked, Percent of Total (table across), colour = status",
    "footnote": "Text object",
    "heatmap": "Square (highlight table), colour = COUNT sequential blue, label = COUNT + SUM(amount)",
    "context_table": "Text table (exception reason x tier), counts",
}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def _template_cfg(job: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    """Base workbook for `tdb choose` rebuilds: an explicit `tableau_template` in the dataset contract
    wins (used to pin a fixture in tests); otherwise the template matched for this job. Auto mode
    (build_native) ignores the pin and always ships the matched template; use --template to force one."""
    pinned: dict[str, Any] = cfg.get("tableau_template") or {}
    if pinned.get("path"):
        return pinned
    tm = json.loads((job / "analysis.json").read_text()).get("template") or {}
    if not tm.get("path"):
        return {}
    return {"path": tm["path"], "dashboard": tm["dashboard"], "name": tm["name"],
            "permission": f"template library: {tm['name']} ({tm.get('use_case', '')})"}


def _point_at_data(text: str, data_dir: Path) -> str:
    return re.sub(r"(<connection class='textscan' directory=')[^']*(')",
                  lambda m: m.group(1) + str(data_dir).replace("&", "&amp;").replace("'", "&apos;") + m.group(2), text)


def build_native(job: Path) -> dict[str, Any]:
    """Auto mode: the matched template's own layout, pointed at this job's data, validated."""
    analysis = json.loads((job / "analysis.json").read_text())
    tm = analysis["template"]
    src = Path(tm["path"])
    data_dir = Path(analysis.get("workbook_data") or analysis["data_source"])
    out_dir = job / "tableau"
    out_dir.mkdir(exist_ok=True)
    working_copy = out_dir / f"{src.stem}.twb"
    working_copy.write_text(_point_at_data(src.read_text(encoding="utf-8"), data_dir), encoding="utf-8")
    check = twb_validate.validate(working_copy, csv_dir=data_dir)
    result: dict[str, Any] = {
        "label": "TABLEAU WORKBOOK - template layout, rendering UNVERIFIED",
        "template": {k: tm[k] for k in ("name", "use_case", "chosen_by", "reasons", "warnings")},
        "template_sha256": _sha(src), "working_copy": str(working_copy), "data_dir": str(data_dir),
        "validation": check, "validation_summary": twb_validate.summary(check),
        "design_previews": ("compare.html (designs A/B/C); `tdb choose <job> A|B|C` rebuilds one inside this template"
                            if (job / "compare.html").exists() else ""),
        "dropped_interactions": [], "tableau_rendering": "UNVERIFIED", "created_at": time.time(),
    }
    (out_dir / "handoff.json").write_text(json.dumps(result, indent=1))
    from . import templates as TL
    spec = TL.load_manifest().get(tm["name"], {})
    vfile = job / "verification.json"
    metrics = json.loads(vfile.read_text()).get("metrics", {}) if vfile.exists() else {}
    req_file = job / "request.json"
    labels = ({k: (m["label"], m["unit"]) for k, m in D.load_config(Path(json.loads(req_file.read_text())["dataset"]))
               ["metrics"].items()} if req_file.exists() and metrics else {})
    shown = [f"{labels[k][0]}: {D.fmt_value(float(v), labels[k][1])}" for k, v in metrics.items() if k in labels]
    (out_dir / "handoff.md").write_text(_native_markdown(result, spec, shown))
    from .jobs import log, write_status
    if not check["ok"]:
        log(job, f"native template workbook {working_copy.name}: {result['validation_summary']}")
        raise RuntimeError(f"workbook validation failed: {result['validation_summary']}")
    write_status(job, state="handoff_ready", chosen="template", handoff=str(out_dir / "handoff.md"),
                 working_copy=str(working_copy), tableau_rendering="UNVERIFIED")
    log(job, f"native template workbook {working_copy.name}: {result['validation_summary']}")
    return result


def _rationale_md(spec: dict[str, Any]) -> list[str]:
    rat = (spec.get("design") or {}).get("rationale") or {}
    if not rat:
        return []
    out = ["", "## Design rationale", "", f"- **Why this template:** {rat.get('why', '')}"]
    out += [f"- **Chart:** {c}" for c in rat.get("charts", [])]
    out += [f"- **Colour:** {rat.get('colour', '')}", f"- **Interaction:** {rat.get('interaction', '')}"]
    return out


PUBLISH_STEPS = [
    "Open the `.twb` in Tableau Desktop and confirm the dashboard looks right.",
    "On the Data Source tab, switch the connection from Live to **Extract** (Tableau Public rejects live CSV connections).",
    "File > Save As > **Tableau Packaged Workbook (.twbx)**; the extract is bundled under `Data/`.",
    "Server > Tableau Public > Save to Tableau Public.",
]
PUBLISH_CHECK = "- [ ] After publishing to Tableau Public: accent colours and mark labels look the same as in Desktop"


def _publish_md() -> list[str]:
    return ["", "## Publish to Tableau Public (manual, optional)", ""] + [
        f"{i}. {step}" for i, step in enumerate(PUBLISH_STEPS, 1)]


def _native_markdown(r: dict[str, Any], spec: dict[str, Any] | None = None,
                     numbers: list[str] | None = None) -> str:
    t = r["template"]
    lines = [f"# {r['label']}", "",
             f"**Template `{t['name']}`** - {t['use_case']} (chosen: {t['chosen_by']}).", "",
             "> The template's own layout, with its data connection pointed at this dataset.",
             "> Nothing has been rendered in Tableau. Status: **UNVERIFIED** until the workbook is",
             "> opened and checked (`tdb inspect-tableau <job>`). Nothing is published.", "",
             "## Why this template", ""] + [f"- {x}" for x in t["reasons"]]
    if t["warnings"]:
        lines += ["", "Warnings:"] + [f"- {w}" for w in t["warnings"]]
    lines += ["", "## Headless validation", "", f"Result: **{r['validation_summary']}**", ""]
    lines += [f"- {k}: {v}" for k, v in r["validation"]["checks"].items()]
    notes = {"no_hidden_zones": "hidden pop-up panels are shown by a toggle button on the dashboard",
             "floating_zones": "floating objects on the dashboard", "canvas_px": "fixed dashboard size"}
    lines += [f"- {k} (info): {v} - {notes.get(k, '')}" for k, v in r["validation"]["info"].items()]
    lines += _rationale_md(spec or {})
    if r["design_previews"] and "compare.html" in r["design_previews"]:
        lines += ["", "## Other layouts", "", f"- {r['design_previews']}"]
    lines += ["", "## Verification checklist (Tableau Desktop)", "",
              "**Numbers**", ""]
    lines += [f"- [ ] {c}" for c in ((spec or {}).get("design") or {}).get("verify", [])]
    if numbers:
        lines += ["- [ ] Expected values from the CSV: " + "; ".join(numbers)]
    lines += ["", "**Filter actions**", "",
              "- [ ] Clicking a bar filters the charts the action targets; clicking it again (or a blank area) restores all rows",
              "- [ ] The KPI cards do not change when a bar is selected", "",
              "**Layout**", "",
              "- [ ] Workbook opens without data-source errors (no prompt to locate the CSV)",
              "- [ ] Every card sits inside the fixed canvas with no clipped axis labels or overlapping zones",
              "- [ ] Accent colour appears only on the marks named under Colour above",
              PUBLISH_CHECK,
              "- [ ] Then run `tdb mark-verified <job> --notes \"...\"`"]
    lines += _publish_md() + [""]
    return "\n".join(lines)


def build(job: Path, key: str, auto: bool = False) -> dict[str, Any]:
    spec = json.loads((job / "designs.json").read_text())
    design = next(x for x in spec["designs"] if x["key"] == key)
    req = json.loads((job / "request.json").read_text())
    cfg = D.load_config(Path(req["dataset"]))
    tpl_cfg = _template_cfg(job, cfg)
    out_dir = job / "tableau"
    out_dir.mkdir(exist_ok=True)

    tpl_info: workbook.WorkbookInfo | None = None
    working_copy: Path | None = None
    template_note = "No owned template configured - handoff describes a workbook built from scratch."
    if tpl_cfg.get("path") and paths.resolve(tpl_cfg["path"]).exists():
        src = paths.resolve(tpl_cfg["path"])
        working_copy = out_dir / f"{src.stem}__design-{key}{src.suffix}"
        shutil.copy2(src, working_copy)  # separate working copy; the original is never written
        tpl_info = workbook.parse(working_copy)
        template_note = (f"Template {src} ({tpl_cfg.get('permission', 'permission not stated')}); "
                         f"copied to {working_copy.name}, sha256 {_sha(working_copy)}. Copy is UNMODIFIED.")

    dash_name = tpl_cfg.get("dashboard", "")
    tpl_sheets = {s.name: s for s in tpl_info.sheets} if tpl_info else {}
    tpl_zones = {z.name: z for z in (tpl_info.zones.get(dash_name, []) if tpl_info else []) if z.name}
    size = tpl_info.dashboards.get(dash_name, (1200, 820)) if tpl_info else (1200, 820)

    mapping = []
    used = set()
    for v in design["views"]:
        options = ([v["tableau_sheet"]] if v["tableau_sheet"] else []) + v.get("sheet_candidates", [])
        sheet = next((o for o in options if o in tpl_sheets), None)
        if sheet:
            used.add(sheet)
            cur = tpl_zones.get(sheet)
            action = "reuse sheet, adjust as listed"
            move = f"{tuple(cur.px)} -> {tuple(v['zone'])}" if cur else f"add to dashboard at {tuple(v['zone'])}"
        else:
            action = "NEW sheet"
            move = f"add at {tuple(v['zone'])}"
        mapping.append({
            "view": v["id"], "title": v["title"], "order": design["reading_order"].index(v["id"]) + 1
            if v["id"] in design["reading_order"] else None,
            "sheet": sheet or f"{key}_{v['id']}", "action": action,
            "template_mark": tpl_sheets[sheet].mark if sheet else None,
            "chart": MARK_FOR_KIND.get(v["kind"], v["kind"]), "fields": v["fields"],
            "zone_px": v["zone"], "zone_change": move, "dominant": v["id"] == design["dominant"],
        })
    remove = [z for z in tpl_zones if z not in used]

    # Automatic layout build into the working copy (template stays untouched). Any failure
    # falls back to an unmodified copy plus the written spec below.
    layout: dict[str, Any] | None = None
    auto_gen = "not attempted (no owned template)"
    if working_copy is not None and tpl_cfg.get("path"):
        src = paths.resolve(tpl_cfg["path"])
        data_dir = paths.resolve(cfg["primary_source"], Path(req["dataset"]).parent.parent)
        try:
            layout = twb_build.build(working_copy, src, design, dash_name, data_dir, cfg["review_statuses"],
                                     cfg["roles"].get("severity", "severity"), cfg.get("severity_order"))
            checks = layout["checks"]
            ok = all(v is True for k, v in checks.items() if k not in ("floating_zones", "canvas_px"))
            auto_gen = ("dashboard layout rebuilt in the working copy; headless checks "
                        + ("PASSED" if ok else "FAILED - see layout_build.checks"))
            template_note = (f"Template {src} ({tpl_cfg.get('permission', 'permission not stated')}); working copy "
                             f"{working_copy.name}, sha256 {layout['sha256']} (template sha256 {layout['template_sha256']}, "
                             f"unchanged). {layout['diff_lines_changed']} lines differ from the template.")
        except Exception as exc:  # fall back to the unmodified copy + spec
            shutil.copy2(src, working_copy)
            auto_gen = f"FAILED ({exc}); working copy is an unmodified copy - follow the spec below"

    actions = []
    for it in design["interactions"]:
        if it["kind"] in ("filter", "highlight"):
            src_sheet = next(m["sheet"] for m in mapping if m["view"] == it["source"])
            tgt_sheet = next(m["sheet"] for m in mapping if m["view"] == it["target"])
            actions.append({"type": f"{it['kind'].title()} action", "source": src_sheet, "target": tgt_sheet,
                            "run_on": "Select", "clearing": "Show all values" if it["kind"] == "filter" else "Clear highlight",
                            "fields": it["on"], "purpose": it["description"]})
        elif it["kind"] == "tooltip":
            actions.append({"type": "Tooltip", "source": next(m["sheet"] for m in mapping if m["view"] == it["source"]),
                            "fields": it["on"], "purpose": it["description"]})

    calcs = [{"caption": c.caption, "name": c.name, "formula": c.formula} for c in (tpl_info.calcs if tpl_info else [])]
    result: dict[str, Any] = {
        "label": "TABLEAU HANDOFF (spec) - workbook rendering UNVERIFIED",
        "design": {k: design[k] for k in ("key", "name", "main_question", "dominant", "drill_model",
                                          "drill_description", "reading_order", "fingerprint")},
        "chosen_by": "auto (recommended)" if auto else "user",
        "template": template_note, "working_copy": str(working_copy) if working_copy else None,
        "auto_generation": auto_gen, "layout_build": layout,
        "dashboard_size_px": list(size), "sheet_mapping": mapping, "remove_from_dashboard": remove,
        "actions": actions, "dropped_interactions": design["dropped_interactions"],
        "preserved_calculations": calcs, "tableau_rendering": "UNVERIFIED", "created_at": time.time(),
    }
    (out_dir / "handoff.json").write_text(json.dumps(result, indent=1))
    (out_dir / "handoff.md").write_text(_markdown(result))
    from .jobs import log, write_status
    write_status(job, state="handoff_ready", chosen=key, handoff=str(out_dir / "handoff.md"),
                 working_copy=result["working_copy"], tableau_rendering="UNVERIFIED")
    log(job, f"handoff built for {key} ({result['chosen_by']}); working copy {working_copy}")
    return result


def _layout_md(lb: dict[str, Any] | None) -> list[str]:
    if not lb:
        return []
    out = ["## Automatic layout build (working copy)", "",
           "| View | Sheet | Zone id | x,y,w,h px |", "|---|---|---|---|"]
    out += [f"| {p['view']} | `{p['sheet']}`{' (pop-up panel promoted)' if p['promoted_container'] else ''} | "
            f"{p['zone_id']} | {', '.join(map(str, p['px']))} |" for p in lb["placed"]]
    out += ["", "Still manual (no matching sheet in the template):"]
    out += [f"- {u['title']} (`{u['view']}`): {u['action']}; wanted one of {u['wanted']}" for u in lb["unplaced"]] or ["- none"]
    out += ["", "Patches:"] + [f"- {x}" for x in lb["patches"]]
    out += ["", "Removed from the dashboard (sheets stay in the workbook): "
            + ", ".join(f"{z['name'] or z['type']}#{z['id']}" for z in lb["removed"])]
    out += ["", "Headless checks: " + ", ".join(f"{k}={v}" for k, v in lb["checks"].items()), ""]
    return out


def _markdown(r: dict[str, Any]) -> str:
    d = r["design"]
    w, h = r["dashboard_size_px"]
    lines = [
        f"# {r['label']}", "",
        f"**Design {d['key']} - {d['name']}** ({r['chosen_by']}). Question: {d['main_question']}", "",
        "> Working copy built from the owned template (layout rebuilt automatically where sheets exist) plus a written spec.",
        "> Nothing has been rendered in Tableau. Status: **UNVERIFIED** until the working copy is",
        "> opened, rebuilt per this spec and checked (`tdb inspect-tableau <job>`). Nothing is published.", "",
        f"- Template: {r['template']}", f"- Automatic workbook generation: {r['auto_generation']}",
        f"- Dashboard: fixed {w} x {h} px. Drill model: `{d['drill_model']}` - {d['drill_description']}", "",
        *_layout_md(r.get("layout_build")),
        "## Sheet mapping (reading order)", "",
        "| # | View | Sheet | Action | Chart type | Fields | Zone x,y,w,h px | Zone change |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for m in sorted(r["sheet_mapping"], key=lambda m: m["order"] or 99):
        f = "; ".join(f"{k}: {v}" for k, v in m["fields"].items())
        dom = " **(dominant)**" if m["dominant"] else ""
        lines.append(f"| {m['order'] or '-'} | {m['title']}{dom} | `{m['sheet']}` | {m['action']} | {m['chart']} | "
                     f"{f} | {', '.join(map(str, m['zone_px']))} | {m['zone_change']} |")
    lines += ["", "## Remove from the dashboard (keep the sheets in the workbook)", ""]
    lines += [f"- `{z}`" for z in r["remove_from_dashboard"]] or ["- none"]
    lines += ["", "## Interaction rules", ""]
    for a in r["actions"]:
        if a["type"] == "Tooltip":
            lines.append(f"- Tooltip on `{a['source']}`: {', '.join(a['fields'])} - {a['purpose']}")
        else:
            lines.append(f"- {a['type']}: source `{a['source']}` -> target `{a['target']}`, run on {a['run_on']}, "
                         f"fields {', '.join(a['fields'])}, on clear: {a['clearing']} - {a['purpose']}")
    if r["dropped_interactions"]:
        lines += ["", "Not built (data does not support it):"] + [f"- {x}" for x in r["dropped_interactions"]]
    lines += ["", "## Preserved calculations (do not edit; verified in the source project)", "",
              "| Caption | Formula |", "|---|---|"]
    lines += [f"| {c['caption']} | `{c['formula'].replace('|', '/')}` |" for c in r["preserved_calculations"]]
    lines += ["", "## Runtime verification checklist (Tableau Desktop)", "",
              "- [ ] Working copy opens without data-source errors (CSV paths resolve)",
              "- [ ] Every mapped sheet exists and shows the chart type above",
              "- [ ] Zone geometry matches the table (Layout pane x/y/w/h)",
              "- [ ] KPI values equal the HTML preview's verified metrics",
              "- [ ] Each action filters/highlights as described; clearing restores all rows",
              PUBLISH_CHECK,
              "- [ ] Then run `tdb mark-verified <job> --notes \"...\"`"]
    lines += _publish_md() + [""]
    return "\n".join(lines)


STATE_TEXT = {"passed": "PASSED", "passed_with_warnings": "PASSED with warnings", "failed": "FAILED",
              "not_run": "NOT RUN", "verified": "VERIFIED (template revision)", "stale": "STALE",
              "not_verified": "NOT VERIFIED"}


def export_markdown(template: str, files: list[str], check: dict[str, Any], status: dict[str, dict[str, Any]],
                    vd: D.VerifiedData, action: str, source_name: str) -> str:
    """handoff.md of an exported build: final, relative file names (never job paths), the five statuses kept apart,
    the reporting date with its source, and every assumption and policy applied."""
    from . import templates as TL
    spec = TL.load_manifest().get(template, {})
    twb = next((f for f in files if f.endswith(".twb")), "")
    rep = vd.reporting or {}
    lines = [f"# {template} workbook from {source_name}", "",
             "## Files in this folder", "",
             f"- `{twb}`: open this in Tableau Desktop.",
             *[f"- `{f}`: the data the workbook reads (a cleaned copy; your original CSV was not changed)."
               for f in files if f.endswith(".csv")],
             "- `handoff.md`: this file.", "",
             "The workbook reads its CSV by a relative path, so keep the files together; the folder can be moved "
             "or zipped as a whole.", "",
             "## Validation status", "", "| Check | Status | Detail |", "|---|---|---|"]
    for v in status.values():
        what = f" ({v['what']})" if v.get("what") else ""
        lines.append(f"| {v['label']}{what} | {STATE_TEXT.get(v['state'], v['state'])} | {v['detail']} |")
    lines += ["", "A passing structural check does not mean the dashboard was rendered or clicked in Tableau.", "",
              "## Reporting date", "",
              f"- {rep.get('date') or 'not found'} ({rep.get('source', 'not found')})"]
    if action:
        lines += [f"- Needs action: {action}"]
    lines += ["", "## Data assumptions and policies applied", ""]
    lines += [f"- {a}" for a in vd.assumptions] or ["- none beyond the template's stated rules"]
    if vd.warnings:
        lines += ["", "## Warnings", ""] + [f"- {w}" for w in vd.warnings]
    shown = [f"{m.label}: {D.fmt(m)}" for m in vd.metrics.values() if m.provenance != "not-reported"]
    lines += _rationale_md(spec)
    lines += ["", "## Verification checklist (Tableau Desktop)", "", "**Numbers**", ""]
    lines += [f"- [ ] {c}" for c in (spec.get("design") or {}).get("verify", [])]
    if shown:
        lines += ["- [ ] KPI cards show: " + "; ".join(shown)]
    lines += ["", "**Filters and layout**", "",
              "- [ ] Opens without a prompt to locate the CSV",
              "- [ ] Clicking a breakdown bar filters the other views; clicking it again restores them",
              "- [ ] KPI cards stay on the total portfolio when a bar is selected",
              "- [ ] No clipped labels or overlapping cards; accent only on the marks named under Colour",
              PUBLISH_CHECK] + _publish_md() + [""]
    return "\n".join(lines)
