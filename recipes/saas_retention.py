"""Generate templates/saas_retention.twb: the subscription retention dashboard (is recurring revenue growing, and
who is taking it away).

Layout (1280x860, F-pattern, one accent): header; four KPI cards (Ending MRR and Net new MRR vs last month, net
revenue retention with GRR, logo churn of the latest month); MRR by month for the 12-month window labelled with the
month's net new MRR; then net revenue retention by segment and the ten customers with the largest net MRR loss.

Every per-row rule (customer-month grain, gaps as 0, movements, the added churn rows, the NRR cohort, logo counts,
net lost MRR and its rank) is computed in Python (src/tdb/saas.py via src/tdb/derive.py) and written into the job's
CSV copy. The workbook only sums, divides two sums, filters on plain columns and compares aggregates, so the accent
follows the filter actions: click a segment and its months are re-coloured by that segment's own net new MRR.
XML idioms come from recipes/pnl_margin.py and templates/finance_close.twb; shared helpers in src/tdb/twb_kit.py.

    .venv/bin/python recipes/saas_retention.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tdb import derive, fmt, twb_validate  # noqa: E402
from tdb import saas as S  # noqa: E402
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

OUT = ROOT / "templates" / "saas_retention.twb"
CONTRACT = yaml.safe_load((ROOT / "datasets" / "mrr_by_customer.yaml").read_text(encoding="utf-8"))
DS, DS_CAPTION = "federated.saas", "mrr_by_customer"
DASH = "Subscription retention dashboard"

_INT = ("month_order", "months_back", "movement_order", "in_window", "is_latest", "logo_start", "logo_churned",
        "lost_rank")
_DATE = ("month",)
_REAL = ("mrr", "prev_mrr", "new_mrr", "reactivation_mrr", "expansion_mrr", "contraction_mrr", "churn_mrr",
         "net_new_mrr", "nrr_base", "nrr_end", "grr_end", "lost_mrr")
_NAMES = [CONTRACT["roles"][r] for r in derive.SAAS_RAW_ROLES] + derive.SAAS_DERIVED
# the 31 interface columns in order: 5 contract columns, then the derived ones (src/tdb/derive.py, subscriptions)
CSV_COLUMNS = [(n, "date" if n in _DATE else "real" if n in _REAL else "integer" if n in _INT else "string")
               for n in _NAMES]
assert [c for c, _ in CSV_COLUMNS][:5] == ["customer_id", "customer_name", "segment", "month", "mrr"]
USD = 'c"$"#,##0'
PCT = "p0.0%"
STYLE = {k: str(v.get("delta") or "") for k, v in CONTRACT["metrics"].items()}  # growth | change, as in the app
DIRECTION = {k: str(v.get("direction") or "") for k, v in CONTRACT["metrics"].items()}  # higher | lower is better
VS = str(CONTRACT["metrics"]["ending_mrr"]["period"])  # "vs last month"
_MEASURES = {"in_window", "is_latest", "logo_start", "logo_churned"}
_CAPTIONS = {"mrr": "MRR", "prev_mrr": "MRR, month before", "net_new_mrr": "Net new MRR", "nrr_base": "NRR base MRR",
             "nrr_end": "NRR cohort MRR now", "grr_end": "GRR cohort MRR now", "lost_mrr": "Net MRR lost",
             "customer_name": "Customer", "customer_id": "Customer ID", "month_label": "Month"}

# base columns: name -> (datatype, role, type, caption, default-format)
BASE: dict[str, tuple[str, str, str, str, str]] = {}
for _name, _dt in CSV_COLUMNS:
    _measure = _dt == "real" or _name in _MEASURES
    BASE[_name] = (_dt, "measure" if _measure else "dimension",
                   "quantitative" if _measure else "ordinal" if _dt == "date" else "nominal",
                   _CAPTIONS.get(_name, _name.replace("_", " ").capitalize()), USD if _dt == "real" else "")

K = Kit(DS, DS_CAPTION, BASE)
CALCS = K.calcs
calc, inst, ref, field = K.calc, K.inst, K.ref, K.field
column_xml, instance_xml, palette_xml = K.column_xml, K.instance_xml, K.palette_xml
sheet, kpi_sheet, bar_label = K.sheet, K.kpi_sheet, K.bar_label
hide_axis = K.hide_axis


def month_sum(col: str, back: int) -> str:
    return f"ZN(SUM(IF [months_back] = {back} THEN [{col}] END))"


def pct_txt(e: str) -> str:
    return f'IF ISNULL({e}) THEN "n/a" ELSE ' + fmt.tableau_pct(e) + " END"


def ratio(num: str, den: str) -> str:
    return f"IF SUM([{den}]) = 0 THEN NULL ELSE SUM([{num}]) / SUM([{den}]) END"


calc("Number of Records", "Customer-months", "integer", "measure", "quantitative", "1")
calc("Calc_end_cur", "Ending MRR, latest month", "real", "measure", "quantitative", month_sum("mrr", 0), USD)
calc("Calc_end_prev", "Ending MRR, month before", "real", "measure", "quantitative", month_sum("mrr", 1), USD)
calc("Calc_new_cur", "Net new MRR, latest month", "real", "measure", "quantitative", month_sum("net_new_mrr", 0), USD)
calc("Calc_new_prev", "Net new MRR, month before", "real", "measure", "quantitative", month_sum("net_new_mrr", 1),
     USD)
calc("Calc_nrr", "Net revenue retention", "real", "measure", "quantitative", ratio("nrr_end", "nrr_base"), PCT)
calc("Calc_grr", "Gross revenue retention", "real", "measure", "quantitative", ratio("grr_end", "nrr_base"), PCT)
calc("Calc_churn", "Logo churn", "real", "measure", "quantitative", ratio("logo_churned", "logo_start"), PCT)
calc("Calc_mrr", "MRR", "real", "measure", "quantitative", "SUM([mrr])", USD)
calc("Calc_net_new", "Net new MRR", "real", "measure", "quantitative", "SUM([net_new_mrr])", USD)
calc("Calc_lost", "Net MRR lost (12 months)", "real", "measure", "quantitative", "MAX([lost_mrr])", USD)
# KPI sparklines on the two monthly cards only (NRR and logo churn are 12-month cohort ratios, not a monthly
# series): MRR and net new MRR per month of the 12-month window, shifted to their own minimum (Kit.spark_calc)
calc("Calc_one", "Trend (series)", "string", "dimension", "nominal", '"Trend"')
SPARK_VALUES = ["Calc_mrr", "Calc_net_new"]
for _v in SPARK_VALUES:
    K.spark_calc(f"Calc_spark_{_v[5:]}", f"Sparkline {_v[5:]} (shifted)", f"[{_v}]")
calc("Calc_month_order", "Month order", "integer", "measure", "quantitative", "MIN([month_order])")
calc("Calc_in_window", "In the 12-month window", "integer", "measure", "quantitative", "MAX([in_window])")
calc("Calc_end_txt", "Ending MRR (text)", "string", "measure", "nominal", fmt.tableau_money("[Calc_end_cur]"))
calc("Calc_new_txt", "Net new MRR (text)", "string", "measure", "nominal", fmt.tableau_smoney("[Calc_new_cur]"))
calc("Calc_nrr_txt", "NRR (text)", "string", "measure", "nominal", pct_txt("[Calc_nrr]"))
calc("Calc_grr_txt", "GRR (text)", "string", "measure", "nominal", pct_txt("[Calc_grr]"))
calc("Calc_churn_txt", "Logo churn (text)", "string", "measure", "nominal", pct_txt("[Calc_churn]"))
calc("Calc_mrr_txt", "MRR (text)", "string", "measure", "nominal", fmt.tableau_money("[Calc_mrr]"))
calc("Calc_net_new_txt", "Net new MRR in the view (text)", "string", "measure", "nominal",
     fmt.tableau_smoney("[Calc_net_new]"))
# month-chart label split by sign: a net-loss month keeps its accent in the label even when a filter (one churned
# customer) shrinks its column to zero height
calc("Calc_net_gain_txt", "Net new MRR gain label (text)", "string", "measure", "nominal",
     'IF [Calc_net_new] >= 0 THEN [Calc_net_new_txt] END')
calc("Calc_net_loss_txt", "Net new MRR loss label (text)", "string", "measure", "nominal",
     'IF [Calc_net_new] < 0 THEN [Calc_net_new_txt] END')
calc("Calc_lost_txt", "Net MRR lost (text)", "string", "measure", "nominal", fmt.tableau_money("[Calc_lost]"))
calc("Calc_moves_txt", "MRR movements (text)", "string", "measure", "nominal",
     '"New " + (' + fmt.tableau_smoney("SUM([new_mrr]) + SUM([reactivation_mrr])") + ') + " · expansion " + ('
     + fmt.tableau_smoney("SUM([expansion_mrr])") + ') + " · contraction " + ('
     + fmt.tableau_smoney("SUM([contraction_mrr])") + ') + " · churn " + (' + fmt.tableau_smoney("SUM([churn_mrr])")
     + ")")
calc("Calc_end_vs", "Ending MRR vs last month (text)", "string", "measure", "nominal",
     "IF MAX([months_back]) >= 1 AND [Calc_end_prev] <> 0 THEN "
     + fmt.tableau_vs_prior("[Calc_end_cur]", "[Calc_end_prev]", STYLE["ending_mrr"], VS, DIRECTION["ending_mrr"]) + f' ELSE "n/a {VS}" END')
calc("Calc_new_vs", "Net new MRR vs last month (text)", "string", "measure", "nominal",
     "IF MAX([months_back]) >= 2 THEN "
     + fmt.tableau_vs_prior("[Calc_new_cur]", "[Calc_new_prev]", STYLE["net_new_mrr"], VS, DIRECTION["net_new_mrr"]) + f' ELSE "n/a {VS}" END')
calc("Calc_nrr_ctx", "NRR context (text)", "string", "measure", "nominal",
     '"GRR " + [Calc_grr_txt] + " · " + MIN([nrr_note])')
calc("Calc_churn_ctx", "Logo churn context (text)", "string", "measure", "nominal",
     'STR(INT(SUM([logo_churned]))) + " of " + STR(INT(SUM([logo_start]))) + " customers in " '
     "+ MIN(IF [months_back] = 0 THEN [month_label] END)")
calc("Calc_window_txt", "Window (text)", "string", "measure", "nominal", "MIN([window_label])")
calc("Calc_segment_txt", "Segment (text)", "string", "measure", "nominal", "MIN([segment])")
calc("Calc_kind_txt", "Lost how (text)", "string", "measure", "nominal", "MIN([lost_kind])")
calc("Calc_now_txt", "MRR now (text)", "string", "measure", "nominal",
     fmt.tableau_money("ZN(SUM(IF [months_back] = 0 THEN [mrr] END))"))
# colour flags: aggregate measure calcs (usr: instance), so they follow the filter actions
calc("Calc_flag_month", "Net MRR loss flag", "string", "measure", "nominal",
     'IF [Calc_net_new] < 0 THEN "Net loss" ELSE "Other" END')
calc("Calc_flag_nrr", "NRR below 100% flag", "string", "measure", "nominal",
     'IF [Calc_nrr] < 1 THEN "Below 100%" ELSE "Other" END')
calc("Calc_flag_lost", "Churned or contracted flag", "string", "measure", "nominal",
     'IF MIN([lost_kind]) = "Churned" THEN "Churned" ELSE "Contracted" END')

calc("Calc_status_txt", "Period shown (text)", "string", "measure", "nominal",
     '"Window " + [Calc_window_txt] + " · click a bar again to clear"')

INST_BASE = K.inst_base = {
    "month": ("month_label", "None", "none:month_label:nk", "nominal"),
    "month_c": ("month", "Month-Trunc", "tmn:month:qk", "quantitative"),
    "segment": ("segment", "None", "none:segment:nk", "nominal"),
    "customer": ("customer_name", "None", "none:customer_name:nk", "nominal"),
    "tier": ("lost_tier", "None", "none:lost_tier:nk", "nominal"),
}
PALETTES = K.palettes = {
    "Calc_flag_month": [("Net loss", ACCENT), ("Other", LIGHT)],
    "Calc_flag_nrr": [("Below 100%", ACCENT), ("Other", LIGHT)],
    "Calc_flag_lost": [("Churned", ACCENT), ("Contracted", LIGHT)],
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


KPI_SHEETS = ["KPI ending MRR", "KPI net new MRR", "KPI NRR", "KPI logo churn"]
CHARTS = ["MRR by month", "Net revenue retention by segment", "Customers with the largest MRR loss"]
SPARKS = [f"{k} trend" for k in KPI_SHEETS[:2]]  # "KPI ..." names: the validator keeps them out of filter actions
STATUS = "KPI period shown"  # header text sheet; the "KPI" prefix keeps it out of every filter action
SHEETS = [*KPI_SHEETS, STATUS, *CHARTS]
IN_WINDOW = at_least("Calc_in_window", 1, 1)


def worksheets() -> str:
    out = [
        kpi_sheet(KPI_SHEETS[0], "Calc_end_txt", "Ending MRR", [field("Calc_end_vs")], ["Calc_end_vs"]),
        kpi_sheet(KPI_SHEETS[1], "Calc_new_txt", "Net new MRR", [field("Calc_new_vs")], ["Calc_new_vs"]),
        kpi_sheet(KPI_SHEETS[2], "Calc_nrr_txt", "Net revenue retention", [field("Calc_nrr_ctx")], ["Calc_nrr_ctx"]),
        kpi_sheet(KPI_SHEETS[3], "Calc_churn_txt", "Logo churn", [field("Calc_churn_ctx")], ["Calc_churn_ctx"]),
    ]
    for spark, value, text, what in zip(SPARKS, SPARK_VALUES, ["Calc_mrr_txt", "Calc_net_new_txt"],
                                        ["MRR at month end", "net new MRR"], strict=True):
        stip = tip(f"{f('month_c')}", f"{f(text)} {what}")
        out.append(K.spark_sheet(spark, month="month_c", plot=f"Calc_spark_{value[5:]}", value=text,
                                 color_flag="Calc_one", used=["Calc_in_window"], filters=IN_WINDOW, tip=stip))
    out.append(sheet(
        CHARTS[0],
        used=["month", "Calc_mrr", "Calc_month_order", "Calc_in_window", "Calc_flag_month", "Calc_net_new_txt",
              "Calc_net_gain_txt", "Calc_net_loss_txt", "Calc_mrr_txt", "Calc_moves_txt"],
        mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_month')}' /><text column='{ref('Calc_net_gain_txt')}' />"
                   f"<text column='{ref('Calc_net_loss_txt')}' /><tooltip column='{ref('Calc_net_new_txt')}' />"
                   f"<tooltip column='{ref('Calc_mrr_txt')}' /><tooltip column='{ref('Calc_moves_txt')}' />"),
        rows=ref("Calc_mrr"), cols=ref("month"), title="MRR by month",
        subtitle="Columns are MRR at month end, labels the net new MRR; the accent marks months that lost more "
                 "than they won",
        tooltip=tip(f"{f('month')}", f"MRR {f('Calc_mrr_txt')} · net new {f('Calc_net_new_txt')}",
                    f"{f('Calc_moves_txt')}"),
        label=("<customized-label>" + formatted(run(field("Calc_net_gain_txt"), INK, "Tableau Book", 9),
                                                run(field("Calc_net_loss_txt"), ACCENT, "Tableau Semibold", 9))
               + "</customized-label>"),
        palette=palette_xml("Calc_flag_month", True),
        filters=IN_WINDOW,
        sort=f"<sort class='computed' column='{ref('month')}' direction='ASC' using='{ref('Calc_month_order')}' />",
        slices=slices("Calc_in_window"), axis_hide=hide_axis("rows", "Calc_mrr"), mark_style=MARK_BAR))
    out.append(sheet(
        CHARTS[1],
        used=["segment", "Calc_nrr", "Calc_flag_nrr", "Calc_nrr_txt", "Calc_grr_txt"],
        mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_nrr')}' /><text column='{ref('Calc_nrr_txt')}' />"
                   f"<tooltip column='{ref('Calc_grr_txt')}' />"),
        rows=ref("segment"), cols=ref("Calc_nrr"), title="Net revenue retention by segment",
        subtitle="MRR now from the customers paying 12 months ago vs their MRR then; the accent marks segments "
                 "below 100% · click a bar to filter",
        tooltip=tip(f"{f('segment')}", f"NRR {f('Calc_nrr_txt')} · GRR {f('Calc_grr_txt')}",
                    "GRR counts only losses; NRR adds the expansion of the same customers"),
        label=bar_label("Calc_nrr_txt"), palette=palette_xml("Calc_flag_nrr", True),
        sort=f"<sort class='computed' column='{ref('segment')}' direction='DESC' using='{ref('Calc_nrr')}' />",
        axis_hide=hide_axis("cols", "Calc_nrr"), mark_style=MARK_BAR))
    out.append(sheet(
        CHARTS[2],
        used=["customer", "tier", "Calc_lost", "Calc_flag_lost", "Calc_lost_txt", "Calc_segment_txt",
              "Calc_kind_txt", "Calc_now_txt"],
        mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_lost')}' /><text column='{ref('Calc_lost_txt')}' />"
                   f"<tooltip column='{ref('Calc_segment_txt')}' /><tooltip column='{ref('Calc_kind_txt')}' />"
                   f"<tooltip column='{ref('Calc_now_txt')}' />"),
        rows=ref("customer"), cols=ref("Calc_lost"), title="Customers with the largest MRR loss",
        subtitle=f"The {S.TOP_N} largest net losses in 12 months across all segments (a segment may show none); "
                 "the accent marks customers who left, grey those who downgraded · click a bar to filter",
        tooltip=tip(f"{f('customer')}", f"{f('Calc_lost_txt')} lost · {f('Calc_kind_txt')}",
                    f"{f('Calc_segment_txt')} · MRR now {f('Calc_now_txt')}"),
        label=bar_label("Calc_lost_txt"), palette=palette_xml("Calc_flag_lost", True),
        filters=keep("tier", [f"Top {S.TOP_N}"]),
        sort=f"<sort class='computed' column='{ref('customer')}' direction='DESC' using='{ref('Calc_lost')}' />",
        slices=slices("tier"), axis_hide=hide_axis("cols", "Calc_lost"), mark_style=MARK_BAR))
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
    w_left = 560
    zones = [
        f'<zone {zone_box(OUTER, y_head, 640, h_head)} id="2" type-v2="text">'
        + formatted(lines(run("Subscription Retention · MRR by Customer and Month", INK, "Tableau Bold", 20),
                          run("Is recurring revenue growing, and who is taking it away · Click a segment or a "
                              "customer to filter · USD", MUTED, "Tableau Book", 9))) + PLAIN + "</zone>",
        f'<zone {zone_box(OUTER + 660, y_head + 6, iw - 660, 24)} id="3" type-v2="text">'
        + formatted(run("■ ", ACCENT, "Tableau Book", 11, 2),
                    run("Needs action (net MRR loss, NRR below 100%, customer left)     ", INK, "Tableau Book", 9, 2),
                    run("■ ", LIGHT, "Tableau Book", 11, 2), run("Other", INK, "Tableau Book", 9, 2))
        + PLAIN + "</zone>",
        status_zone(OUTER + 660, y_head + 30, iw - 660, STATUS),
    ]
    for i, name in enumerate(KPI_SHEETS):
        x = OUTER + i * (kw + OUTER)
        if i < len(SPARKS):
            zones.append(kpi_card(x, y_kpi, kw, h_kpi, (11 + i, 4 + i, 15 + i), name, SPARKS[i]))
        else:  # cohort ratios: a plain card of the same height
            zones.append(f'<zone {zone_box(x, y_kpi, kw, h_kpi)} id="{4 + i}" '
                         f'name="{esc(name)}" show-title="false">{CARD_STYLE}</zone>')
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


def action(n: int, src: str, fld: str, also_exclude: tuple[str, ...] = ()) -> str:
    """Filter action from `src` on `fld`; the KPI cards, the source and `also_exclude` are never filtered."""
    cap = f"Filter from {src}"
    exclude = ",".join([src, *KPI_SHEETS, STATUS, *SPARKS, *also_exclude])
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
    """Segment bar -> months + customers; customer bar -> months only (that customer's MRR history). Nothing filters
    the retention chart from a customer (a one-customer NRR is not a segment figure), and the KPI cards never filter.
    The months are not a source: NRR and the 12-month losses are window figures, not monthly ones."""
    return action(1, CHARTS[1], "segment") + action(2, CHARTS[2], "customer_name", (CHARTS[1],))


def windows() -> str:
    cards = ("<cards><edge name='left'><strip size='160'><card type='pages' /><card type='filters' />"
             "<card type='marks' /></strip></edge></cards>")
    hidden = "".join(f"<window class='worksheet' hidden='true' name='{esc(n)}'>{cards}</window>"
                     for n in [*KPI_SHEETS, STATUS, *SPARKS, *CHARTS])
    views = "".join(f"<viewpoint name='{esc(n)}'><zoom type='entire-view' /></viewpoint>" for n in [*SHEETS, *SPARKS])
    return (f"  <windows source-height='30'>\n    {hidden}\n"
            f"    <window class='dashboard' maximized='true' name='{esc(DASH)}'>\n"
            f"      <viewpoints>{views}</viewpoints>\n      <active id='-1' />\n"
            "      <simple-id uuid='{8C2E4A71-3B9D-4E6F-A1C5-7D2B9E4F6A83}' />\n    </window>\n  </windows>\n")


def datasource() -> str:
    cols = "".join(f"<column datatype='{dt}' name='{n}' ordinal='{i}' />" for i, (n, dt) in enumerate(CSV_COLUMNS))
    all_cols = "".join(column_xml(n) for n in [*BASE, *CALCS])
    instances = "".join(f"      {instance_xml(k)}\n" for k in PALETTES)
    pal = "".join(palette_xml(k, False) for k in PALETTES)
    return (
        f"    <datasource caption='{DS_CAPTION}' inline='true' name='{DS}' version='18.1'>\n"
        "      <connection class='federated'>\n        <named-connections>\n"
        f"          <named-connection caption='{DS_CAPTION}' name='textscan.saas'>\n"
        f"            <connection class='textscan' directory='.' filename='{DS_CAPTION}.csv' password='' server='' />\n"
        "          </named-connection>\n        </named-connections>\n"
        f"        <relation connection='textscan.saas' name='{DS_CAPTION}.csv' table='[{DS_CAPTION}#csv]' type='table'>\n"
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
    sample = ROOT / "examples" / "saas_retention" / "input" / "mrr_by_customer.csv"
    work = ROOT / "work" / "recipe_data"  # the workbook reads the customer-month table derive.py writes
    derive.enrich(sample, work / sample.name, "subscriptions", CONTRACT)
    result = twb_validate.validate(OUT, csv_dir=work)
    print(f"wrote {OUT.relative_to(ROOT)}: {twb_validate.summary(result)}")
    if not result["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
