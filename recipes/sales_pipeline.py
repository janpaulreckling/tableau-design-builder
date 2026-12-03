"""Generate templates/sales_pipeline.twb: the sales pipeline dashboard (how much is in play, will it close, and
which deals have slipped).

Layout (1280x860, F-pattern, one accent): header; four KPI cards (open pipeline with its coverage of recent bookings,
weighted pipeline, win rate and bookings of the last 90 days vs the 90 days before, the last two with a 12-month
sparkline); open pipeline by expected close month with Past due first; then open pipeline by stage along the funnel
and the ten largest open deals.

Every per-row rule (status from the stage, win probability, weighted amount, past due, the close-month bucket, the
90-day windows, the sparkline months, the deal rank) is computed in Python (src/tdb/pipeline.py via
src/tdb/derive.py) and written into the job's CSV copy. The workbook only sums, divides two sums, filters on plain
columns and compares aggregates, so the accent follows the filter actions: click a stage and its close months show
how much of that stage has slipped. XML idioms come from recipes/saas_retention.py and templates/finance_close.twb;
shared helpers in src/tdb/twb_kit.py.

    .venv/bin/python recipes/sales_pipeline.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tdb import derive, fmt, twb_validate  # noqa: E402
from tdb import pipeline as P  # noqa: E402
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
    tooltip,
    zone_box,
)

OUT = ROOT / "templates" / "sales_pipeline.twb"
CONTRACT = yaml.safe_load((ROOT / "datasets" / "pipeline_opps.yaml").read_text(encoding="utf-8"))
DS, DS_CAPTION = "federated.pipe", "pipeline_opps"
DASH = "Sales pipeline dashboard"

_INT = ("stage_order", "is_open", "is_won", "is_lost", "is_closed", "is_past_due", "close_order", "closed_back",
        "in_spark", "deal_rank")
_DATE = ("close_date", "created_date", "as_of", "spark_month")
_REAL = ("amount", "probability", "prob", "open_amt", "weighted_amt", "won_amt", "past_due_amt")
# the 35 interface columns in order: 10 contract columns, then the derived ones (src/tdb/derive.py, pipeline)
_RAW = {"deal": "opportunity_name", "customer": "account_name", "probability": "probability",
        "created": "created_date", "owner": "owner", "segment": "segment"}
_NAMES = [CONTRACT["roles"].get(r) or _RAW.get(r, r) for r in derive.PIPE_RAW_ROLES] + derive.PIPE_DERIVED
CSV_COLUMNS = [(n, "date" if n in _DATE else "real" if n in _REAL else "integer" if n in _INT else "string")
               for n in _NAMES]
assert [c for c, _ in CSV_COLUMNS][:10] == ["opportunity_id", "opportunity_name", "account_name", "owner", "segment",
                                            "stage", "amount", "probability", "close_date", "created_date"]
USD = 'c"$"#,##0'
PCT = "p0.0%"
STYLE = {k: str(v.get("delta") or "") for k, v in CONTRACT["metrics"].items()}  # bps | growth, as in the app
DIRECTION = {k: str(v.get("direction") or "") for k, v in CONTRACT["metrics"].items()}  # higher | lower is better
VS = str(CONTRACT["metrics"]["win_rate"]["period"])  # "vs prior 90 days"
DAYS = P.WINDOW_DAYS
_MEASURES = {"is_open", "is_won", "is_lost", "is_closed", "is_past_due", "in_spark"}
_CAPTIONS = {"amount": "Amount", "prob": "Win probability", "open_amt": "Open amount", "weighted_amt": "Weighted amount",
             "won_amt": "Won amount", "past_due_amt": "Past-due amount", "stage_norm": "Stage",
             "close_label": "Expected close", "deal_label": "Deal", "owner_norm": "Owner", "segment_norm": "Segment",
             "opportunity_id": "Opportunity ID", "opportunity_name": "Opportunity", "account_name": "Account"}

# base columns: name -> (datatype, role, type, caption, default-format)
BASE: dict[str, tuple[str, str, str, str, str]] = {}
for _name, _dt in CSV_COLUMNS:
    _measure = _dt == "real" or _name in _MEASURES
    BASE[_name] = (_dt, "measure" if _measure else "dimension",
                   "quantitative" if _measure else "ordinal" if _dt == "date" else "nominal",
                   _CAPTIONS.get(_name, _name.replace("_", " ").capitalize()),
                   ("p0%" if _name in ("prob", "probability") else USD) if _dt == "real" else "")

K = Kit(DS, DS_CAPTION, BASE)
CALCS = K.calcs
calc, inst, ref, field = K.calc, K.inst, K.ref, K.field
column_xml, instance_xml, palette_xml = K.column_xml, K.instance_xml, K.palette_xml
sheet, kpi_sheet, bar_label = K.sheet, K.kpi_sheet, K.bar_label
hide_axis = K.hide_axis


def back_sum(col: str, back: int) -> str:
    return f"ZN(SUM(IF [closed_back] = {back} THEN [{col}] END))"


def pct_txt(e: str) -> str:
    return f'IF ISNULL({e}) THEN "n/a" ELSE ' + fmt.tableau_pct(e) + " END"


def deals_txt(n: str) -> str:
    return f'STR(INT({n})) + IF {n} = 1 THEN " deal" ELSE " deals" END'


calc("Number of Records", "Opportunities", "integer", "measure", "quantitative", "1")
calc("Calc_open", "Open pipeline", "real", "measure", "quantitative", "SUM([open_amt])", USD)
calc("Calc_weighted", "Weighted pipeline", "real", "measure", "quantitative", "SUM([weighted_amt])", USD)
calc("Calc_open_n", "Open deals", "integer", "measure", "quantitative", "SUM([is_open])")
calc("Calc_won_cur", "Won, last 90 days", "integer", "measure", "quantitative", back_sum("is_won", 0))
calc("Calc_closed_cur", "Closed, last 90 days", "integer", "measure", "quantitative", back_sum("is_closed", 0))
calc("Calc_won_prev", "Won, 90 days before", "integer", "measure", "quantitative", back_sum("is_won", 1))
calc("Calc_closed_prev", "Closed, 90 days before", "integer", "measure", "quantitative", back_sum("is_closed", 1))
calc("Calc_win_cur", "Win rate, last 90 days", "real", "measure", "quantitative",
     "IF [Calc_closed_cur] = 0 THEN NULL ELSE [Calc_won_cur] / [Calc_closed_cur] END", PCT)
calc("Calc_win_prev", "Win rate, 90 days before", "real", "measure", "quantitative",
     "IF [Calc_closed_prev] = 0 THEN NULL ELSE [Calc_won_prev] / [Calc_closed_prev] END", PCT)
calc("Calc_book_cur", "Bookings, last 90 days", "real", "measure", "quantitative", back_sum("won_amt", 0), USD)
calc("Calc_book_prev", "Bookings, 90 days before", "real", "measure", "quantitative", back_sum("won_amt", 1), USD)
# KPI sparklines on the two cards with a history (bookings and win rate per close month, the 12 full months before
# the as-of month); open and weighted pipeline are today's snapshot, not a monthly series
calc("Calc_one", "Trend (series)", "string", "dimension", "nominal", '"Trend"')
calc("Calc_book_m", "Bookings", "real", "measure", "quantitative", "SUM([won_amt])", USD)
calc("Calc_win_m", "Win rate", "real", "measure", "quantitative",
     "IF SUM([is_closed]) = 0 THEN NULL ELSE SUM([is_won]) / SUM([is_closed]) END", PCT)
SPARK_VALUES = ["Calc_win_m", "Calc_book_m"]
for _v in SPARK_VALUES:
    K.spark_calc(f"Calc_spark_{_v[5:]}", f"Sparkline {_v[5:]} (shifted)", f"[{_v}]")
calc("Calc_in_spark", "In the sparkline months", "integer", "measure", "quantitative", "MAX([in_spark])")
calc("Calc_close_order", "Close bucket order", "integer", "measure", "quantitative", "MIN([close_order])")
calc("Calc_stage_order", "Stage order", "integer", "measure", "quantitative", "MIN([stage_order])")
calc("Calc_open_txt", "Open pipeline (text)", "string", "measure", "nominal", fmt.tableau_money("[Calc_open]"))
calc("Calc_weighted_txt", "Weighted pipeline (text)", "string", "measure", "nominal",
     fmt.tableau_money("[Calc_weighted]"))
calc("Calc_win_txt", "Win rate (text)", "string", "measure", "nominal", pct_txt("[Calc_win_cur]"))
calc("Calc_book_txt", "Bookings (text)", "string", "measure", "nominal", fmt.tableau_money("[Calc_book_cur]"))
calc("Calc_win_m_txt", "Win rate in the month (text)", "string", "measure", "nominal", pct_txt("[Calc_win_m]"))
calc("Calc_book_m_txt", "Bookings in the month (text)", "string", "measure", "nominal",
     fmt.tableau_money("[Calc_book_m]"))
calc("Calc_open_ctx", "Open pipeline context (text)", "string", "measure", "nominal",
     deals_txt("[Calc_open_n]") + ' + " · " + IF [Calc_book_cur] > 0 THEN STR(ROUND([Calc_open] / [Calc_book_cur], 1))'
     f' + "x the bookings of the last {DAYS} days" ELSE "no bookings in the last {DAYS} days" END')
calc("Calc_weighted_ctx", "Weighted pipeline context (text)", "string", "measure", "nominal",
     'IF [Calc_open] = 0 THEN "no open pipeline" ELSE STR(ROUND([Calc_weighted] / [Calc_open] * 100, 0)) '
     '+ "% of open pipeline at win probability" END')
calc("Calc_win_vs", "Win rate vs prior 90 days (text)", "string", "measure", "nominal",
     "IF NOT ISNULL([Calc_win_cur]) AND NOT ISNULL([Calc_win_prev]) THEN "
     + fmt.tableau_vs_prior("[Calc_win_cur]", "[Calc_win_prev]", STYLE["win_rate"], VS, DIRECTION["win_rate"]) + f' ELSE "n/a {VS}" END')
calc("Calc_book_vs", "Bookings vs prior 90 days (text)", "string", "measure", "nominal",
     "IF [Calc_book_prev] > 0 THEN "
     + fmt.tableau_vs_prior("[Calc_book_cur]", "[Calc_book_prev]", STYLE["bookings"], VS, DIRECTION["bookings"]) + f' ELSE "n/a {VS}" END')
calc("Calc_deals_txt", "Open deals (text)", "string", "measure", "nominal", deals_txt("[Calc_open_n]"))
calc("Calc_bar_txt", "Open pipeline and deals (text)", "string", "measure", "nominal",
     '[Calc_open_txt] + " · " + [Calc_deals_txt]')
# header status line: the as-of date and what needs action, computed from the data (never filtered, like the cards)
calc("Calc_pd_n", "Past-due deals", "integer", "measure", "quantitative", "SUM([is_past_due])")
calc("Calc_asof_txt", "As-of date (text)", "string", "measure", "nominal",
     'DATENAME("month", MIN([as_of])) + " " + STR(DAY(MIN([as_of]))) + ", " + STR(YEAR(MIN([as_of])))')
calc("Calc_status_txt", "As-of date and past-due deals (text)", "string", "measure", "nominal",
     '"As of " + [Calc_asof_txt] + " · " + IF [Calc_pd_n] = 0 THEN "no past-due deals" ELSE STR(INT([Calc_pd_n])) '
     '+ IF [Calc_pd_n] = 1 THEN " past-due deal · " ELSE " past-due deals · " END + '
     + fmt.tableau_money("SUM([past_due_amt])") + " END")
calc("Calc_prob_txt", "Win probability (text)", "string", "measure", "nominal",
     "IF [Calc_open] = 0 THEN \"n/a\" ELSE " + fmt.tableau_pct("[Calc_weighted] / [Calc_open]") + " END")
calc("Calc_account_txt", "Account (text)", "string", "measure", "nominal", "MIN([account_name])")
calc("Calc_name_txt", "Opportunity (text)", "string", "measure", "nominal", "MIN([opportunity_name])")
calc("Calc_owner_txt", "Owner (text)", "string", "measure", "nominal", "MIN([owner_norm])")
calc("Calc_stage_txt", "Stage (text)", "string", "measure", "nominal", "MIN([stage_norm])")
calc("Calc_close_txt", "Expected close (text)", "string", "measure", "nominal", "STR(MIN([close_date]))")
calc("Calc_window_txt", "Window (text)", "string", "measure", "nominal", "MIN([window_label])")
# colour flags: aggregate measure calcs (usr: instance), so they follow the filter actions
calc("Calc_flag_due", "Past-due month flag", "string", "measure", "nominal",
     'IF MIN([close_order]) = 0 THEN "Past due" ELSE "Other" END')
calc("Calc_flag_slip", "Slipped deal flag", "string", "measure", "nominal",
     'IF MAX([is_past_due]) = 1 THEN "Past due" ELSE "On track" END')
calc("Calc_stage_bar", "Stage bar (series)", "string", "dimension", "nominal", '"Open pipeline"')

INST_BASE = K.inst_base = {
    "close": ("close_label", "None", "none:close_label:nk", "nominal"),
    "month_c": ("spark_month", "Month-Trunc", "tmn:spark_month:qk", "quantitative"),
    "stage": ("stage_norm", "None", "none:stage_norm:nk", "nominal"),
    "deal": ("deal_label", "None", "none:deal_label:nk", "nominal"),
    "tier": ("deal_tier", "None", "none:deal_tier:nk", "nominal"),
}
PALETTES = K.palettes = {
    "Calc_flag_due": [("Past due", ACCENT), ("Other", LIGHT)],
    "Calc_flag_slip": [("Past due", ACCENT), ("On track", LIGHT)],
    "Calc_stage_bar": [("Open pipeline", LIGHT)],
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


KPI_SHEETS = ["KPI open pipeline", "KPI weighted pipeline", "KPI win rate", "KPI bookings"]
CHARTS = ["Open pipeline by expected close", "Open pipeline by stage", "Largest open deals"]
SPARKS = [f"{k} trend" for k in KPI_SHEETS[2:]]  # "KPI ..." names: the validator keeps them out of filter actions
SPARK_CARDS = dict(zip(KPI_SHEETS[2:], SPARKS, strict=True))
STATUS = "KPI as-of and past due"  # header text sheet; the "KPI" prefix keeps it out of every filter action
SHEETS = [*KPI_SHEETS, STATUS, *CHARTS]
OPEN_ONLY = at_least("Calc_open_n", 1, 1000000)
IN_SPARK = at_least("Calc_in_spark", 1, 1)


def worksheets() -> str:
    out = [
        kpi_sheet(KPI_SHEETS[0], "Calc_open_txt", "Open pipeline · total portfolio", [field("Calc_open_ctx")],
                  ["Calc_open_ctx"]),
        kpi_sheet(KPI_SHEETS[1], "Calc_weighted_txt", "Weighted pipeline · total portfolio",
                  [field("Calc_weighted_ctx")], ["Calc_weighted_ctx"]),
        sheet(STATUS, used=["Calc_status_txt"], mark="Text", encodings=f"<text column='{ref('Calc_status_txt')}' />",
              label="<customized-label>" + formatted(run(field("Calc_status_txt"), INK, "Tableau Semibold", 9))
              + "</customized-label>", table_bg=CANVAS,
              mark_style="<format attr='mark-labels-show' value='true' /><format attr='mark-labels-cull' value='false' />"
                         "<format attr='mark-labels-mode' value='all' /><format attr='text-align' value='right' />"),
        kpi_sheet(KPI_SHEETS[2], "Calc_win_txt", f"Win rate · last {DAYS} days", [field("Calc_win_vs")],
                  ["Calc_win_vs"]),
        kpi_sheet(KPI_SHEETS[3], "Calc_book_txt", f"Bookings · last {DAYS} days", [field("Calc_book_vs")],
                  ["Calc_book_vs"]),
    ]
    for spark, value, text, what in zip(SPARKS, SPARK_VALUES, ["Calc_win_m_txt", "Calc_book_m_txt"],
                                        ["win rate of the deals closed", "booked"], strict=True):
        stip = tip(f"{f('month_c')}", f"{f(text)} {what}")
        out.append(K.spark_sheet(spark, month="month_c", plot=f"Calc_spark_{value[5:]}", value=text,
                                 color_flag="Calc_one", used=["Calc_in_spark"], filters=IN_SPARK, tip=stip))
    out.append(sheet(
        CHARTS[0],
        used=["close", "Calc_open", "Calc_open_n", "Calc_close_order", "Calc_flag_due", "Calc_bar_txt",
              "Calc_open_txt", "Calc_deals_txt", "Calc_weighted_txt", "Calc_prob_txt"],
        mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_due')}' /><text column='{ref('Calc_bar_txt')}' />"
                   f"<tooltip column='{ref('Calc_weighted_txt')}' /><tooltip column='{ref('Calc_prob_txt')}' />"),
        rows=ref("Calc_open"), cols=ref("close"), title="Open pipeline by expected close",
        subtitle="Open deals by the month they are expected to close; the accent marks deals whose close date has "
                 "passed but are still open · click a column to filter",
        tooltip=tip(f"{f('close')}", f"{f('Calc_open_txt')} open · {f('Calc_deals_txt')}",
                    f"{f('Calc_weighted_txt')} weighted ({f('Calc_prob_txt')} average win probability)"),
        label=bar_label("Calc_bar_txt", 9), palette=palette_xml("Calc_flag_due", True),
        filters=OPEN_ONLY,
        sort=f"<sort class='computed' column='{ref('close')}' direction='ASC' using='{ref('Calc_close_order')}' />",
        slices=slices("Calc_open_n"), axis_hide=hide_axis("rows", "Calc_open"), mark_style=MARK_BAR))
    out.append(sheet(
        CHARTS[1],
        used=["stage", "Calc_open", "Calc_open_n", "Calc_stage_order", "Calc_stage_bar", "Calc_bar_txt",
              "Calc_open_txt", "Calc_deals_txt", "Calc_weighted_txt", "Calc_prob_txt"],
        mark="Bar",
        encodings=(f"<color column='{ref('Calc_stage_bar')}' /><text column='{ref('Calc_bar_txt')}' />"
                   f"<tooltip column='{ref('Calc_weighted_txt')}' /><tooltip column='{ref('Calc_prob_txt')}' />"),
        rows=ref("stage"), cols=ref("Calc_open"), title="Open pipeline by stage",
        subtitle="Open amount and deal count along the funnel, earliest stage first · click a bar to filter",
        tooltip=tip(f"{f('stage')}", f"{f('Calc_open_txt')} open · {f('Calc_deals_txt')}",
                    f"{f('Calc_weighted_txt')} weighted ({f('Calc_prob_txt')} average win probability)"),
        label=bar_label("Calc_bar_txt"), palette=palette_xml("Calc_stage_bar", True),
        filters=OPEN_ONLY,
        sort=f"<sort class='computed' column='{ref('stage')}' direction='ASC' using='{ref('Calc_stage_order')}' />",
        slices=slices("Calc_open_n"), axis_hide=hide_axis("cols", "Calc_open"), mark_style=MARK_BAR))
    out.append(sheet(
        CHARTS[2],
        used=["deal", "tier", "Calc_open", "Calc_flag_slip", "Calc_open_txt", "Calc_name_txt", "Calc_account_txt",
              "Calc_owner_txt", "Calc_stage_txt", "Calc_close_txt", "Calc_prob_txt"],
        mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_slip')}' /><text column='{ref('Calc_open_txt')}' />"
                   f"<tooltip column='{ref('Calc_name_txt')}' /><tooltip column='{ref('Calc_account_txt')}' />"
                   f"<tooltip column='{ref('Calc_owner_txt')}' /><tooltip column='{ref('Calc_stage_txt')}' /><tooltip column='{ref('Calc_close_txt')}' />"
                   f"<tooltip column='{ref('Calc_prob_txt')}' />"),
        rows=ref("deal"), cols=ref("Calc_open"), title="Largest open deals",
        subtitle=f"The {P.TOP_N} largest open deals across all stages (a stage may show none); the accent marks "
                 "deals past their close date · click a bar to filter",
        tooltip=tip(f"{f('Calc_name_txt')}", f"{f('Calc_open_txt')} · {f('Calc_stage_txt')} · {f('Calc_prob_txt')} win "
                    "probability", f"{f('Calc_account_txt')} · {f('Calc_owner_txt')} · close {f('Calc_close_txt')}"),
        label=bar_label("Calc_open_txt"), palette=palette_xml("Calc_flag_slip", True),
        filters=keep("tier", [f"Top {P.TOP_N}"]),
        sort=f"<sort class='computed' column='{ref('deal')}' direction='DESC' using='{ref('Calc_open')}' />",
        slices=slices("tier"), axis_hide=hide_axis("cols", "Calc_open"), mark_style=MARK_BAR))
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
        + formatted(lines(run("Sales Pipeline · Open Deals, Win Rate and Bookings", INK, "Tableau Bold", 20),
                          run("How much is in play, will it close, and which deals have slipped · Click a close "
                              "month, a stage or a deal to filter · USD", MUTED, "Tableau Book", 9))) + PLAIN + "</zone>",
        f'<zone {zone_box(OUTER + 660, y_head + 6, iw - 660, 24)} id="3" type-v2="text">'
        + formatted(run("■ ", ACCENT, "Tableau Book", 11, 2),
                    run("Needs action (close date passed, deal still open)     ", INK, "Tableau Book", 9, 2),
                    run("■ ", LIGHT, "Tableau Book", 11, 2), run("Other", INK, "Tableau Book", 9, 2))
        + PLAIN + "</zone>",
        f'<zone {zone_box(OUTER + 660, y_head + 30, iw - 660, 22)} id="20" name="{STATUS}" show-title="false">'
        + PLAIN + "</zone>",
    ]
    for i, name in enumerate(KPI_SHEETS):
        x = OUTER + i * (kw + OUTER)
        if name in SPARK_CARDS:
            zones.append(kpi_card(x, y_kpi, kw, h_kpi, (11 + i, 4 + i, 15 + i), name, SPARK_CARDS[name]))
        else:  # snapshot figures: a plain card of the same height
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
    """Close month -> stages + deals (what sits in Past due); stage -> close months + deals; deal -> close months
    only (a one-deal funnel says nothing). The KPI cards and their sparklines never filter."""
    return (action(1, CHARTS[0], "close_label") + action(2, CHARTS[1], "stage_norm")
            + action(3, CHARTS[2], "deal_label", (CHARTS[1],)))


def windows() -> str:
    cards = ("<cards><edge name='left'><strip size='160'><card type='pages' /><card type='filters' />"
             "<card type='marks' /></strip></edge></cards>")
    hidden = "".join(f"<window class='worksheet' hidden='true' name='{esc(n)}'>{cards}</window>"
                     for n in [*KPI_SHEETS, STATUS, *SPARKS, *CHARTS])
    views = "".join(f"<viewpoint name='{esc(n)}'><zoom type='entire-view' /></viewpoint>" for n in [*SHEETS, *SPARKS])
    return (f"  <windows source-height='30'>\n    {hidden}\n"
            f"    <window class='dashboard' maximized='true' name='{esc(DASH)}'>\n"
            f"      <viewpoints>{views}</viewpoints>\n      <active id='-1' />\n"
            "      <simple-id uuid='{3F7A1C92-6D4B-4B8E-9E21-5C8D0A7B4F16}' />\n    </window>\n  </windows>\n")


def datasource() -> str:
    cols = "".join(f"<column datatype='{dt}' name='{n}' ordinal='{i}' />" for i, (n, dt) in enumerate(CSV_COLUMNS))
    all_cols = "".join(column_xml(n) for n in [*BASE, *CALCS])
    instances = "".join(f"      {instance_xml(k)}\n" for k in PALETTES)
    pal = "".join(palette_xml(k, False) for k in PALETTES)
    return (
        f"    <datasource caption='{DS_CAPTION}' inline='true' name='{DS}' version='18.1'>\n"
        "      <connection class='federated'>\n        <named-connections>\n"
        f"          <named-connection caption='{DS_CAPTION}' name='textscan.pipe'>\n"
        f"            <connection class='textscan' directory='.' filename='{DS_CAPTION}.csv' password='' server='' />\n"
        "          </named-connection>\n        </named-connections>\n"
        f"        <relation connection='textscan.pipe' name='{DS_CAPTION}.csv' table='[{DS_CAPTION}#csv]' type='table'>\n"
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
    sample = ROOT / "examples" / "sales_pipeline" / "input" / "pipeline_opps.csv"
    work = ROOT / "work" / "recipe_data"  # the workbook reads the per-opportunity table derive.py writes
    derive.enrich(sample, work / sample.name, "pipeline", CONTRACT)
    result = twb_validate.validate(OUT, csv_dir=work)
    print(f"wrote {OUT.relative_to(ROOT)}: {twb_validate.summary(result)}")
    if not result["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
