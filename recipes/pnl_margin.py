"""Generate templates/pnl_margin.twb: the P&L margin dashboard (where is margin made or lost vs the prior year).

Layout (1280x860, F-pattern, one accent): header; four KPI cards for the Current 12 months, each with its change
vs the prior year (Revenue, Gross margin, Operating margin, Operating income); monthly revenue columns labelled
with the month's gross margin; then gross margin by segment and the cost lines as a share of revenue.

Every per-row rule (category mapping, signs, scenarios, the Current and Prior windows, month alignment, segment
ranks, whether a like-for-like prior year exists) is computed in Python (src/tdb/pnl.py via src/tdb/derive.py) and
written into the job's CSV copy. The workbook only sums, filters on plain text columns and compares two aggregate
margins, so the accent follows the filter actions: click a segment and the months are re-coloured by that
segment's margin against its own prior year. Prior rows carry the Current month they compare to, so a month
filter keeps both sides. XML idioms come from the other recipes and templates/finance_close.twb (the measure
filter), shared helpers in src/tdb/twb_kit.py.

    .venv/bin/python recipes/pnl_margin.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tdb import derive, fmt, twb_validate  # noqa: E402
from tdb import pnl as P  # noqa: E402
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

OUT = ROOT / "templates" / "pnl_margin.twb"
CONTRACT = yaml.safe_load((ROOT / "datasets" / "pnl_lines.yaml").read_text(encoding="utf-8"))
DS, DS_CAPTION = "federated.pnl", "pnl_lines"
DASH = "Profit and margin dashboard"

# the 22 interface columns in order: 6 contract columns, then the derived ones (src/tdb/derive.py, pnl)
CSV_COLUMNS = [("period", "date"), ("segment", "string"), ("line_item", "string"), ("category", "string"),
               ("scenario", "string"), ("amount_usd", "real"), ("category_norm", "string"), ("amount_norm", "real"),
               ("comp_period", "string"), ("month_key", "string"), ("month_label", "string"),
               ("month_order", "integer"), ("revenue_amt", "real"), ("cogs_amt", "real"), ("cost_amt", "real"),
               ("opinc_amt", "real"), ("is_cost", "integer"), ("segment_rank", "integer"), ("segment_tier", "string"),
               ("py_ok", "integer"), ("py_note", "string"), ("window_label", "string")]
assert [c for c, _ in CSV_COLUMNS] == [CONTRACT["roles"][r] for r in derive.PNL_RAW_ROLES] + derive.PNL_DERIVED
USD = 'c"$"#,##0'
PCT = "p0.0%"
STYLE = {k: str(v["delta"]) for k, v in CONTRACT["metrics"].items()}  # growth | bps | change, as in the app
DIRECTION = {k: str(v.get("direction") or "") for k, v in CONTRACT["metrics"].items()}  # higher | lower is better
VS = str(CONTRACT["metrics"]["revenue"]["period"])  # "vs PY"
_CAPTIONS = {"amount_usd": "Amount (raw)", "category_norm": "P&L category", "amount_norm": "Amount (normalised)",
             "comp_period": "Comparison period", "revenue_amt": "Revenue", "cogs_amt": "COGS", "cost_amt": "Cost",
             "opinc_amt": "Operating income", "line_item": "P&L line", "month_label": "Month"}

# base columns: name -> (datatype, role, type, caption, default-format)
BASE: dict[str, tuple[str, str, str, str, str]] = {}
for _name, _dt in CSV_COLUMNS:
    _measure = _dt == "real" or _name in ("is_cost", "py_ok")
    BASE[_name] = (_dt, "measure" if _measure else "dimension",
                   "quantitative" if _measure else "ordinal" if _dt == "date" else "nominal",
                   _CAPTIONS.get(_name, _name.replace("_", " ").capitalize()), USD if _dt == "real" else "")

K = Kit(DS, DS_CAPTION, BASE)
CALCS = K.calcs
calc, inst, ref, field = K.calc, K.inst, K.ref, K.field
column_xml, instance_xml, palette_xml = K.column_xml, K.instance_xml, K.palette_xml
sheet, kpi_sheet, bar_label = K.sheet, K.kpi_sheet, K.bar_label
hide_axis = K.hide_axis

CUR, PRI = '[comp_period] = "Current"', '[comp_period] = "Prior"'


def side(col: str, cond: str) -> str:
    return f"ZN(SUM(IF {cond} THEN [{col}] END))"


def pct_txt(e: str) -> str:
    return f'IF ISNULL({e}) THEN "n/a" ELSE ' + fmt.tableau_pct(e) + " END"


def vs(cur: str, prior: str, key: str, ok: str) -> str:
    """The change vs PY in the app's words, or the reason there is none (py_note, decided in Python)."""
    return (f"IF MIN([py_ok]) = 1 AND {ok} THEN " + fmt.tableau_vs_prior(cur, prior, STYLE[key], VS, DIRECTION[key])
            + f' ELSEIF MIN([py_ok]) = 1 THEN "n/a {VS}" ELSE MIN([py_note]) END')


calc("Number of Records", "P&L rows", "integer", "measure", "quantitative", "1")
for _c, _cap in (("revenue_amt", "Revenue"), ("cogs_amt", "COGS"), ("opinc_amt", "Operating income"),
                 ("cost_amt", "Cost")):
    _k = _c.split("_")[0]
    calc(f"Calc_{_k}_cur", f"{_cap}, current", "real", "measure", "quantitative", side(_c, CUR), USD)
    calc(f"Calc_{_k}_py", f"{_cap}, prior year", "real", "measure", "quantitative", side(_c, PRI), USD)
for _s in ("cur", "py"):
    _when = "current" if _s == "cur" else "prior year"
    calc(f"Calc_gm_{_s}", f"Gross margin, {_when}", "real", "measure", "quantitative",
         f"IF [Calc_revenue_{_s}] = 0 THEN NULL ELSE ([Calc_revenue_{_s}] - [Calc_cogs_{_s}]) / [Calc_revenue_{_s}] END", PCT)
    calc(f"Calc_om_{_s}", f"Operating margin, {_when}", "real", "measure", "quantitative",
         f"IF [Calc_revenue_{_s}] = 0 THEN NULL ELSE [Calc_opinc_{_s}] / [Calc_revenue_{_s}] END", PCT)
    # cost lines as a share of ALL revenue in the view: EXCLUDE drops the category from the denominator's level of
    # detail; the filter actions (dimension filters) apply before it, the is-cost measure filter after it
    _cond = CUR if _s == "cur" else PRI
    calc(f"Calc_share_{_s}", f"Share of revenue, {_when}", "real", "measure", "quantitative",
         f"IF MIN({{EXCLUDE [category_norm] : {side('revenue_amt', _cond)}}}) = 0 THEN NULL "
         f"ELSE [Calc_cost_{_s}] / MIN({{EXCLUDE [category_norm] : {side('revenue_amt', _cond)}}}) END", PCT)
# KPI sparklines: the cards cover the Current window, so each line keeps only Current rows (one point per month of
# that window); the plotted series is shifted to its own minimum (Kit.spark_calc), the tooltip shows the real value
calc("Calc_one", "Trend (series)", "string", "dimension", "nominal", '"Trend"')
SPARK_VALUES = ["Calc_revenue_cur", "Calc_gm_cur", "Calc_om_cur", "Calc_opinc_cur"]
SPARK_TEXT = ["Calc_revenue_txt", "Calc_gm_txt", "Calc_om_txt", "Calc_opinc_txt"]
for _v in SPARK_VALUES:
    K.spark_calc(f"Calc_spark_{_v[5:-4]}", f"Sparkline {_v[5:-4]} (shifted)", f"[{_v}]")
calc("Calc_month_order", "Month order", "integer", "measure", "quantitative", "MIN([month_order])")
calc("Calc_is_cost", "Is a cost line", "integer", "measure", "quantitative", "MAX([is_cost])")
calc("Calc_revenue_txt", "Revenue (text)", "string", "measure", "nominal", fmt.tableau_money("[Calc_revenue_cur]"))
calc("Calc_opinc_txt", "Operating income (text)", "string", "measure", "nominal",
     f'IF [Calc_opinc_cur] < 0 THEN "-" + ({fmt.tableau_money("[Calc_opinc_cur]")}) '
     f'ELSE {fmt.tableau_money("[Calc_opinc_cur]")} END')
calc("Calc_cost_txt", "Cost (text)", "string", "measure", "nominal", fmt.tableau_money("[Calc_cost_cur]"))
calc("Calc_gm_txt", "Gross margin (text)", "string", "measure", "nominal", pct_txt("[Calc_gm_cur]"))
calc("Calc_gm_py_txt", "Gross margin, prior year (text)", "string", "measure", "nominal", pct_txt("[Calc_gm_py]"))
calc("Calc_om_txt", "Operating margin (text)", "string", "measure", "nominal", pct_txt("[Calc_om_cur]"))
calc("Calc_share_txt", "Share of revenue (text)", "string", "measure", "nominal", pct_txt("[Calc_share_cur]"))
calc("Calc_share_py_txt", "Share of revenue, prior year (text)", "string", "measure", "nominal",
     pct_txt("[Calc_share_py]"))
calc("Calc_window_txt", "Current window (text)", "string", "measure", "nominal", "MIN([window_label])")
calc("Calc_revenue_vs", "Revenue vs PY (text)", "string", "measure", "nominal",
     vs("[Calc_revenue_cur]", "[Calc_revenue_py]", "revenue", "[Calc_revenue_py] <> 0"))
calc("Calc_gm_vs", "Gross margin vs PY (text)", "string", "measure", "nominal",
     vs("[Calc_gm_cur]", "[Calc_gm_py]", "gross_margin", "NOT ISNULL([Calc_gm_cur]) AND NOT ISNULL([Calc_gm_py])"))
calc("Calc_om_vs", "Operating margin vs PY (text)", "string", "measure", "nominal",
     vs("[Calc_om_cur]", "[Calc_om_py]", "op_margin", "NOT ISNULL([Calc_om_cur]) AND NOT ISNULL([Calc_om_py])"))
calc("Calc_opinc_vs", "Operating income vs PY (text)", "string", "measure", "nominal",
     vs("[Calc_opinc_cur]", "[Calc_opinc_py]", "op_income", "NOT ISNULL([Calc_opinc_py])"))
# colour flags: aggregate measure calcs (usr: instance) comparing two aggregates, so they follow the filter actions
calc("Calc_flag_gm", "Margin below PY flag", "string", "measure", "nominal",
     'IF [Calc_gm_cur] < [Calc_gm_py] THEN "Below PY" ELSE "Other" END')
# only operating cost lines (COGS, OpEx, D&A) can take the accent: interest and tax rise with profit, nothing to act on
calc("Calc_flag_cost", "Operating cost share above PY flag", "string", "measure", "nominal",
     f'IF [Calc_share_cur] > [Calc_share_py] AND MIN([category_norm]) <> "{P.INT_TAX}" THEN "Above PY" ELSE "Other" END')

calc("Calc_status_txt", "Period shown (text)", "string", "measure", "nominal",
     '"Current " + [Calc_window_txt] + " vs prior year · click a bar again to clear"')

INST_BASE = K.inst_base = {
    "month": ("month_label", "None", "none:month_label:nk", "nominal"),
    "month_c": ("period", "Month-Trunc", "tmn:period:qk", "quantitative"),
    "segment": ("segment", "None", "none:segment:nk", "nominal"),
    "category": ("category_norm", "None", "none:category_norm:nk", "nominal"),
    "comp": ("comp_period", "None", "none:comp_period:nk", "nominal"),
    "tier": ("segment_tier", "None", "none:segment_tier:nk", "nominal"),
}
PALETTES = K.palettes = {
    "Calc_flag_gm": [("Below PY", ACCENT), ("Other", LIGHT)],
    "Calc_flag_cost": [("Above PY", ACCENT), ("Other", LIGHT)],
    "Calc_one": [("Trend", SLATE)],
}


def keep(key: str, values: list[str]) -> str:
    """Categorical filter keeping `values` (same XML as recipes/ar_aging.py and the tier filter in sales_growth)."""
    lvl = f"[{inst(key)[2]}]"
    members = "".join(f"<groupfilter function='member' level='{lvl}' member='&quot;{esc(v)}&quot;' />" for v in values)
    return (f"<filter class='categorical' column='{ref(key)}'><groupfilter function='union' "
            "user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate'>"
            f"{members}</groupfilter></filter>")


def at_least(key: str, low: int, high: int) -> str:
    """Measure filter (same XML as the rank filter in templates/finance_close.twb): applied after the LOD."""
    return (f"<filter class='quantitative' column='{ref(key)}' included-values='in-range'>"
            f"<min>{low}</min><max>{high}</max></filter>")


def slices(*keys: str) -> str:
    return "<slices>" + "".join(f"<column>{ref(k)}</column>" for k in keys) + "</slices>"


def tip(head: str, *body: str) -> str:
    parts = [run(head, INK, "Tableau Semibold", 11)]
    for i, b in enumerate(body):
        parts += [NL, run(b, "#475569" if i == 0 else MUTED, "Tableau Book", 10 if i == 0 else 9)]
    return tooltip(*parts)


def f(key: str) -> str:
    return f"&lt;{ref(key)}&gt;"


KPI_SHEETS = ["KPI revenue", "KPI gross margin", "KPI operating margin", "KPI operating income"]
CHARTS = ["Monthly revenue and margin", "Gross margin by segment", "Costs as a share of revenue"]
SPARKS = [f"{k} trend" for k in KPI_SHEETS]  # "KPI ..." names: the validator keeps them out of every filter action
STATUS = "KPI period shown"  # header text sheet; the "KPI" prefix keeps it out of every filter action
SHEETS = [*KPI_SHEETS, STATUS, *CHARTS]
COMPARED = keep("comp", [P.CURRENT, P.PRIOR])


def worksheets() -> str:
    out = [
        kpi_sheet(KPI_SHEETS[0], "Calc_revenue_txt", "Revenue",
                  [field("Calc_window_txt"), " · ", field("Calc_revenue_vs")], ["Calc_window_txt", "Calc_revenue_vs"]),
        kpi_sheet(KPI_SHEETS[1], "Calc_gm_txt", "Gross margin", [field("Calc_gm_vs")], ["Calc_gm_vs"]),
        kpi_sheet(KPI_SHEETS[2], "Calc_om_txt", "Operating margin (EBIT)", [field("Calc_om_vs")], ["Calc_om_vs"]),
        kpi_sheet(KPI_SHEETS[3], "Calc_opinc_txt", "Operating income (EBIT)", [field("Calc_opinc_vs")],
                  ["Calc_opinc_vs"]),
    ]
    current = keep("comp", [P.CURRENT])
    whats = ["revenue", "gross margin", "operating margin", "operating income"]
    for spark, value, text, what in zip(SPARKS, SPARK_VALUES, SPARK_TEXT, whats, strict=True):
        stip = tooltip(run(f"&lt;{ref('month_c')}&gt;", INK, "Tableau Semibold", 11), NL,
                       run(f"&lt;{ref(text)}&gt; {what}", "#475569", "Tableau Book", 10))
        out.append(K.spark_sheet(spark, month="month_c", plot=f"Calc_spark_{value[5:-4]}", value=text,
                                 color_flag="Calc_one", used=["comp"], filters=current, tip=stip))
    out.append(sheet(
        CHARTS[0],
        used=["month", "comp", "Calc_revenue_cur", "Calc_month_order", "Calc_flag_gm", "Calc_gm_txt",
              "Calc_revenue_txt", "Calc_gm_py_txt", "Calc_gm_vs"],
        mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_gm')}' /><text column='{ref('Calc_gm_txt')}' />"
                   f"<tooltip column='{ref('Calc_revenue_txt')}' /><tooltip column='{ref('Calc_gm_py_txt')}' />"
                   f"<tooltip column='{ref('Calc_gm_vs')}' />"),
        rows=ref("Calc_revenue_cur"), cols=ref("month"), title="Monthly revenue and gross margin",
        subtitle="Columns are revenue, labels the gross margin; the accent marks months whose margin is below the "
                 "same month last year · click a month to filter",
        tooltip=tip(f"{f('month')}", f"Revenue {f('Calc_revenue_txt')} · gross margin {f('Calc_gm_txt')}",
                    f"Same month last year {f('Calc_gm_py_txt')} ({f('Calc_gm_vs')})"),
        label=bar_label("Calc_gm_txt", 9), palette=palette_xml("Calc_flag_gm", True),
        filters=COMPARED,
        sort=f"<sort class='computed' column='{ref('month')}' direction='ASC' using='{ref('Calc_month_order')}' />",
        slices=slices("comp"), axis_hide=hide_axis("rows", "Calc_revenue_cur"), mark_style=MARK_BAR))
    out.append(sheet(
        CHARTS[1],
        used=["segment", "comp", "tier", "Calc_gm_cur", "Calc_flag_gm", "Calc_gm_txt", "Calc_gm_py_txt", "Calc_gm_vs",
              "Calc_revenue_txt"],
        mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_gm')}' /><text column='{ref('Calc_gm_txt')}' />"
                   f"<tooltip column='{ref('Calc_gm_py_txt')}' /><tooltip column='{ref('Calc_gm_vs')}' />"
                   f"<tooltip column='{ref('Calc_revenue_txt')}' />"),
        rows=ref("segment"), cols=ref("Calc_gm_cur"), title="Gross margin by segment",
        subtitle=f"The {P.TOP_N} largest segments by revenue; the accent marks margin below the prior year "
                 "· click a bar to filter",
        tooltip=tip(f"{f('segment')}", f"Gross margin {f('Calc_gm_txt')} ({f('Calc_gm_vs')})",
                    f"Prior year {f('Calc_gm_py_txt')} · revenue {f('Calc_revenue_txt')}"),
        label=bar_label("Calc_gm_txt"), palette=palette_xml("Calc_flag_gm", True),
        filters=COMPARED + keep("tier", [f"Top {P.TOP_N}"]),
        sort=f"<sort class='computed' column='{ref('segment')}' direction='DESC' using='{ref('Calc_gm_cur')}' />",
        slices=slices("comp", "tier"), axis_hide=hide_axis("cols", "Calc_gm_cur"), mark_style=MARK_BAR))
    out.append(sheet(
        CHARTS[2],
        used=["category", "comp", "Calc_share_cur", "Calc_is_cost", "Calc_flag_cost", "Calc_share_txt",
              "Calc_share_py_txt", "Calc_cost_txt"],
        mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_cost')}' /><text column='{ref('Calc_share_txt')}' />"
                   f"<tooltip column='{ref('Calc_share_py_txt')}' /><tooltip column='{ref('Calc_cost_txt')}' />"),
        rows=ref("category"), cols=ref("Calc_share_cur"), title="Costs as a share of revenue",
        subtitle="Per revenue dollar; the accent marks COGS, OpEx or D&A taking a bigger share than PY",
        tooltip=tip(f"{f('category')}", f"{f('Calc_share_txt')} of revenue · prior year {f('Calc_share_py_txt')}",
                    f"{f('Calc_cost_txt')} in the current 12 months"),
        label=bar_label("Calc_share_txt"), palette=palette_xml("Calc_flag_cost", True),
        filters=COMPARED + at_least("Calc_is_cost", 1, 1),
        sort=f"<sort class='computed' column='{ref('category')}' direction='DESC' using='{ref('Calc_share_cur')}' />",
        slices=slices("comp", "Calc_is_cost"), axis_hide=hide_axis("cols", "Calc_share_cur"), mark_style=MARK_BAR))
    out.append(K.status_sheet(STATUS, "Calc_status_txt"))
    return "".join(out)


def dashboard() -> str:
    iw = W - 2 * OUTER
    kw = (iw - 3 * OUTER) // 4
    y_head, h_head = OUTER, 52
    y_kpi, h_kpi = y_head + h_head + OUTER, 164
    y_main, h_main = y_kpi + h_kpi + OUTER, 264
    y_low = y_main + h_main + OUTER
    h_low = H - OUTER - y_low
    w_left = 640
    zones = [
        f'<zone {zone_box(OUTER, y_head, 640, h_head)} id="2" type-v2="text">'
        + formatted(lines(run("Profit &amp; Margin · P&amp;L by Month and Segment", INK, "Tableau Bold", 20),
                          run("Where margin is made or lost against the prior year · Click a month or a segment "
                              "to filter · USD", MUTED, "Tableau Book", 9))) + PLAIN + "</zone>",
        f'<zone {zone_box(OUTER + 660, y_head + 6, iw - 660, 24)} id="3" type-v2="text">'
        + formatted(run("■ ", ACCENT, "Tableau Book", 11, 2),
                    run("Worse than prior year (margin down, cost share up)     ", INK, "Tableau Book", 9, 2),
                    run("■ ", LIGHT, "Tableau Book", 11, 2), run("Other", INK, "Tableau Book", 9, 2))
        + PLAIN + "</zone>",
        status_zone(OUTER + 660, y_head + 30, iw - 660, STATUS),
    ]
    for i, name in enumerate(KPI_SHEETS):
        zones.append(kpi_card(OUTER + i * (kw + OUTER), y_kpi, kw, h_kpi, (11 + i, 4 + i, 15 + i), name, SPARKS[i]))
    zones += [
        f'<zone {zone_box(OUTER, y_main, iw, h_main)} id="8" name="{CHARTS[0]}" show-title="true">{CARD_STYLE}</zone>',
        f'<zone {zone_box(OUTER, y_low, w_left, h_low)} id="9" name="{CHARTS[1]}" show-title="true">{CARD_STYLE}</zone>',
        f'<zone {zone_box(OUTER + w_left + OUTER, y_low, iw - w_left - OUTER, h_low)} id="10" '
        f'name="{CHARTS[2]}" show-title="true">{CARD_STYLE}</zone>',
    ]
    return (f"    <dashboard name='{esc(DASH)}'>\n      <style><style-rule element='table'>"
            f"<format attr='background-color' value='{CANVAS}' /></style-rule></style>\n"
            f"      <size maxheight='{H}' maxwidth='{W}' minheight='{H}' minwidth='{W}' sizing-mode='fixed' />\n"
            f'      <zones><zone h="{U}" id="1" type-v2="layout-basic" w="{U}" x="0" y="0">'
            + "".join(zones) + "</zone></zones>\n    </dashboard>\n")


def action(n: int, src: str, fld: str) -> str:
    """Filter action from `src` on `fld` to the other two charts; the KPI cards and the source are never filtered."""
    cap = f"Filter from {src}"
    exclude = ",".join([src, *KPI_SHEETS, STATUS, *SPARKS])
    dash = esc(DASH).replace(" ", "%20")
    expr = f"tsl:{dash}?%5B{DS}%5D.%5B{fld}%5D~s0=&lt;[{fld}]~na&gt;"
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
    """Month column -> segments + cost shares (Prior rows carry their Current month, so both sides stay);
    segment bar -> months + cost shares. The KPI cards never filter."""
    return action(1, CHARTS[0], "month_label") + action(2, CHARTS[1], "segment")


def windows() -> str:
    cards = ("<cards><edge name='left'><strip size='160'><card type='pages' /><card type='filters' />"
             "<card type='marks' /></strip></edge></cards>")
    hidden = "".join(f"<window class='worksheet' hidden='true' name='{esc(n)}'>{cards}</window>"
                     for n in [*KPI_SHEETS, STATUS, *SPARKS, *CHARTS])
    views = "".join(f"<viewpoint name='{esc(n)}'><zoom type='entire-view' /></viewpoint>" for n in [*SHEETS, *SPARKS])
    return (f"  <windows source-height='30'>\n    {hidden}\n"
            f"    <window class='dashboard' maximized='true' name='{esc(DASH)}'>\n"
            f"      <viewpoints>{views}</viewpoints>\n      <active id='-1' />\n"
            "      <simple-id uuid='{5B7D9E2A-6C41-4F8B-9D3E-2A6F8C1B7E54}' />\n    </window>\n  </windows>\n")


def datasource() -> str:
    cols = "".join(f"<column datatype='{dt}' name='{n}' ordinal='{i}' />" for i, (n, dt) in enumerate(CSV_COLUMNS))
    all_cols = "".join(column_xml(n) for n in [*BASE, *CALCS])
    instances = "".join(f"      {instance_xml(k)}\n" for k in PALETTES)
    pal = "".join(palette_xml(k, False) for k in PALETTES)
    return (
        f"    <datasource caption='{DS_CAPTION}' inline='true' name='{DS}' version='18.1'>\n"
        "      <connection class='federated'>\n        <named-connections>\n"
        f"          <named-connection caption='{DS_CAPTION}' name='textscan.pnl'>\n"
        f"            <connection class='textscan' directory='.' filename='{DS_CAPTION}.csv' password='' server='' />\n"
        "          </named-connection>\n        </named-connections>\n"
        f"        <relation connection='textscan.pnl' name='{DS_CAPTION}.csv' table='[{DS_CAPTION}#csv]' type='table'>\n"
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
    sample = ROOT / "examples" / "pnl_margin" / "input" / "pnl_lines.csv"
    work = ROOT / "work" / "recipe_data"  # the workbook reads the CSV plus the derived P&L columns
    derive.enrich(sample, work / sample.name, "pnl", CONTRACT)
    result = twb_validate.validate(OUT, csv_dir=work)
    print(f"wrote {OUT.relative_to(ROOT)}: {twb_validate.summary(result)}")
    if not result["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
