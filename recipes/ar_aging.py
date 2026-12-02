"""Generate templates/ar_aging.twb: the accounts receivable aging dashboard (how much is owed, how old, who to call).

Layout (1280x860, F-pattern, one accent): header; four KPI cards (Open AR, Overdue share, Over 60 days past due,
DSO or average days past due); open AR by days past due as columns in bucket order; then the top 10 overdue
customers as horizontal bars and the money not yet due by days to due date.

Every per-invoice rule (paid rows, credit notes, buckets, as-of date, ranks, the DSO switch) is computed in Python
(src/tdb/receivables.py via src/tdb/derive.py) and written into the job's CSV copy; the workbook only sums,
filters on plain text columns and colours by aggregate flags. XML idioms come from the other recipes, whose
output Tableau Desktop has opened (shared helpers in src/tdb/twb_kit.py).

    .venv/bin/python recipes/ar_aging.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tdb import derive, fmt, twb_validate  # noqa: E402
from tdb import receivables as R  # noqa: E402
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
    H,
    Kit,
    U,
    W,
    assemble,
    esc,
    formatted,
    lines,
    run,
    status_zone,
    tooltip,
    zone_box,
)

OUT = ROOT / "templates" / "ar_aging.twb"
CONTRACT = yaml.safe_load((ROOT / "datasets" / "open_invoices.yaml").read_text(encoding="utf-8"))
RISK_FROM = int(CONTRACT["risk_from_days"])
DS, DS_CAPTION = "federated.ar", "open_invoices"
DASH = "AR aging dashboard"

# the 28 interface columns in order: 10 contract columns, then the derived ones (src/tdb/derive.py, receivables);
# the source's as_of_date is not copied, the resolved as_of carries the as-of date
CSV_COLUMNS = [("invoice_id", "string"), ("customer", "string"), ("invoice_date", "string"), ("due_date", "string"),
               ("open_amount", "real"), ("invoice_amount", "real"), ("payment_terms", "string"),
               ("collector", "string"), ("invoice_status", "string"), ("paid_date", "string"),
               ("as_of", "string"), ("days_past_due", "integer"),
               ("aging_bucket", "string"), ("bucket_order", "integer"), ("is_open", "integer"),
               ("open_positive", "real"), ("overdue_amount", "real"), ("risk_amount", "real"),
               ("risk_flag", "integer"), ("not_due_amount", "real"), ("due_window", "string"),
               ("due_window_order", "integer"), ("customer_overdue", "real"), ("customer_rank", "integer"),
               ("customer_tier", "string"), ("kpi4_label", "string"), ("kpi4_context", "string"),
               ("kpi4_days", "integer")]
assert [c for c, _ in CSV_COLUMNS] == [CONTRACT["roles"][r] for r in derive.AR_RAW_ROLES] + derive.AR_DERIVED
USD = 'c"$"#,##0'
PCT = "p0.0%"
COUNT = "n#,##0"
_CAPTIONS = {"open_amount": "Open amount (raw)", "invoice_amount": "Invoice amount", "as_of": "As-of date",
             "open_positive": "Open AR (invoices)", "overdue_amount": "Overdue amount", "risk_amount": "Over 60 days",
             "not_due_amount": "Not yet due"}

# base columns: name -> (datatype, role, type, caption, default-format)
BASE: dict[str, tuple[str, str, str, str, str]] = {}
for _name, _dt in CSV_COLUMNS:
    _measure = _dt in ("real", "integer") and _name not in ("bucket_order", "due_window_order", "customer_rank",
                                                             "days_past_due", "kpi4_days")
    BASE[_name] = (_dt, "measure" if _measure else "dimension", "quantitative" if _measure else "nominal",
                   _CAPTIONS.get(_name, _name.replace("_", " ").capitalize()), USD if _dt == "real" else "")

K = Kit(DS, DS_CAPTION, BASE)
CALCS = K.calcs
calc, inst, ref, field, deps_of = K.calc, K.inst, K.ref, K.field, K.deps_of
column_xml, instance_xml, palette_xml = K.column_xml, K.instance_xml, K.palette_xml
sheet, kpi_sheet, bar_label = K.sheet, K.kpi_sheet, K.bar_label
hide_axis = K.hide_axis

calc("Number of Records", "Invoice rows", "integer", "measure", "quantitative", "1")
calc("Calc_open_ar", "Open AR", "real", "measure", "quantitative", "SUM([open_positive])", USD)
calc("Calc_open_ar_txt", "Open AR (text)", "string", "measure", "nominal", fmt.tableau_money("[Calc_open_ar]"))
calc("Calc_open_n", "Open invoices", "integer", "measure", "quantitative", "SUM([is_open])", COUNT)
calc("Calc_open_n_txt", "Open invoices (text)", "string", "measure", "nominal", "STR([Calc_open_n])")
calc("Calc_asof_txt", "As-of date (text)", "string", "measure", "nominal", "MIN([as_of])")
calc("Calc_overdue", "Overdue", "real", "measure", "quantitative", "SUM([overdue_amount])", USD)
calc("Calc_overdue_txt", "Overdue (text)", "string", "measure", "nominal", fmt.tableau_money("[Calc_overdue]"))
calc("Calc_overdue_pct", "Overdue share", "real", "measure", "quantitative",
     "IF [Calc_open_ar] = 0 THEN NULL ELSE [Calc_overdue] / [Calc_open_ar] END", PCT)
calc("Calc_overdue_pct_txt", "Overdue share (text)", "string", "measure", "nominal",
     'IF ISNULL([Calc_overdue_pct]) THEN "n/a" ELSE ' + fmt.tableau_pct("[Calc_overdue_pct]") + " END")
calc("Calc_risk", "Over 60 days past due", "real", "measure", "quantitative", "SUM([risk_amount])", USD)
calc("Calc_risk_txt", "Over 60 days (text)", "string", "measure", "nominal", fmt.tableau_money("[Calc_risk]"))
calc("Calc_risk_share_txt", "Over 60 days share (text)", "string", "measure", "nominal",
     'IF [Calc_open_ar] = 0 THEN "n/a" ELSE ' + fmt.tableau_pct("[Calc_risk] / [Calc_open_ar]") + " END")
calc("Calc_kpi4_txt", "DSO or avg days past due (text)", "string", "measure", "nominal",
     'STR(MIN([kpi4_days])) + " days"')
calc("Calc_kpi4_label", "Fourth card label", "string", "measure", "nominal", "MIN([kpi4_label])")
calc("Calc_kpi4_context", "Fourth card context", "string", "measure", "nominal", "MIN([kpi4_context])")
calc("Calc_bucket_order", "Bucket order", "integer", "measure", "quantitative", "MIN([bucket_order])")
calc("Calc_window_order", "Due window order", "integer", "measure", "quantitative", "MIN([due_window_order])")
calc("Calc_not_due", "Not yet due", "real", "measure", "quantitative", "SUM([not_due_amount])", USD)
calc("Calc_not_due_txt", "Not yet due (text)", "string", "measure", "nominal", fmt.tableau_money("[Calc_not_due]"))
calc("Calc_collector", "Collector", "string", "measure", "nominal", "MIN([collector])")
# colour flags: aggregate measure calcs (usr: instance), never row-level dimensions
calc("Calc_flag_risk", "Over-60 flag", "string", "measure", "nominal",
     'IF MAX([risk_flag]) = 1 THEN "Over 60 days" ELSE "Within 60 days" END')
calc("Calc_flag_top", "Top-3 flag", "string", "measure", "nominal",
     'IF MIN([customer_tier]) = "Top 3" THEN "Top 3 overdue" ELSE "Other top 10" END')
calc("Calc_flag_due", "Not-yet-due flag", "string", "measure", "nominal",
     'IF [Calc_not_due] > 0 THEN "Not yet due" ELSE "None" END')

calc("Calc_status_txt", "Period shown (text)", "string", "measure", "nominal",
     '"As of " + [Calc_asof_txt] + " · total portfolio · click a bar again to clear"')

INST_BASE = K.inst_base = {
    "bucket": ("aging_bucket", "None", "none:aging_bucket:nk", "nominal"),
    "customer": ("customer", "None", "none:customer:nk", "nominal"),
    "tier": ("customer_tier", "None", "none:customer_tier:nk", "nominal"),
    "window": ("due_window", "None", "none:due_window:nk", "nominal"),
}
PALETTES = K.palettes = {
    "Calc_flag_risk": [("Over 60 days", ACCENT), ("Within 60 days", LIGHT)],
    "Calc_flag_top": [("Top 3 overdue", ACCENT), ("Other top 10", LIGHT)],
    "Calc_flag_due": [("Not yet due", LIGHT), ("None", LIGHT)],
}


def keep(key: str, values: list[str]) -> str:
    """Categorical filter keeping `values` (same XML as the tier filter in recipes/sales_growth.py)."""
    lvl = f"[{inst(key)[2]}]"
    members = "".join(f"<groupfilter function='member' level='{lvl}' member='&quot;{esc(v)}&quot;' />" for v in values)
    return (f"<filter class='categorical' column='{ref(key)}'><groupfilter function='union' "
            "user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate'>"
            f"{members}</groupfilter></filter>")


def tip(head: str, *body: str) -> str:
    parts = [run(head, INK, "Tableau Semibold", 11)]
    for i, b in enumerate(body):
        parts += [NL, run(b, "#475569" if i == 0 else MUTED, "Tableau Book", 10 if i == 0 else 9)]
    return tooltip(*parts)


KPI_SHEETS = ["KPI open AR", "KPI overdue share", "KPI over 60", "KPI days"]
CHARTS = ["Open AR by days past due", "Top 10 overdue customers", "Coming due"]
STATUS = "KPI as-of date"  # header text sheet; the "KPI" prefix keeps it out of every filter action
SHEETS = [*KPI_SHEETS, STATUS, *CHARTS]


def worksheets() -> str:
    out = [
        kpi_sheet(KPI_SHEETS[0], "Calc_open_ar_txt", "Open AR",
                  [field("Calc_open_n_txt"), " open invoices · as of ", field("Calc_asof_txt")],
                  ["Calc_open_n_txt", "Calc_asof_txt"]),
        kpi_sheet(KPI_SHEETS[1], "Calc_overdue_pct_txt", "Overdue share",
                  [field("Calc_overdue_txt"), " past due date"], ["Calc_overdue_txt"]),
        kpi_sheet(KPI_SHEETS[2], "Calc_risk_txt", "Over 60 days past due",
                  [field("Calc_risk_share_txt"), " of open AR"], ["Calc_risk_share_txt"]),
        kpi_sheet(KPI_SHEETS[3], "Calc_kpi4_txt", "", [field("Calc_kpi4_context")],
                  ["Calc_kpi4_label", "Calc_kpi4_context"], label_field="Calc_kpi4_label"),
    ]
    out.append(sheet(
        CHARTS[0],
        used=["bucket", "Calc_open_ar", "Calc_bucket_order", "Calc_flag_risk", "Calc_open_ar_txt", "Calc_open_n_txt"],
        mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_risk')}' /><text column='{ref('Calc_open_ar_txt')}' />"
                   f"<tooltip column='{ref('Calc_open_ar_txt')}' /><tooltip column='{ref('Calc_open_n_txt')}' />"),
        rows=ref("Calc_open_ar"), cols=ref("bucket"), title="Open AR by days past due",
        subtitle=f"Invoices only (credit notes and paid rows excluded); the accent marks money {RISK_FROM}+ days "
                 "past due · click a column to filter the customers",
        tooltip=tip(f"&lt;{ref('bucket')}&gt; days past due",
                    f"&lt;{ref('Calc_open_ar_txt')}&gt; open across &lt;{ref('Calc_open_n_txt')}&gt; invoices"),
        label=bar_label("Calc_open_ar_txt"), palette=palette_xml("Calc_flag_risk", True),
        filters=keep("bucket", R.BUCKETS),
        sort=f"<sort class='computed' column='{ref('bucket')}' direction='ASC' using='{ref('Calc_bucket_order')}' />",
        axis_hide=hide_axis("rows", "Calc_open_ar"), mark_style=MARK_BAR))
    out.append(sheet(
        CHARTS[1],
        used=["customer", "tier", "Calc_overdue", "Calc_flag_top", "Calc_overdue_txt", "Calc_risk_txt", "Calc_collector"],
        mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_top')}' /><text column='{ref('Calc_overdue_txt')}' />"
                   f"<tooltip column='{ref('Calc_overdue_txt')}' /><tooltip column='{ref('Calc_risk_txt')}' />"
                   f"<tooltip column='{ref('Calc_collector')}' />"),
        rows=ref("customer"), cols=ref("Calc_overdue"), title="Top 10 overdue customers",
        subtitle="Overdue amount; the accent marks the three largest · click a bar to filter",
        tooltip=tip(f"&lt;{ref('customer')}&gt;",
                    f"&lt;{ref('Calc_overdue_txt')}&gt; overdue, &lt;{ref('Calc_risk_txt')}&gt; over 60 days",
                    f"Collector &lt;{ref('Calc_collector')}&gt;"),
        label=bar_label("Calc_overdue_txt"), palette=palette_xml("Calc_flag_top", True),
        filters=keep("tier", ["Top 3", "Other top 10"]),
        sort=f"<sort class='computed' column='{ref('customer')}' direction='DESC' using='{ref('Calc_overdue')}' />",
        axis_hide=hide_axis("cols", "Calc_overdue"), mark_style=MARK_BAR))
    out.append(sheet(
        CHARTS[2],
        used=["window", "Calc_not_due", "Calc_window_order", "Calc_flag_due", "Calc_not_due_txt"],
        mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_due')}' /><text column='{ref('Calc_not_due_txt')}' />"
                   f"<tooltip column='{ref('Calc_not_due_txt')}' />"),
        rows=ref("Calc_not_due"), cols=ref("window"), title="Coming due",
        subtitle="Open AR not yet due, by days until the due date",
        tooltip=tip(f"Due in &lt;{ref('window')}&gt;", f"&lt;{ref('Calc_not_due_txt')}&gt; not yet due"),
        label=bar_label("Calc_not_due_txt"), palette=palette_xml("Calc_flag_due", True),
        filters=keep("window", R.DUE_WINDOWS),
        sort=f"<sort class='computed' column='{ref('window')}' direction='ASC' using='{ref('Calc_window_order')}' />",
        axis_hide=hide_axis("rows", "Calc_not_due"), mark_style=MARK_BAR))
    out.append(K.status_sheet(STATUS, "Calc_status_txt"))
    return "".join(out)


def dashboard() -> str:
    iw = W - 2 * OUTER
    kw = (iw - 3 * OUTER) // 4
    y_head, h_head = OUTER, 52
    y_kpi, h_kpi = y_head + h_head + OUTER, 112
    y_main, h_main = y_kpi + h_kpi + OUTER, 272
    y_low = y_main + h_main + OUTER
    h_low = H - OUTER - y_low
    w_left = 640
    zones = [
        f'<zone {zone_box(OUTER, y_head, 640, h_head)} id="2" type-v2="text">'
        + formatted(lines(run("Accounts Receivable · Aging and Collections", INK, "Tableau Bold", 20),
                          run("How much is owed, how old it is, and who to call first · Click a bar to filter · USD",
                              MUTED, "Tableau Book", 9))) + PLAIN + "</zone>",
        f'<zone {zone_box(OUTER + 660, y_head + 6, iw - 660, 24)} id="3" type-v2="text">'
        + formatted(run("■ ", ACCENT, "Tableau Book", 11, 2),
                    run(f"{RISK_FROM}+ days past due / top 3 overdue     ", INK, "Tableau Book", 9, 2),
                    run("■ ", LIGHT, "Tableau Book", 11, 2), run("Other", INK, "Tableau Book", 9, 2))
        + PLAIN + "</zone>",
        status_zone(OUTER + 660, y_head + 30, iw - 660, STATUS),
    ]
    for i, name in enumerate(KPI_SHEETS):
        zones.append(f'<zone {zone_box(OUTER + i * (kw + OUTER), y_kpi, kw, h_kpi)} id="{4 + i}" '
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


def action(n: int, src: str, fld: str, also_exclude: list[str]) -> str:
    """Filter action from `src` on `fld`; the KPI cards, the source and `also_exclude` are never filtered."""
    cap = f"Filter from {src}"
    exclude = ",".join([src, *KPI_SHEETS, STATUS, *also_exclude])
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
    """Bucket column -> customers (coming-due money is never past due, so it is left alone);
    customer bar -> buckets + coming due. The KPI cards never filter."""
    return (action(1, CHARTS[0], "aging_bucket", [CHARTS[2]])
            + action(2, CHARTS[1], "customer", []))


def windows() -> str:
    cards = ("<cards><edge name='left'><strip size='160'><card type='pages' /><card type='filters' />"
             "<card type='marks' /></strip></edge></cards>")
    hidden = "".join(f"<window class='worksheet' hidden='true' name='{esc(n)}'>{cards}</window>" for n in SHEETS)
    views = "".join(f"<viewpoint name='{esc(n)}'><zoom type='entire-view' /></viewpoint>" for n in SHEETS)
    return (f"  <windows source-height='30'>\n    {hidden}\n"
            f"    <window class='dashboard' maximized='true' name='{esc(DASH)}'>\n"
            f"      <viewpoints>{views}</viewpoints>\n      <active id='-1' />\n"
            "      <simple-id uuid='{8C2E4A16-3D7B-4F59-A1E0-7B9D2C5F4E31}' />\n    </window>\n  </windows>\n")


def datasource() -> str:
    cols = "".join(f"<column datatype='{dt}' name='{n}' ordinal='{i}' />" for i, (n, dt) in enumerate(CSV_COLUMNS))
    all_cols = "".join(column_xml(n) for n in [*BASE, *CALCS])
    instances = "".join(f"      {instance_xml(k)}\n" for k in PALETTES)
    pal = "".join(palette_xml(k, False) for k in PALETTES)
    return (
        f"    <datasource caption='{DS_CAPTION}' inline='true' name='{DS}' version='18.1'>\n"
        "      <connection class='federated'>\n        <named-connections>\n"
        f"          <named-connection caption='{DS_CAPTION}' name='textscan.ar'>\n"
        f"            <connection class='textscan' directory='.' filename='{DS_CAPTION}.csv' password='' server='' />\n"
        "          </named-connection>\n        </named-connections>\n"
        f"        <relation connection='textscan.ar' name='{DS_CAPTION}.csv' table='[{DS_CAPTION}#csv]' type='table'>\n"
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
    sample = ROOT / "examples" / "ar_aging" / "input" / "open_invoices.csv"
    work = ROOT / "work" / "recipe_data"  # the workbook reads the CSV plus the derived aging columns
    derive.enrich(sample, work / sample.name, "receivables", CONTRACT)
    result = twb_validate.validate(OUT, csv_dir=work)
    print(f"wrote {OUT.relative_to(ROOT)}: {twb_validate.summary(result)}")
    if not result["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
