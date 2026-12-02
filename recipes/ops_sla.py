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

import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tdb import derive, fmt, twb_validate  # noqa: E402
from tdb.twb_kit import (  # noqa: E402
    ACCENT,
    CANVAS,
    CARD_STYLE,
    INK,
    LIGHT,
    MARK_BAR,
    MUTED,
    NL,
    OUTER,
    PLAIN,
    SLATE,
    H,
    Kit,
    U,
    W,
    assemble,
    esc,
    formatted,
    kpi_card,
    lines,
    run,
    status_zone,
    tooltip,
    zone_box,
)

OUT = ROOT / "templates" / "ops_sla.twb"
FIXTURE = ROOT / "tests" / "fixtures" / "ops_sla"  # small hand-made CSV with all 14 interface columns
CONTRACT = yaml.safe_load((ROOT / "datasets" / "support_tickets.yaml").read_text(encoding="utf-8"))
CEILING = float(CONTRACT["max_breach_pct"])
DS, DS_CAPTION = "federated.ops", "support_tickets"
DASH = "SLA dashboard"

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


def hours(e: str) -> str:
    """Tableau string expression: '18.5 h' (one decimal, '.0' kept), 'n/a' for NULL."""
    r = f"ROUND({e}, 1)"
    return f'IF ISNULL({e}) THEN "n/a" ELSE STR({r}) + IF CONTAINS(STR({r}), ".") THEN "" ELSE ".0" END + " h" END'


# calculated fields: name -> dict(caption, datatype, role, type, formula, fmt)
K = Kit(DS, DS_CAPTION, BASE)
CALCS = K.calcs
calc, inst, ref, field, deps_of = K.calc, K.inst, K.ref, K.field, K.deps_of
column_xml, instance_xml, palette_xml = K.column_xml, K.instance_xml, K.palette_xml
sheet, kpi_sheet, bar_label = K.sheet, K.kpi_sheet, K.bar_label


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
# KPI sparklines: the cards count ALL tickets in the export, so each line spans all months too (no window filter);
# months are ticket creation months. The plotted series is shifted to its own minimum (Kit.spark_calc), the tooltip
# shows the real monthly value.
calc("Calc_one", "Trend (series)", "string", "dimension", "nominal", '"Trend"')
SPARK_VALUES = ["Calc_tickets", "Calc_median", "Calc_open", "Calc_breach_pct"]
SPARK_TEXT = ["Calc_tickets_txt", "Calc_median_txt", "Calc_open", "Calc_breach_txt"]
for _v in SPARK_VALUES:
    K.spark_calc(f"Calc_spark_{_v[5:]}", f"Sparkline {_v[5:]} (shifted)", f"[{_v}]")

# fixed instances of base columns
calc("Calc_status_txt", "Period shown (text)", "string", "measure", "nominal",
     '"Tickets created " + LEFT(DATENAME(\'month\',MIN([created_date])),3) + " " + STR(YEAR(MIN([created_date]))) + " to " + LEFT(DATENAME(\'month\',MAX([created_date])),3) + " " + STR(YEAR(MAX([created_date]))) + " · click a bar again to clear"')

INST_BASE = K.inst_base = {
    "month": ("created_date", "Month-Trunc", "tmn:created_date:ok", "ordinal"),
    "month_c": ("created_date", "Month-Trunc", "tmn:created_date:qk", "quantitative"),
    "category": ("category", "None", "none:category:nk", "nominal"),
    "priority": ("priority", "None", "none:priority:nk", "nominal"),
    "records": ("Number of Records", "Sum", "sum:Number of Records:qk", "quantitative"),
}


# ---- text runs ----------------------------------------------------------------------------------------


# ---- worksheets ---------------------------------------------------------------------------------------

PALETTES = K.palettes = {
    "Calc_flag_unfav": [("Above ceiling", ACCENT), ("Within ceiling", LIGHT)],
    "Calc_flag_prio": [("Over SLA", ACCENT), ("Within SLA", LIGHT)],
    "Calc_one": [("Trend", SLATE)],
}


hide_axis = K.hide_axis


# 'Mar 26' instead of 'March 2026': custom date formats are written with a leading '*'
MONTH_FMT = K.month_fmt()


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

    whats = ["tickets created", "median resolution", "of these still open", "breach rate"]
    for spark, value, text, what in zip(SPARKS, SPARK_VALUES, SPARK_TEXT, whats, strict=True):
        tip = tooltip(run(f"&lt;{ref('month_c')}&gt;", INK, "Tableau Semibold", 11), NL,
                      run(f"&lt;{ref(text)}&gt; {what}", "#475569", "Tableau Book", 10))
        out.append(K.spark_sheet(spark, month="month_c", plot=f"Calc_spark_{value[5:]}", value=text,
                                 color_flag="Calc_one", used=[], tip=tip))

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
    out.append(K.status_sheet(STATUS, "Calc_status_txt"))
    return "".join(out)


KPI_SHEETS = ["KPI tickets", "KPI median", "KPI backlog", "KPI sla"]
CHARTS = ["SLA breach rate by month", "SLA breach rate by category", "Resolution time by priority"]
SPARKS = [f"{k} trend" for k in KPI_SHEETS]  # "KPI ..." names: the validator keeps them out of every filter action
STATUS = "KPI period shown"  # header text sheet; the "KPI" prefix keeps it out of every filter action
SHEETS = [*KPI_SHEETS, STATUS, *CHARTS]
HIDDEN: list[str] = []


# ---- dashboard ----------------------------------------------------------------------------------------


def dashboard() -> str:
    iw = W - 2 * OUTER                       # 1256
    kw = (iw - 3 * OUTER) // 4               # 305
    y_head, h_head = OUTER, 52
    y_kpi, h_kpi = y_head + h_head + OUTER, 164
    y_trend, h_trend = y_kpi + h_kpi + OUTER, 256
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
        status_zone(OUTER + 660, y_head + 30, iw - 660, STATUS),
    ]
    for i, name in enumerate(KPI_SHEETS):
        zones.append(kpi_card(OUTER + i * (kw + OUTER), y_kpi, kw, h_kpi, (11 + i, 4 + i, 15 + i), name, SPARKS[i]))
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
    exclude = ",".join([src, *KPI_SHEETS, STATUS, *SPARKS, *HIDDEN])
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
                     for n in [*KPI_SHEETS, STATUS, *SPARKS, *HIDDEN, *CHARTS])
    views = "".join(f"<viewpoint name='{esc(n)}'><zoom type='entire-view' /></viewpoint>" for n in [*SHEETS, *SPARKS])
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


def build() -> str:
    return assemble(datasource(), actions(), worksheets(), dashboard(), windows())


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
