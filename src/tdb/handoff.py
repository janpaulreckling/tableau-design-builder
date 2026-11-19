"""Tableau handoff for the chosen design only.

Copies the owned template to a separate working copy (the original is never touched),
parses it, and writes a precise handoff: sheet mapping, chart types, zone geometry,
interaction rules, preserved calculations, and what changes vs the template.

Automatic .twb rewriting is NOT attempted: zone XML edits are fragile and could not be
verified headlessly. The working copy is therefore an unmodified copy, and Tableau
rendering stays UNVERIFIED until someone opens it (`tdb inspect-tableau`).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path
from typing import Any

from . import data as D
from . import paths, twb_build, workbook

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


def build(job: Path, key: str, auto: bool = False) -> dict[str, Any]:
    spec = json.loads((job / "designs.json").read_text())
    design = next(x for x in spec["designs"] if x["key"] == key)
    req = json.loads((job / "request.json").read_text())
    cfg = D.load_config(Path(req["dataset"]))
    tpl_cfg = cfg.get("tableau_template") or {}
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
              "- [ ] Then run `tdb mark-verified <job> --notes \"...\"`", ""]
    return "\n".join(lines)
