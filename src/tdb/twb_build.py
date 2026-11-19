"""Rebuild the chosen design's dashboard layout inside a fresh working copy of the template.

Surgical string edits only - everything outside these regions stays byte-identical:
  1. the dashboard's <zones> block (re-laid out from the design's zone geometry),
  2. viewpoints of sheets that leave the dashboard,
  3. status filters / titles of sheets whose row scope must change (row_scope="review"),
  4. relative text-file connection directories (made absolute so the copy finds its data).

Worksheets are never created; views without a matching template sheet are reported as
"needs a new sheet" for the manual handoff. The result is checked headlessly (well-formed
XML, zone ids unique, every zone names a real sheet, geometry in bounds, no overlaps), but
Tableau rendering itself stays UNVERIFIED until the copy is opened in Tableau Desktop.
"""

from __future__ import annotations

import difflib
import hashlib
import re
import shutil
from html import escape as _esc
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

UNITS = 100000
INSET = 8  # px breathing room inside each design zone
HEADER_2LINE_PX = 64  # fixed text header with a title line and a note line


def _q(s: str) -> str:
    return _esc(s, quote=True).replace("&#x27;", "&apos;")


def _units(px: tuple[int, int, int, int], size: tuple[int, int]) -> dict[str, str]:
    x, y, w, h = px
    W, H = size
    return {"x": str(round(x * UNITS / W)), "y": str(round(y * UNITS / H)),
            "w": str(round(w * UNITS / W)), "h": str(round(h * UNITS / H))}


def _inset(px: list[int] | tuple[int, ...]) -> tuple[int, int, int, int]:
    x, y, w, h = px
    return (x + INSET, y + INSET // 2, w - 2 * INSET, h - INSET)


def _strip_hidden(el: ET.Element) -> None:
    for z in el.iter("zone"):
        z.attrib.pop("hidden-by-user", None)


def _layout_children(container: ET.Element, size: tuple[int, int]) -> None:
    """Give a vertical flow container's children sensible coordinates (Tableau re-flows on open)."""
    if container.get("param") != "vert":
        return
    x, y, w, h = (int(container.get(k, "0")) for k in ("x", "y", "w", "h"))
    kids = container.findall("zone")
    for k in kids:  # a fixed two-line text header needs room for both lines
        ft = k.find("formatted-text")
        if k.get("is-fixed") == "true" and ft is not None and any("\n" in (r.text or "") for r in ft.findall("run")):
            k.set("fixed-size", str(max(int(k.get("fixed-size", "0")), HEADER_2LINE_PX)))
    fixed = {id(k): round(int(k.get("fixed-size", "0")) * UNITS / size[1]) for k in kids if k.get("is-fixed") == "true"}
    free = max(h - sum(fixed.values()), 0)
    flex = [k for k in kids if id(k) not in fixed]
    cy = y
    for k in kids:
        kh = fixed.get(id(k), free // max(len(flex), 1))
        k.attrib.update({"x": str(x), "y": str(cy), "w": str(w), "h": str(kh)})
        cy += kh


def build(working_copy: Path, template: Path, design: dict[str, Any], dashboard: str, data_dir: Path,
          review_statuses: list[str], severity_col: str = "severity",
          severity_order: list[str] | None = None) -> dict[str, Any]:
    shutil.copy2(template, working_copy)
    original = working_copy.read_text(encoding="utf-8")
    text = original
    report: dict[str, Any] = {"template": str(template),
                              "template_sha256": hashlib.sha256(original.encode()).hexdigest()[:16],
                              "working_copy": str(working_copy), "placed": [], "removed": [], "patches": [],
                              "unplaced": [], "checks": {}}

    # --- 4. data connection: relative directory -> absolute
    def fix_dir(m: re.Match[str]) -> str:
        d = m.group(1)
        if Path(d).is_absolute():
            return m.group(0)
        report["patches"].append(f"textscan connection directory '{d}' -> '{data_dir}'")
        return m.group(0).replace(f"directory='{d}'", f"directory='{_q(str(data_dir))}'")
    text = re.sub(r"<connection class='textscan' directory='([^']*)'[^>]*>", fix_dir, text)

    # --- 1. zones block
    dm = re.search(r"<dashboard name='%s'>.*?</dashboard>" % re.escape(_q(dashboard)), text, re.S)
    if not dm:
        raise ValueError(f"dashboard '{dashboard}' not found in template")
    dash = dm.group(0)
    size_m = re.search(r"<size [^>]*maxheight='(\d+)'[^>]*maxwidth='(\d+)'", dash)
    size = (int(size_m.group(2)), int(size_m.group(1))) if size_m else (1200, 820)
    zs, ze = dash.index("<zones>"), dash.index("</zones>") + len("</zones>")
    zones = ET.fromstring(dash[zs:ze])
    root = zones.find("zone")
    if root is None:
        raise ValueError("dashboard has no root zone")
    parent = {c: p for p in zones.iter() for c in p}
    by_name = {z.get("name"): z for z in zones.iter("zone") if z.get("name")}
    worksheets = set(re.findall(r"<worksheet name='([^']*)'", text))

    new_children: list[ET.Element] = []
    placed_names: set[str] = set()
    # header: background band(s) at the very top + the first text zone becomes the title
    for z in list(root):
        if z.get("type-v2") == "empty" and z.get("y") == "0":
            z.attrib.update(_units((0, 0, size[0], 56), size))
            new_children.append(z)
    title = next((z for z in root if z.get("type-v2") == "text"), None)
    if title is not None:
        ft = title.find("formatted-text")
        if ft is not None:
            runs = ft.findall("run")
            for r in runs[1:]:
                ft.remove(r)
            first = runs[0]
            first.text = design["name"]
            nl = ET.SubElement(ft, "run")
            nl.text = "Æ\n"
            q = ET.SubElement(ft, "run", {"fontcolor": "#4A4A4A", "fontname": "Tableau Book", "fontsize": "14"})
            q.text = design["main_question"]
        title.attrib.update(_units((16, 4, size[0] - 32, 50), size))
        new_children.append(title)

    for v in design["views"]:
        options = ([v["tableau_sheet"]] if v["tableau_sheet"] else []) + v.get("sheet_candidates", [])
        name = next((o for o in options if o in by_name and o in worksheets), None)
        if not name:
            report["unplaced"].append({"view": v["id"], "title": v["title"], "wanted": options,
                                       "action": "needs a NEW sheet (manual, see handoff)"})
            continue
        zone = by_name[name]
        box = parent.get(zone)
        moved = zone
        # a hidden pop-up panel (flow container) is promoted as a whole, header text included
        if box is not None and box is not root and box.get("hidden-by-user") == "true":
            moved = box
        _strip_hidden(moved)
        moved.attrib.update(_units(_inset(v["zone"]), size))
        if moved is not zone:
            _layout_children(moved, size)
        new_children.append(moved)
        placed_names.add(name)
        report["placed"].append({"view": v["id"], "sheet": name, "zone_id": moved.get("id"),
                                 "px": list(_inset(v["zone"])), "promoted_container": moved is not zone})

    keep = {id(e) for c in new_children for e in c.iter()}
    for z in zones.iter("zone"):
        if id(z) not in keep and z is not root:
            report["removed"].append({"id": z.get("id"), "name": z.get("name"), "type": z.get("type-v2", "sheet")})
    styles = [c for c in root if c.tag != "zone"]  # e.g. the container's own <zone-style>
    for c in list(root):
        root.remove(c)
    for c in new_children + styles:
        root.append(c)
    for c in list(zones)[1:]:  # floating zones: anything still needed was moved into the root above
        zones.remove(c)
    new_zones = ET.tostring(zones, encoding="unicode")
    new_dash = dash[:zs] + new_zones + dash[ze:]
    text = text.replace(dash, new_dash)

    # --- 2. viewpoints of sheets no longer on the dashboard
    wm = re.search(r"<window class='dashboard'[^>]*name='%s'>.*?</window>" % re.escape(_q(dashboard)), text, re.S)
    if wm:
        win = wm.group(0)
        new_win = win
        for vp in re.findall(r"<viewpoint name='([^']*)'>.*?</viewpoint>", win, re.S):
            if vp not in placed_names:
                new_win = re.sub(r"<viewpoint name='%s'>.*?</viewpoint>" % re.escape(vp), "", new_win, flags=re.S)
                report["patches"].append(f"viewpoint '{vp}' removed from dashboard window")
        text = text.replace(win, new_win)

    # --- 3. row scope: status filter must cover exactly the review statuses
    members = "".join(f"<groupfilter function='member' level='[none:status:nk]' member='&quot;{_q(s)}&quot;' />"
                      for s in review_statuses)
    for p in report["placed"]:
        view = next(v for v in design["views"] if v["id"] == p["view"])
        if view.get("row_scope") != "review":
            continue
        wsm = re.search(r"<worksheet name='%s'>.*?</worksheet>" % re.escape(_q(p["sheet"])), text, re.S)
        if not wsm:
            continue
        ws = wsm.group(0)
        fm = re.search(r"(<filter class='categorical' column='\[[^\]]+\]\.\[none:status:nk\]'><groupfilter function='union'[^>]*>)"
                       r"(.*?)(</groupfilter></filter>)", ws, re.S)
        if not fm:
            report["patches"].append(f"{p['sheet']}: no status filter found - left unchanged, check manually")
            continue
        current = re.findall(r"member='&quot;(.*?)&quot;'", fm.group(2))
        if sorted(current) == sorted(review_statuses):
            continue
        new_ws = ws.replace(fm.group(0), fm.group(1) + members + fm.group(3))
        tm = re.search(r"(<title>\s*<formatted-text>\s*<run[^>]*>)(.*?)(</run>)", new_ws, re.S)
        if tm:
            new_ws = new_ws.replace(tm.group(0), tm.group(1) + _q(view["title"]) + tm.group(3), 1)
        text = text.replace(ws, new_ws)
        report["patches"].append(f"{p['sheet']}: status filter {current} -> {review_statuses}; title -> '{view['title']}'")

    # --- 5. sort order: worst severity first, then oldest (adds one calculated field)
    for p in report["placed"]:
        view = next(v for v in design["views"] if v["id"] == p["view"])
        if view.get("sort_by") == "severity_then_age":
            text, notes = _severity_sort(text, p["sheet"], severity_col, severity_order or ["critical", "serious", "warning"])
            report["patches"] += notes

    # --- 6. filter actions pass only the source chart's own dimension (not 'all fields')
    text, notes = _narrow_filter_actions(text, dashboard, placed_names)
    report["patches"] += notes

    # --- 7. actions: drop those whose source sheet left the dashboard; filter actions hit only the
    #        design's targets (otherwise a click also filters the KPI band and the other charts)
    text, notes = _drop_dangling_actions(text, dashboard, placed_names)
    report["patches"] += notes
    sheet_of = {p["view"]: p["sheet"] for p in report["placed"]}
    targets: dict[str, set[str]] = {}
    for it in design.get("interactions", []):
        if it["kind"] == "filter" and it["source"] in sheet_of and it["target"] in sheet_of:
            targets.setdefault(sheet_of[it["source"]], set()).add(sheet_of[it["target"]])
    text, notes = _limit_filter_targets(text, dashboard, [p["sheet"] for p in report["placed"]], targets)
    report["patches"] += notes

    working_copy.write_text(text, encoding="utf-8")
    report["checks"] = validate(text, dashboard, size, worksheets)
    diff = list(difflib.unified_diff(original.splitlines(), text.splitlines(), lineterm="", n=0))
    report["diff_lines_changed"] = sum(1 for d in diff if d[:1] in "+-" and not d.startswith(("+++", "---")))
    report["sha256"] = hashlib.sha256(text.encode()).hexdigest()[:16]
    return report


def _narrow_filter_actions(text: str, dashboard: str, placed: set[str]) -> tuple[str, list[str]]:
    """'All fields' filter actions also pass fields such as status, which replaces the target
    sheets' own status filter - and clearing the selection then drops it entirely. Rewrite
    each to pass only the source sheet's single shelf dimension, using the same <link>
    field-mapping form the template already uses elsewhere."""
    notes: list[str] = []
    dash_url = dashboard.replace(" ", "%20")
    for am in re.finditer(r"<action caption='([^']*)' name='[^']*'>.*?</action>", text, re.S):
        act = am.group(0)
        if "<param name='special-fields' value='all' />" not in act:
            continue
        src = re.search(r"<source [^>]*worksheet='([^']*)'", act)
        if not src or src.group(1) not in placed:
            continue
        wsm = re.search(r"<worksheet name='%s'>.*?</worksheet>" % re.escape(src.group(1)), text, re.S)
        shelves = " ".join(re.findall(r"<(?:rows|cols)>(.*?)</(?:rows|cols)>", wsm.group(0))) if wsm else ""
        dims = sorted(set(re.findall(r"\[none:([A-Za-z_][\w]*):nk\]", shelves)))
        if len(dims) != 1:
            notes.append(f"action '{am.group(1)}': {len(dims)} shelf dimensions - left as 'all fields', check manually")
            continue
        f = dims[0]
        link = (f"<link caption='{am.group(1)}' delimiter=',' escape='\\' expression='tsl:{dash_url}?"
                f"%5Bfederated.cash%5D.%5B{f}%5D~s0=&lt;[{f}]~na&gt;' include-null='true' multi-select='true' "
                f"url-escape='true' />")
        new = act.replace("<param name='special-fields' value='all' />", "")
        new = new.replace("<command command='tsc:tsl-filter'>", link + "<command command='tsc:tsl-filter'>", 1)
        text = text.replace(act, new)
        notes.append(f"action '{am.group(1)}': passes only [{f}] (was: all fields)")
    return text, notes


def _drop_dangling_actions(text: str, dashboard: str, placed: set[str]) -> tuple[str, list[str]]:
    """Remove actions whose single source sheet is no longer on the dashboard (e.g. 'Filter from
    Cash flow by step' after that chart is removed). An action whose name is still referenced
    elsewhere, or that has an 'Action (...)' filter, is left in place and reported."""
    notes: list[str] = []
    for am in re.finditer(r"\n?[ \t]*<action caption='([^']*)' name='([^']*)'>.*?</action>", text, re.S):
        src = re.search(r"<source dashboard='([^']*)' type='sheet' worksheet='([^']*)'", am.group(0))
        if not src or src.group(1) != dashboard or src.group(2) in placed:
            continue
        if text.count(f"'{am.group(2)}'") > 1 or f"Action ({src.group(2)})" in text:
            notes.append(f"action '{am.group(1)}': source not on dashboard but still referenced - left in place")
            continue
        text = text.replace(am.group(0), "", 1)
        notes.append(f"action '{am.group(1)}' removed: source sheet '{src.group(2)}' is no longer on the dashboard")
    return text, notes


def _limit_filter_targets(text: str, dashboard: str, placed: list[str],
                          targets: dict[str, set[str]]) -> tuple[str, list[str]]:
    """Filter actions in the template target the whole dashboard minus their own sheet. Make each
    action whose source sheet has filter targets in the design filter only those sheets, by listing
    every other placed sheet in its 'exclude' param (the form Tableau writes when target sheets are
    unticked; the template's 'KPI tiles' action uses it too). Actions with several source sheets
    and URL actions are left alone; sources without a filter interaction in the design too."""
    notes: list[str] = []
    for am in re.finditer(r"<action caption='([^']*)' name='[^']*'>.*?</action>", text, re.S):
        act = am.group(0)
        if "command='tsc:tsl-filter'" not in act:
            continue
        src = re.search(r"<source dashboard='([^']*)' type='sheet' worksheet='([^']*)'", act)
        if not src or src.group(1) != dashboard or src.group(2) not in targets:
            continue
        if "special-fields" in act:
            notes.append(f"action '{am.group(1)}': still passes all fields - targets left unchanged, check manually")
            continue
        exclude = [n for n in placed if n not in targets[src.group(2)]]
        if any("," in n for n in exclude):
            notes.append(f"action '{am.group(1)}': a sheet name contains ',' - targets left unchanged")
            continue
        param = "<param name='exclude' value='%s' />" % _q(",".join(exclude))
        em = re.search(r"<param name='exclude' value='[^']*' />", act)
        if em:
            new = act[:em.start()] + param + act[em.end():]
        else:
            new = act.replace("<command command='tsc:tsl-filter'>", "<command command='tsc:tsl-filter'>" + param, 1)
        if new != act:
            text = text.replace(act, new)
            notes.append(f"action '{am.group(1)}': filters only {sorted(targets[src.group(2)])}")
    return text, notes


SEV_CALC = "Calc_sev_rank"
READABLE_CALCS = [
    ("Calc_status_short", "Status",
     "IF [status] = &quot;Matched, needs review&quot; THEN &quot;Review&quot; ELSE [status] END"),
    ("Calc_ref", "Ref", "&quot;…&quot; + RIGHT([source_id], 6)"),
]


def _severity_sort(text: str, sheet: str, col: str, order: list[str]) -> tuple[str, list[str]]:
    """Add a 'Severity' rank calc to the datasource and sort `sheet` by it, then by age (oldest first)."""
    notes: list[str] = []
    cases = " ".join(f'WHEN &quot;{_q(s)}&quot; THEN &quot;{i} {_q(s)}&quot;' for i, s in enumerate(order, 1))
    formula = f"CASE [{col}] {cases} ELSE &quot;{len(order) + 1} none&quot; END"
    coldef = (f"<column caption='Severity' datatype='string' name='[{SEV_CALC}]' role='dimension' type='nominal'>"
              f"<calculation class='tableau' formula='{formula}'></calculation></column>")
    inst = f"<column-instance column='[{SEV_CALC}]' derivation='None' name='[none:{SEV_CALC}:nk]' pivot='key' type='nominal' />"
    ws_start = text.index("<worksheets>")
    if f"name='[{SEV_CALC}]'" not in text[:ws_start]:
        m = re.search(r"<column [^>]*name='\[Calc_age\]'[^>]*>.*?</column>", text[:ws_start], re.S)
        anchor = m.end() if m else text[:ws_start].rindex("</column>") + len("</column>")
        text = text[:anchor] + coldef + text[anchor:]
        notes.append(f"datasource: added calculated field 'Severity' = {formula.replace('&quot;', chr(34))}")
    wsm = re.search(r"<worksheet name='%s'>.*?</worksheet>" % re.escape(_q(sheet)), text, re.S)
    if not wsm:
        return text, notes + [f"{sheet}: worksheet not found - sort left unchanged"]
    ws = wsm.group(0)
    new = ws.replace("</datasource-dependencies>", coldef + inst + "</datasource-dependencies>", 1)
    rows = re.search(r"<rows>(.*?)</rows>", new, re.S)
    if rows and SEV_CALC not in rows.group(1):
        new = new.replace(rows.group(0), f"<rows>[federated.cash].[none:{SEV_CALC}:nk] / {rows.group(1)}</rows>", 1)
    # Readability: short status and short reference instead of truncated long values. The
    # full id stays in the view on Detail (1:1 with the short ref), so the URL action that
    # opens a payment in the review app keeps working.
    for name, caption, formula in READABLE_CALCS:
        cdef = (f"<column caption='{caption}' datatype='string' name='[{name}]' role='dimension' type='nominal'>"
                f"<calculation class='tableau' formula='{formula}'></calculation></column>")
        cinst = f"<column-instance column='[{name}]' derivation='None' name='[none:{name}:nk]' pivot='key' type='nominal' />"
        ws_start = text.index("<worksheets>")
        if f"name='[{name}]'" not in text[:ws_start]:
            m = re.search(r"<column [^>]*name='\[Calc_age\]'[^>]*>.*?</column>", text[:ws_start], re.S)
            anchor = m.end() if m else text[:ws_start].rindex("</column>") + len("</column>")
            text = text[:anchor] + cdef + text[anchor:]
        new = new.replace("</datasource-dependencies>", cdef + cinst + "</datasource-dependencies>", 1)
    rows = re.search(r"<rows>(.*?)</rows>", new, re.S)
    if rows:
        r2 = (rows.group(1).replace("[federated.cash].[none:status:nk]", "[federated.cash].[none:Calc_status_short:nk]")
              .replace("[federated.cash].[none:source_id:nk]", "[federated.cash].[none:Calc_ref:nk]"))
        new = new.replace(rows.group(0), f"<rows>{r2}</rows>", 1)
        if "<lod column='[federated.cash].[none:source_id:nk]'" not in new:
            new = new.replace("<encodings>", "<encodings><lod column='[federated.cash].[none:source_id:nk]' />", 1)
        new = re.sub(r"(<format attr='font-size' value=')9(' />)", r"\g<1>10\2", new)
        notes.append(f"{sheet}: status shown as 'Review'/'Unmatched', id as last 6 characters (full id kept on Detail "
                     "for the review-app link); table font 9 -> 10 pt")
    rows = re.search(r"<rows>(.*?)</rows>", new, re.S)
    # Groups sort by their OLDEST item (MAX of the raw age column); the existing verified
    # Calc_age (MIN) is left untouched. Leaf rows are single items, so MAX = their age.
    if "name='[max:age_days:qk]'" not in new:
        new = new.replace("</datasource-dependencies>",
                          "<column datatype='integer' name='[age_days]' role='measure' type='quantitative' />"
                          "<column-instance column='[age_days]' derivation='Max' name='[max:age_days:qk]' pivot='key' "
                          "type='quantitative' /></datasource-dependencies>", 1)
    age = "[federated.cash].[max:age_days:qk]"
    new = re.sub(r"<sort class='computed' column='[^']*' direction='[A-Z]+' using='[^']*' />", "", new)
    dims = [d.strip() for d in rows.group(1).split("/")] if rows else []
    sorts = "".join(f"<sort class='computed' column='{d}' direction='DESC' using='{age}' />"
                    for d in dims if SEV_CALC not in d)
    n = sum(1 for d in dims if SEV_CALC not in d)
    anchor = new.index("<slices>") if "<slices>" in new else new.index("</view>")
    new = new[:anchor] + sorts + new[anchor:]
    text = text.replace(ws, new)
    notes.append(f"{sheet}: rows start with Severity (ranked {', '.join(order)}); {n} row levels sorted by "
                 "MAX(age_days) desc, i.e. the group holding the oldest item first")
    # helper text above the list (promoted pop-up header) must describe the new order
    text, k = re.subn(r"Sorted by amount within each reason", "Sorted by severity, then oldest first", text)
    if k:
        notes.append("queue header text: 'Sorted by severity, then oldest first'")
    return text, notes


def validate(text: str, dashboard: str, size: tuple[int, int], worksheets: set[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    try:
        ET.fromstring(text.encode("utf-8"))
        out["well_formed_xml"] = True
    except ET.ParseError as e:
        out["well_formed_xml"] = f"FAIL: {e}"
        return out
    dash = re.search(r"<dashboard name='%s'>.*?</dashboard>" % re.escape(_q(dashboard)), text, re.S)
    assert dash
    z = ET.fromstring(dash.group(0)[dash.group(0).index("<zones>"):dash.group(0).index("</zones>") + 8])
    ids = [e.get("id") for e in z.iter("zone")]
    out["zone_ids_unique"] = len(ids) == len(set(ids))
    names = [e.get("name") for e in z.iter("zone") if e.get("name")]
    out["zones_reference_existing_sheets"] = [n for n in names if n not in worksheets] or True
    out["no_hidden_zones"] = not any(e.get("hidden-by-user") == "true" for e in z.iter("zone"))
    root = z.find("zone")
    assert root is not None
    boxes = []
    for c in root:
        x, y, w, h = (int(c.get(k, "0")) for k in ("x", "y", "w", "h"))
        boxes.append((c.get("name") or c.get("type-v2") or c.get("id"), x, y, w, h, c.get("type-v2") == "empty"))
    out["in_bounds"] = all(x >= 0 and y >= 0 and x + w <= UNITS and y + h <= UNITS for _, x, y, w, h, _ in boxes)
    overlaps = []
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if a[5] or b[5]:
                continue  # background bands sit under the title on purpose
            if a[1] < b[1] + b[3] and b[1] < a[1] + a[3] and a[2] < b[2] + b[4] and b[2] < a[2] + a[4]:
                overlaps.append(f"{a[0]} x {b[0]}")
    out["no_overlaps"] = overlaps or True
    out["floating_zones"] = len(list(z)) - 1
    out["canvas_px"] = list(size)
    return out
