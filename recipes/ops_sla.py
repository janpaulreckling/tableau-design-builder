"""Generate templates/ops_sla.twb from scratch (same approach as recipes/finance_variance.py).

Run: .venv/bin/python recipes/ops_sla.py   (writes templates/ops_sla.twb)

Archetype: support-ticket SLA. One dashboard, 1280x860, tiled zones:
  header (title + subtitle + colour key) -> 4 KPI cards -> SLA breach rate by month ->
  SLA breach rate by category | resolution time by priority.
Design standard (see CLAUDE.md and the dashboard spec): canvas #F4F6F9, cards #FFFFFF with a 1px #E5E7EB border,
12px outer spacing, 16px card padding, one accent (#D9531E) on muted slate, no categorical palette, no red/green.
The accent marks SLA problems only: a month or category above the contract's `max_breach_pct`, a priority whose median
resolution time is over its SLA hours. The ceiling is read from datasets/support_tickets.yaml and compiled into the
`Calc_ceiling` formula, so no sheet hard-codes it. Per-ticket logic (resolution hours, target hours, Met/Breached/Open
flags) is precomputed in the job's CSV copy (src/tdb/derive.py), so the workbook only aggregates. Colour is always an
explicit <encodings><color> on an aggregate measure flag (usr: instance); there are no static mark-colour rules.
XML idioms are the ones recipes/finance_variance.py and templates/finance_close.twb already use. The validator
(src/tdb/twb_validate.py) is the gate, Tableau Desktop the final check.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tdb import derive, fmt, twb_validate  # noqa: E402

OUT = ROOT / "templates" / "ops_sla.twb"
FIXTURE = ROOT / "tests" / "fixtures" / "ops_sla"  # small hand-made CSV with all 14 interface columns
CONTRACT = yaml.safe_load((ROOT / "datasets" / "support_tickets.yaml").read_text(encoding="utf-8"))
CEILING = float(CONTRACT["max_breach_pct"])
DS, DS_CAPTION = "federated.ops", "support_tickets"
DASH = "SLA dashboard"
W, H, U = 1280, 860, 100000
OUTER, PAD = 12, 16
INK, MUTED, BORDER, CANVAS, CARD = "#0F172A", "#64748B", "#E5E7EB", "#F4F6F9", "#FFFFFF"
ACCENT, SLATE, DARK, LIGHT = "#D9531E", "#64748B", "#334155", "#94A3B8"  # one accent; slate for everything else
NL = "<run>Æ&#10;</run>"  # Tableau's line break between text runs

# the 14 interface columns in order; columns 7-13 are derived (src/tdb/derive.py, ops)
CSV_COLUMNS = [("ticket_id", "string"), ("created_at", "string"), ("resolved_at", "string"), ("priority", "string"),
               ("category", "string"), ("agent", "string"), ("sla_hours", "real"), ("created_date", "date"),
               ("resolution_hours", "real"), ("sla_target_hours", "real"), ("sla_status", "string"),
               ("is_open", "integer"), ("is_met", "integer"), ("is_breached", "integer")]
PCT = "p0.0%"
COUNT = "n#,##0"

# base columns: name -> (datatype, role, type, caption, default-format)
BASE = {
    "ticket_id": ("string", "dimension", "nominal", "Ticket ID", ""),
    "created_at": ("string", "dimension", "nominal", "Created at (raw)", ""),
    "resolved_at": ("string", "dimension", "nominal", "Resolved at (raw)", ""),
    "priority": ("string", "dimension", "nominal", "Priority", ""),
    "category": ("string", "dimension", "nominal", "Category", ""),
    "agent": ("string", "dimension", "nominal", "Agent", ""),
    "sla_hours": ("real", "measure", "quantitative", "SLA hours (raw)", ""),
    "created_date": ("date", "dimension", "ordinal", "Created date", ""),
    "resolution_hours": ("real", "measure", "quantitative", "Resolution hours", ""),
    "sla_target_hours": ("real", "measure", "quantitative", "SLA target hours", ""),
    "sla_status": ("string", "dimension", "nominal", "SLA status", ""),
    "is_open": ("integer", "measure", "quantitative", "Is open", ""),
    "is_met": ("integer", "measure", "quantitative", "Is met", ""),
    "is_breached": ("integer", "measure", "quantitative", "Is breached", ""),
}


def esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("'", "&apos;").replace('"', "&quot;"))


def hours(e: str) -> str:
    """Tableau string expression: '18.5 h' (one decimal, '.0' kept), 'n/a' for NULL."""
    r = f"ROUND({e}, 1)"
    return f'IF ISNULL({e}) THEN "n/a" ELSE STR({r}) + IF CONTAINS(STR({r}), ".") THEN "" ELSE ".0" END + " h" END'


# calculated fields: name -> dict(caption, datatype, role, type, formula, fmt)
CALCS: dict[str, dict[str, object]] = {}


def calc(name: str, caption: str, datatype: str, role: str, type_: str, formula: str, fmt: str = "") -> None:
    CALCS[name] = dict(caption=caption, datatype=datatype, role=role, type=type_, formula=formula, fmt=fmt)


MET, BREACHED = "SUM([is_met])", "SUM([is_breached])"
calc("Number of Records", "Ticket rows", "integer", "measure", "quantitative", "1")
calc("Calc_ceiling", "Max breach rate (contract)", "real", "measure", "quantitative", f"{CEILING:g}", PCT)
calc("Calc_ceiling_line", "Max breach rate (line)", "real", "measure", "quantitative", "MIN([Calc_ceiling])", PCT)
calc("Calc_tickets", "Tickets", "integer", "measure", "quantitative", "SUM([Number of Records])", COUNT)
calc("Calc_tickets_txt", "Tickets (text)", "string", "measure", "nominal", "STR([Calc_tickets])")
calc("Calc_median", "Median resolution hours", "real", "measure", "quantitative", "MEDIAN([resolution_hours])")
calc("Calc_median_txt", "Median resolution (text)", "string", "measure", "nominal", hours("[Calc_median]"))
calc("Calc_open", "Open backlog", "integer", "measure", "quantitative", "SUM([is_open])", COUNT)
calc("Calc_breach_pct", "SLA breach rate", "real", "measure", "quantitative",
     f"IF {MET} + {BREACHED} = 0 THEN NULL ELSE {BREACHED} / ({MET} + {BREACHED}) END", PCT)
calc("Calc_breach_txt", "SLA breach rate (text)", "string", "measure", "nominal",
     'IF ISNULL([Calc_breach_pct]) THEN "n/a" ELSE ' + fmt.tableau_pct("[Calc_breach_pct]") + " END")
calc("Calc_ceiling_txt", "Ceiling (text)", "string", "measure", "nominal",
     '"Ceiling " + STR(ROUND([Calc_ceiling_line] * 100, 0)) + "%"')
calc("Calc_sla_hours", "SLA target hours (avg)", "real", "measure", "quantitative", "AVG([sla_target_hours])")
calc("Calc_sla_hours_txt", "SLA target hours (text)", "string", "measure", "nominal", hours("[Calc_sla_hours]"))
# colour flags: aggregate measure calcs (usr: instance), never row-level dimensions
calc("Calc_flag_unfav", "Above-ceiling flag", "string", "measure", "nominal",
     'IF [Calc_breach_pct] > [Calc_ceiling_line] THEN "Above ceiling" ELSE "Within ceiling" END')
calc("Calc_flag_prio", "Over-SLA flag", "string", "measure", "nominal",
     'IF [Calc_median] > [Calc_sla_hours] THEN "Over SLA" ELSE "Within SLA" END')

# fixed instances of base columns
INST_BASE = {
    "month": ("created_date", "Month-Trunc", "tmn:created_date:ok", "ordinal"),
    "category": ("category", "None", "none:category:nk", "nominal"),
    "priority": ("priority", "None", "none:priority:nk", "nominal"),
    "records": ("Number of Records", "Sum", "sum:Number of Records:qk", "quantitative"),
}


def inst(key: str) -> tuple[str, str, str, str]:
    """(column, derivation, instance name, type) for a base key or a calculated field name."""
    if key in INST_BASE:
        return INST_BASE[key]
    c = CALCS[key]
    if c["role"] == "dimension":
        return key, "None", f"none:{key}:nk", "nominal"
    return key, "User", f"usr:{key}:{'qk' if c['type'] == 'quantitative' else 'nk'}", str(c["type"])


def ref(key: str) -> str:
    return f"[{DS}].[{inst(key)[2]}]"


def deps_of(columns: set[str]) -> list[str]:
    """Every base/calculated column the given columns need, dependencies included, in a stable order."""
    seen: list[str] = []

    def visit(name: str) -> None:
        if name in seen:
            return
        seen.append(name)
        if name in CALCS:
            for m in re.findall(r"\[([^\]]+)\]", str(CALCS[name]["formula"])):
                if m in CALCS or m in BASE:
                    visit(m)

    for c in sorted(columns):
        visit(c)
    return [n for n in [*BASE, *CALCS] if n in seen]


def column_xml(name: str) -> str:
    if name in CALCS:
        c = CALCS[name]
        f = f" default-format='{esc(str(c['fmt']))}'" if c["fmt"] else ""
        return (f"<column caption='{esc(str(c['caption']))}' datatype='{c['datatype']}' name='[{name}]' "
                f"role='{c['role']}' type='{c['type']}'{f}>"
                f"<calculation class='tableau' formula='{esc(str(c['formula']))}'></calculation></column>")
    dt, role, typ, cap, dfmt = BASE[name]
    f = f" default-format='{esc(dfmt)}'" if dfmt else ""
    return f"<column caption='{esc(cap)}' datatype='{dt}' name='[{name}]' role='{role}' type='{typ}'{f} />"


def instance_xml(key: str) -> str:
    col, der, name, typ = inst(key)
    return f"<column-instance column='[{col}]' derivation='{der}' name='[{name}]' pivot='key' type='{typ}' />"


# ---- text runs ----------------------------------------------------------------------------------------

def run(text: str, color: str, font: str, size: int, align: int | None = None) -> str:
    a = f" fontalignment='{align}'" if align is not None else ""
    return f"<run fontcolor='{color}' fontname='{font}' fontsize='{size}'{a}>{text}</run>"


def field(key: str) -> str:
    return f"&lt;{ref(key)}&gt;"


def formatted(*parts: str) -> str:
    return "<formatted-text>" + "".join(parts) + "</formatted-text>"


def lines(*runs: str) -> str:
    return NL.join(runs)


# ---- worksheets ---------------------------------------------------------------------------------------

PALETTES = {
    "Calc_flag_unfav": [("Above ceiling", ACCENT), ("Within ceiling", LIGHT)],
    "Calc_flag_prio": [("Over SLA", ACCENT), ("Within SLA", LIGHT)],
}


def palette_xml(key: str, qualified: bool) -> str:
    f = ref(key) if qualified else f"[{inst(key)[2]}]"
    maps = "".join(f"<map to='{c}'><bucket>&quot;{esc(v)}&quot;</bucket></map>" for v, c in PALETTES[key])
    return f"<encoding attr='color' field='{f}' type='palette'>{maps}</encoding>"


CHART_STYLE = ("<style-rule element='cell'><format attr='font-family' value='Tableau Book' />"
               "<format attr='font-size' value='10' /><format attr='color' value='#475569' />{cellfmt}</style-rule>"
               "<style-rule element='header'><format attr='border-style' value='none' /></style-rule>"
               "<style-rule element='label'><format attr='font-family' value='Tableau Book' />"
               "<format attr='font-size' value='10' /><format attr='color' value='#475569' />{labelfmt}</style-rule>"
               "<style-rule element='gridline'><format attr='line-visibility' value='off' /></style-rule>"
               "<style-rule element='table-div'><format attr='line-visibility' scope='rows' value='off' />"
               "<format attr='line-visibility' scope='cols' value='off' /></style-rule>"
               "<style-rule element='worksheet'><format attr='display-field-labels' scope='rows' value='false' />"
               "<format attr='display-field-labels' scope='cols' value='false' /></style-rule>")


def sheet(name: str, *, used: list[str], mark: str, encodings: str, rows: str = "", cols: str = "",
          title: str = "", subtitle: str = "", tooltip: str = "", label: str = "", palette: str = "",
          filters: str = "", sort: str = "", slices: str = "", axis_hide: str = "", mark_style: str = "",
          table_bg: str = "", cell_fmt: str = "", label_fmt: str = "", reflines: str = "") -> str:
    """One <worksheet>. `used` = column keys the sheet uses (base keys or calculated names)."""
    columns = {inst(k)[0] for k in used}
    dep = "".join(column_xml(n) for n in deps_of(columns)) + "".join(instance_xml(k) for k in used)
    head = ""
    if title:
        head = ("<layout-options><title><formatted-text>" + run(esc(title), INK, "Tableau Semibold", 13)
                + (NL + run(esc(subtitle), MUTED, "Tableau Book", 9) if subtitle else "")
                + "</formatted-text></title></layout-options>")
    style = ""
    if table_bg:
        style = f"<style><style-rule element='table'><format attr='background-color' value='{table_bg}' /></style-rule></style>"
    elif mark != "Text":
        pal = f"<style-rule element='mark'>{palette}</style-rule>" if palette else ""
        style = ("<style>" + pal + axis_hide + CHART_STYLE.format(cellfmt=cell_fmt, labelfmt=label_fmt) + "</style>")
    return (
        f"    <worksheet name='{esc(name)}'>\n      {head}\n      <table>\n        <view>\n"
        f"          <datasources><datasource caption='{DS_CAPTION}' name='{DS}' /></datasources>\n"
        f"          <datasource-dependencies datasource='{DS}'>{dep}</datasource-dependencies>\n"
        f"          {filters}{sort}{slices}<aggregation value='true' />\n        </view>\n        {style}\n"
        "        <panes>\n          <pane selection-relaxation-option='selection-relaxation-allow'>\n"
        f"            <view><breakdown value='auto' /></view>\n            <mark class='{mark}' />\n"
        f"            <encodings>{encodings}</encodings>{reflines}{tooltip}{label}\n"
        f"            <style><style-rule element='mark'>{mark_style}</style-rule></style>\n"
        f"          </pane>\n        </panes>\n        <rows>{rows}</rows>\n        <cols>{cols}</cols>\n"
        "      </table>\n    </worksheet>\n")


def kpi_sheet(name: str, value: str, label: str, context: list[str], extra: list[str]) -> str:
    keys = [value, *extra]
    enc = "".join(f"<text column='{ref(k)}' />" for k in keys)
    lab = ("<customized-label>" + formatted(
        lines(run(field(value), INK, "Tableau Bold", 26), run(esc(label), INK, "Tableau Semibold", 10),
              run("".join(context), MUTED, "Tableau Book", 9))) + "</customized-label>")
    return sheet(name, used=keys, mark="Text", encodings=enc, label=lab, table_bg="#ffffff",
                 mark_style="<format attr='mark-labels-show' value='true' />"
                            "<format attr='mark-labels-cull' value='false' /><format attr='mark-labels-mode' value='all' /><format attr='text-align' value='left' />")


def bar_label(key: str, size: int = 10) -> str:
    return "<customized-label>" + formatted(run(field(key), INK, "Tableau Book", size)) + "</customized-label>"


def tooltip(*parts: str) -> str:
    return "<customized-tooltip>" + formatted(*parts) + "</customized-tooltip>"


def hide_axis(scope: str, key: str) -> str:
    return (f"<style-rule element='axis'><format attr='display' class='0' field='{ref(key)}' "
            f"scope='{scope}' value='false' /></style-rule>")


MARK_BAR = ("<format attr='mark-labels-show' value='true' /><format attr='mark-labels-cull' value='false' /><format attr='mark-labels-mode' value='all' />"
            "<format attr='size' value='0.85' />")

# 'Mar 26' instead of 'March 2026': custom date formats are written with a leading '*'
MONTH_FMT = f"<format attr='text-format' field='{ref('month')}' value='*mmm yy' />"


def ceiling_line(axis_key: str, value_key: str, ident: str = "refline0") -> str:
    """Per-cell reference line on the bar axis whose value is carried on the lod shelf (same element as the
    budget line in recipes/finance_variance.py and the ceiling line in templates/finance_close.twb)."""
    return (f"<reference-line axis-column='{ref(axis_key)}' enable-instant-analytics='false' formula='max' "
            f"id='{ident}' label-type='none' scope='per-cell' value-column='{ref(value_key)}' z-order='1' />")


def worksheets() -> str:
    out = []
    out.append(kpi_sheet("KPI tickets", "Calc_tickets", "Tickets", ["All tickets in this export"], []))
    out.append(kpi_sheet("KPI median", "Calc_median_txt", "Median resolution", ["Resolved tickets only"], []))
    out.append(kpi_sheet("KPI backlog", "Calc_open", "Open backlog", ["Not yet resolved"], []))
    out.append(kpi_sheet("KPI sla", "Calc_breach_txt", "SLA breach rate", [field("Calc_ceiling_txt")], ["Calc_ceiling_txt"]))

    month_tip = tooltip(run(f"&lt;{ref('month')}&gt;", INK, "Tableau Semibold", 11), NL,
                        run(f"Breach rate &lt;{ref('Calc_breach_txt')}&gt; · &lt;{ref('Calc_ceiling_txt')}&gt;",
                            "#475569", "Tableau Book", 10), NL,
                        run(f"&lt;{ref('Calc_tickets_txt')}&gt; tickets", MUTED, "Tableau Book", 9))
    out.append(sheet(
        "SLA breach rate by month",
        used=["month", "Calc_breach_pct", "Calc_ceiling_line", "Calc_flag_unfav", "Calc_breach_txt", "Calc_ceiling_txt",
              "Calc_tickets_txt"], mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_unfav')}' /><lod column='{ref('Calc_ceiling_line')}' />"
                   f"<text column='{ref('Calc_breach_txt')}' /><tooltip column='{ref('Calc_breach_txt')}' />"
                   f"<tooltip column='{ref('Calc_ceiling_txt')}' /><tooltip column='{ref('Calc_tickets_txt')}' />"),
        rows=ref("Calc_breach_pct"), cols=ref("month"), title="SLA breach rate by month",
        subtitle="Columns are the share of tickets that breached SLA, the line is the ceiling; the accent marks months above it",
        tooltip=month_tip, label=bar_label("Calc_breach_txt", 9), palette=palette_xml("Calc_flag_unfav", True),
        axis_hide=hide_axis("rows", "Calc_breach_pct"), mark_style=MARK_BAR, label_fmt=MONTH_FMT,
        reflines=ceiling_line("Calc_breach_pct", "Calc_ceiling_line")))

    cat_tip = tooltip(run(f"&lt;{ref('category')}&gt;", INK, "Tableau Semibold", 11), NL,
                      run(f"Breach rate &lt;{ref('Calc_breach_txt')}&gt; · &lt;{ref('Calc_ceiling_txt')}&gt;",
                          "#475569", "Tableau Book", 10), NL,
                      run(f"&lt;{ref('Calc_tickets_txt')}&gt; tickets", MUTED, "Tableau Book", 9))
    out.append(sheet(
        "SLA breach rate by category",
        used=["category", "Calc_breach_pct", "Calc_ceiling_line", "Calc_flag_unfav", "Calc_breach_txt", "Calc_ceiling_txt",
              "Calc_tickets_txt"], mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_unfav')}' /><lod column='{ref('Calc_ceiling_line')}' />"
                   f"<text column='{ref('Calc_breach_txt')}' /><tooltip column='{ref('Calc_breach_txt')}' />"
                   f"<tooltip column='{ref('Calc_ceiling_txt')}' /><tooltip column='{ref('Calc_tickets_txt')}' />"),
        rows=ref("category"), cols=ref("Calc_breach_pct"), title="SLA breach rate by category",
        subtitle="Worst category first; the accent marks categories above the ceiling · click a bar to filter",
        tooltip=cat_tip, label=bar_label("Calc_breach_txt"), palette=palette_xml("Calc_flag_unfav", True),
        sort=f"<sort class='computed' column='{ref('category')}' direction='DESC' using='{ref('Calc_breach_pct')}' />",
        axis_hide=hide_axis("cols", "Calc_breach_pct"), mark_style=MARK_BAR,
        reflines=ceiling_line("Calc_breach_pct", "Calc_ceiling_line")))

    prio_tip = tooltip(run(f"&lt;{ref('priority')}&gt;", INK, "Tableau Semibold", 11), NL,
                       run(f"Median &lt;{ref('Calc_median_txt')}&gt; vs SLA &lt;{ref('Calc_sla_hours_txt')}&gt;",
                           "#475569", "Tableau Book", 10), NL,
                       run(f"&lt;{ref('Calc_tickets_txt')}&gt; tickets", MUTED, "Tableau Book", 9))
    out.append(sheet(
        "Resolution time by priority",
        used=["priority", "Calc_median", "Calc_sla_hours", "Calc_flag_prio", "Calc_median_txt", "Calc_sla_hours_txt",
              "Calc_tickets_txt"], mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_prio')}' /><lod column='{ref('Calc_sla_hours')}' />"
                   f"<text column='{ref('Calc_median_txt')}' /><tooltip column='{ref('Calc_median_txt')}' />"
                   f"<tooltip column='{ref('Calc_sla_hours_txt')}' /><tooltip column='{ref('Calc_tickets_txt')}' />"),
        rows=ref("priority"), cols=ref("Calc_median"), title="Median resolution time by priority",
        subtitle="Hours; the line is the SLA target, the accent marks priorities over it · click a bar to filter",
        tooltip=prio_tip, label=bar_label("Calc_median_txt"), palette=palette_xml("Calc_flag_prio", True),
        sort=f"<sort class='computed' column='{ref('priority')}' direction='ASC' using='{ref('Calc_sla_hours')}' />",
        axis_hide=hide_axis("cols", "Calc_median"), mark_style=MARK_BAR,
        reflines=ceiling_line("Calc_median", "Calc_sla_hours")))
    return "".join(out)


KPI_SHEETS = ["KPI tickets", "KPI median", "KPI backlog", "KPI sla"]
CHARTS = ["SLA breach rate by month", "SLA breach rate by category", "Resolution time by priority"]
SHEETS = [*KPI_SHEETS, *CHARTS]
HIDDEN: list[str] = []


# ---- dashboard ----------------------------------------------------------------------------------------

def zone_box(x: int, y: int, w: int, h: int) -> str:
    """px -> Tableau's 0..100000 grid, rounding the edges (not the sizes) so neighbours never overlap."""
    x0, y0, x1, y1 = (round(x * U / W), round(y * U / H), round((x + w) * U / W), round((y + h) * U / H))
    return f'x="{x0}" y="{y0}" w="{x1 - x0}" h="{y1 - y0}"'


PLAIN = ("<zone-style><format attr='border-style' value='none' /><format attr='margin' value='0' />"
         "<format attr='padding' value='0' /></zone-style>")
CARD_STYLE = (f"<zone-style><format attr='border-color' value='{BORDER}' /><format attr='border-style' value='solid' />"
              f"<format attr='border-width' value='1' /><format attr='margin' value='0' />"
              f"<format attr='padding' value='{PAD}' /><format attr='background-color' value='{CARD}' /></zone-style>")


def dashboard() -> str:
    iw = W - 2 * OUTER                       # 1256
    kw = (iw - 3 * OUTER) // 4               # 305
    y_head, h_head = OUTER, 52
    y_kpi, h_kpi = y_head + h_head + OUTER, 112
    y_trend, h_trend = y_kpi + h_kpi + OUTER, 272
    y_low = y_trend + h_trend + OUTER
    h_low = H - OUTER - y_low
    w_cat = 640
    zones = [
        f'<zone {zone_box(OUTER, y_head, 640, h_head)} id="2" type-v2="text">'
        + formatted(lines(run("Support SLA · Resolution and Backlog", INK, "Tableau Bold", 20),
                          run("SLA performance by month, category and priority · Click a bar to filter",
                              MUTED, "Tableau Book", 9))) + PLAIN + "</zone>",
        f'<zone {zone_box(OUTER + 660, y_head + 6, iw - 660, 24)} id="3" type-v2="text">'
        + formatted(run("■ ", ACCENT, "Tableau Book", 11, 2),
                    run("Above ceiling / over SLA     ", INK, "Tableau Book", 9, 2),
                    run("■ ", LIGHT, "Tableau Book", 11, 2), run("Within ceiling", INK, "Tableau Book", 9, 2))
        + PLAIN + "</zone>",
    ]
    for i, name in enumerate(KPI_SHEETS):
        zones.append(f'<zone {zone_box(OUTER + i * (kw + OUTER), y_kpi, kw, h_kpi)} id="{4 + i}" '
                     f'name="{esc(name)}" show-title="false">{CARD_STYLE}</zone>')
    zones += [
        f'<zone {zone_box(OUTER, y_trend, iw, h_trend)} id="8" name="{CHARTS[0]}" show-title="true">{CARD_STYLE}</zone>',
        f'<zone {zone_box(OUTER, y_low, w_cat, h_low)} id="9" name="{CHARTS[1]}" show-title="true">{CARD_STYLE}</zone>',
        f'<zone {zone_box(OUTER + w_cat + OUTER, y_low, iw - w_cat - OUTER, h_low)} id="10" '
        f'name="{CHARTS[2]}" show-title="true">{CARD_STYLE}</zone>',
    ]
    return (f"    <dashboard name='{esc(DASH)}'>\n      <style><style-rule element='table'>"
            f"<format attr='background-color' value='{CANVAS}' /></style-rule></style>\n"
            f"      <size maxheight='{H}' maxwidth='{W}' minheight='{H}' minwidth='{W}' sizing-mode='fixed' />\n"
            f'      <zones><zone h="{U}" id="1" type-v2="layout-basic" w="{U}" x="0" y="0">'
            + "".join(zones) + "</zone></zones>\n    </dashboard>\n")


def action(n: int, src: str, fld: str) -> str:
    """Filter action: a bar on `src` filters every other chart on `fld` (the KPI cards and the source are excluded)."""
    cap = f"Filter from {src}"
    exclude = ",".join([src, *KPI_SHEETS, *HIDDEN])
    expr = f"tsl:{DASH.replace(' ', '%20')}?%5B{DS}%5D.%5B{fld}%5D~s0=&lt;[{fld}]~na&gt;"
    return (
        f"    <action caption='{esc(cap)}' name='[Action{n}]'>\n"
        "      <activation auto-clear='true' type='on-select' />\n"
        f"      <source dashboard='{esc(DASH)}' type='sheet' worksheet='{esc(src)}' />\n"
        f"      <link caption='{esc(cap)}' delimiter=',' escape='\\' expression='{expr}' include-null='true' "
        "multi-select='true' url-escape='true' />"
        "<command command='tsc:tsl-filter'>\n"
        f"        <param name='exclude' value='{esc(exclude)}' />\n"
        f"        <param name='target' value='{esc(DASH)}' />\n      </command>\n    </action>\n")


def actions() -> str:
    """Category bars -> month + priority views; priority bars -> month + category views (never the KPI cards)."""
    return action(1, CHARTS[1], "category") + action(2, CHARTS[2], "priority")


def windows() -> str:
    cards = ("<cards><edge name='left'><strip size='160'><card type='pages' /><card type='filters' />"
             "<card type='marks' /></strip></edge></cards>")
    hidden = "".join(f"<window class='worksheet' hidden='true' name='{esc(n)}'>{cards}</window>"
                     for n in [*KPI_SHEETS, *HIDDEN, *CHARTS])
    views = "".join(f"<viewpoint name='{esc(n)}'><zoom type='entire-view' /></viewpoint>" for n in SHEETS)
    return (f"  <windows source-height='30'>\n    {hidden}\n"
            f"    <window class='dashboard' maximized='true' name='{esc(DASH)}'>\n"
            f"      <viewpoints>{views}</viewpoints>\n      <active id='-1' />\n"
            "      <simple-id uuid='{5B7D1E42-9C36-4A08-B2F5-6E1A8D3C7F90}' />\n    </window>\n  </windows>\n")


def datasource() -> str:
    cols = "".join(f"<column datatype='{dt}' name='{n}' ordinal='{i}' />" for i, (n, dt) in enumerate(CSV_COLUMNS))
    all_cols = "".join(column_xml(n) for n in [*BASE, *CALCS])
    instances = "".join(f"      {instance_xml(k)}\n" for k in PALETTES)
    pal = "".join(palette_xml(k, False) for k in PALETTES)
    return (
        f"    <datasource caption='{DS_CAPTION}' inline='true' name='{DS}' version='18.1'>\n"
        "      <connection class='federated'>\n        <named-connections>\n"
        f"          <named-connection caption='{DS_CAPTION}' name='textscan.ops'>\n"
        f"            <connection class='textscan' directory='.' filename='{DS_CAPTION}.csv' password='' server='' />\n"
        "          </named-connection>\n        </named-connections>\n"
        f"        <relation connection='textscan.ops' name='{DS_CAPTION}.csv' table='[{DS_CAPTION}#csv]' type='table'>\n"
        f"          <columns character-set='UTF-8' header='yes' locale='en_US' separator=','>{cols}</columns>\n"
        "        </relation>\n      </connection>\n"
        f"      {all_cols}\n{instances}"
        "      <layout dim-ordering='alphabetic' dim-percentage='0.5' measure-ordering='alphabetic' "
        "measure-percentage='0.4' show-structure='true' />\n"
        f"      <style><style-rule element='mark'>{pal}</style-rule></style>\n    </datasource>\n")


HEADER = """<?xml version='1.0' encoding='utf-8' ?>
<workbook original-version='18.1' source-build='2026.2.2 (20262.26.0819.2015)' source-platform='mac' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>
  <document-format-change-manifest>
    <AnimationOnByDefault />
    <BasicButtonObject />
    <BasicButtonObjectTextSupport />
    <CollapsiblePane />
    <MarkAnimation />
    <SetMembershipControl />
    <VizInTooltipHideWorksheet />
    <WindowsPersistSimpleIdentifiers />
    <WorksheetBackgroundTransparency />
    <ZoneVisibilityControl />
  </document-format-change-manifest>
  <preferences>
    <preference name='ui.encoding.shelf.height' value='24' />
    <preference name='ui.shelf.height' value='26' />
  </preferences>
"""


def build() -> str:
    return (HEADER + "  <datasources>\n" + datasource() + "  </datasources>\n  <actions>\n" + actions()
            + "  </actions>\n  <worksheets>\n" + worksheets() + "  </worksheets>\n  <dashboards>\n"
            + dashboard() + "  </dashboards>\n" + windows() + "</workbook>\n")


def main() -> None:
    text = build()
    ET.fromstring(text.encode("utf-8"))  # must be well-formed before it is written
    OUT.write_text(text, encoding="utf-8")
    sample = ROOT / "examples" / "ops_sla" / "input" / "support_tickets.csv"
    work = ROOT / "work" / "recipe_data"  # the workbook reads the CSV plus the derived SLA columns
    derive.enrich(sample, work / sample.name, "ops", CONTRACT)
    result = twb_validate.validate(OUT, csv_dir=work)
    print(f"wrote {OUT.relative_to(ROOT)}: {twb_validate.summary(result)}")
    if not result["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
