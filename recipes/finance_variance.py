"""Generate templates/finance_variance.twb from scratch (same approach as recipes/sales_growth.py).

Run: .venv/bin/python recipes/finance_variance.py   (writes templates/finance_variance.twb)

Archetype: budget vs actual for an opex (or opex plus a little income) ledger. One dashboard, 1280x860, tiled zones:
  header (title + subtitle + colour key) -> 4 KPI cards -> monthly actual with its variance to budget ->
  variance by department | top-10 accounts by unfavorable variance.
Design standard (see CLAUDE.md and the dashboard spec): canvas #F4F6F9, cards #FFFFFF with a 1px #E5E7EB border,
12px outer spacing, 16px card padding, one accent (#D9531E) on muted slate, no categorical palette, no red/green.
The accent marks UNFAVORABLE variance only; favorable and neutral marks are slate/grey. Which accounts count as
"higher is better" (revenue) is read from datasets/budget_actuals.yaml (`higher_is_better`) and compiled into the
`Calc_adverse` formula, so no sheet hard-codes the sign logic. Colour is always an explicit <encodings><color>
on a calculated flag field; there are no static mark-colour rules. XML idioms (textscan connection with directory
'.', text-run newline, filter actions, signed number formats `c"$"#,##0;-"$"#,##0`) are the ones
templates/finance_close.twb and sales_growth.twb already use. The validator (src/tdb/twb_validate.py) is the gate,
Tableau Desktop is the final check.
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

OUT = ROOT / "templates" / "finance_variance.twb"
CONTRACT = yaml.safe_load((ROOT / "datasets" / "budget_actuals.yaml").read_text(encoding="utf-8"))
DS, DS_CAPTION = "federated.variance", "budget_actuals"
DASH = "Budget variance dashboard"
W, H, U = 1280, 860, 100000
OUTER, PAD = 12, 16
INK, MUTED, BORDER, CANVAS, CARD = "#0F172A", "#64748B", "#E5E7EB", "#F4F6F9", "#FFFFFF"
ACCENT, SLATE, DARK, LIGHT = "#D9531E", "#64748B", "#334155", "#94A3B8"  # one accent; slate for everything else
NL = "<run>Æ&#10;</run>"  # Tableau's line break between text runs

CSV_COLUMNS = [("period", "date"), ("department", "string"), ("account", "string"), ("account_type", "string"),
               ("actual_usd", "real"), ("budget_usd", "real"), ("prior_year_usd", "real"),
               ("account_rank", "integer"), ("account_tier", "string")]  # the last two are derived (src/tdb/derive.py)
USD = 'c"$"#,##0;-"$"#,##0'
USD_K = 'c"$"#,##0,"K";-"$"#,##0,"K"'
SIGNED_K = 'c"+$"#,##0,"K";-"$"#,##0,"K"'  # sign sections: +$412K / -$85K

# base columns: name -> (datatype, role, type, caption, default-format)
BASE = {
    "period": ("date", "dimension", "ordinal", "Period", ""),
    "department": ("string", "dimension", "nominal", "Department", ""),
    "account": ("string", "dimension", "nominal", "Account", ""),
    "account_type": ("string", "dimension", "nominal", "Account type", ""),
    "actual_usd": ("real", "measure", "quantitative", "Actual", USD),
    "budget_usd": ("real", "measure", "quantitative", "Budget", USD),
    "prior_year_usd": ("real", "measure", "quantitative", "Prior year", USD),
    "account_tier": ("string", "dimension", "nominal", "Account tier", ""),
}


def esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("'", "&apos;").replace('"', "&quot;"))


def money(e: str) -> str:
    """Tableau string expression: $1.23M / $525.2K / $850 (shared rule, src/tdb/fmt.py)."""
    return fmt.tableau_money(e)


def smoney(e: str) -> str:
    """Signed money text: +$98K / -$1.2M."""
    return fmt.tableau_smoney(e)


# Accounts whose type is listed in the contract's higher_is_better are favorable when actual is ABOVE budget.
GOOD_HIGH = " OR ".join(f'LOWER(TRIM([account_type])) = "{str(v).strip().lower()}"'
                        for v in CONTRACT.get("higher_is_better") or []) or "FALSE"
ADVERSE_ROW = f"IF {GOOD_HIGH} THEN [budget_usd] - [actual_usd] ELSE [actual_usd] - [budget_usd] END"
# Headline figures are NET COST: revenue rows (higher_is_better) count as an offset, so Actual, Budget and
# Variance share the sign logic of Calc_adverse and the variance card equals the net unfavorable variance.
ACTUAL_ROW = f"IF {GOOD_HIGH} THEN -[actual_usd] ELSE [actual_usd] END"
BUDGET_ROW = f"IF {GOOD_HIGH} THEN -[budget_usd] ELSE [budget_usd] END"
PCT = 'p0.0%'

# calculated fields: name -> dict(caption, datatype, role, type, formula, fmt)
CALCS: dict[str, dict[str, object]] = {}


def calc(name: str, caption: str, datatype: str, role: str, type_: str, formula: str, fmt: str = "") -> None:
    CALCS[name] = dict(caption=caption, datatype=datatype, role=role, type=type_, formula=formula, fmt=fmt)


calc("Number of Records", "Ledger rows", "integer", "measure", "quantitative", "1")
calc("Calc_actual", "Actual (net cost)", "real", "measure", "quantitative", f"SUM({ACTUAL_ROW})", USD)
calc("Calc_budget", "Budget (net cost)", "real", "measure", "quantitative", f"SUM({BUDGET_ROW})", USD)
calc("Calc_var", "Variance vs budget", "real", "measure", "quantitative", f"SUM({ACTUAL_ROW}) - SUM({BUDGET_ROW})",
     'c"+$"#,##0;-"$"#,##0')
calc("Calc_var_pct", "Variance % vs budget", "real", "measure", "quantitative",
     f"IF SUM({BUDGET_ROW}) = 0 THEN NULL ELSE (SUM({ACTUAL_ROW}) - SUM({BUDGET_ROW})) / SUM({BUDGET_ROW}) END",
     PCT)
calc("Calc_adverse", "Unfavorable variance", "real", "measure", "quantitative", f"SUM({ADVERSE_ROW})",
     'c"+$"#,##0;-"$"#,##0')
calc("Calc_flag_unfav", "Variance flag", "string", "measure", "nominal",
     'IF [Calc_adverse] > 0 THEN "Unfavorable" ELSE "Favorable" END')
calc("Calc_flag_month", "Month flag", "string", "measure", "nominal",
     'IF [Calc_adverse] > 0 THEN "Unfavorable month" ELSE "Favorable month" END')
calc("Calc_actual_txt", "Actual (text)", "string", "measure", "nominal", money("[Calc_actual]"))
calc("Calc_budget_txt", "Budget (text)", "string", "measure", "nominal", money("[Calc_budget]"))
calc("Calc_var_txt", "Variance (text)", "string", "measure", "nominal", smoney("[Calc_var]"))
calc("Calc_adverse_txt", "Unfavorable variance (text)", "string", "measure", "nominal", smoney("[Calc_adverse]"))
calc("Calc_var_pct_txt", "Variance % (text)", "string", "measure", "nominal",
     'IF ISNULL([Calc_var_pct]) THEN "n/a" ELSE ' + fmt.tableau_pct("[Calc_var_pct]", signed=True) + " END")
# Rank and top-N come from the CSV (account_tier, written by src/tdb/derive.py), not from table calculations.

# fixed instances of base columns
INST_BASE = {
    "tier": ("account_tier", "None", "none:account_tier:nk", "nominal"),
    "department": ("department", "None", "none:department:nk", "nominal"),
    "account": ("account", "None", "none:account:nk", "nominal"),
    "month": ("period", "Month-Trunc", "tmn:period:ok", "ordinal"),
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
        fmt = f" default-format='{esc(str(c['fmt']))}'" if c["fmt"] else ""
        return (f"<column caption='{esc(str(c['caption']))}' datatype='{c['datatype']}' name='[{name}]' "
                f"role='{c['role']}' type='{c['type']}'{fmt}>"
                f"<calculation class='tableau' formula='{esc(str(c['formula']))}'></calculation></column>")
    dt, role, typ, cap, fmt = BASE[name]
    f = f" default-format='{esc(fmt)}'" if fmt else ""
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
    "Calc_flag_unfav": [("Unfavorable", ACCENT), ("Favorable", LIGHT)],
    "Calc_flag_month": [("Unfavorable month", ACCENT), ("Favorable month", DARK)],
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


def hide_axis(scope: str, key: str = "Calc_actual") -> str:
    return (f"<style-rule element='axis'><format attr='display' class='0' field='{ref(key)}' "
            f"scope='{scope}' value='false' /></style-rule>")


K_FMT = f"<format attr='text-format' field='{ref('Calc_actual')}' value='{esc(USD_K)}' />"
MARK_BAR = ("<format attr='mark-labels-show' value='true' /><format attr='mark-labels-cull' value='false' /><format attr='mark-labels-mode' value='all' />"
            "<format attr='size' value='0.85' />")


# 'Sep 25' instead of 'September 2025': custom date formats are written with a leading '*' (cf. '*m/d/yyyy'
# on a month-truncated field in Tableau's own Superstore workbook); discrete headers take it in the label rule
MONTH_FMT = f"<format attr='text-format' field='{ref('month')}' value='*mmm yy' />"


def budget_line() -> str:
    """Budget as a line across each month's column (bullet-chart idiom): a per-cell reference line on the actual
    axis whose value is the month's budget, which is carried on the lod shelf. Same element as the target line
    in templates/finance_close.twb and the per-cell lines in Tableau's Superstore sample."""
    return (f"<reference-line axis-column='{ref('Calc_actual')}' enable-instant-analytics='false' formula='max' "
            f"id='refline0' label-type='none' scope='per-cell' value-column='{ref('Calc_budget')}' z-order='1' />")


def month_label() -> str:
    """Two-line label on each column: the month's actual, then its variance to budget."""
    return ("<customized-label>" + formatted(
        lines(run(field("Calc_actual_txt"), INK, "Tableau Semibold", 9),
              run(field("Calc_var_txt") + " vs budget", MUTED, "Tableau Book", 8))) + "</customized-label>")


def top_filter() -> str:
    """Categorical filter (same XML as the status filters in finance_close.twb): keep the ten ranked accounts."""
    lvl = f"[{inst('tier')[2]}]"
    return (f"<filter class='categorical' column='{ref('tier')}'><groupfilter function='union' "
            "user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate'>"
            f"<groupfilter function='member' level='{lvl}' member='&quot;Top 10&quot;' /></groupfilter></filter>")


def worksheets() -> str:
    out = []
    out.append(kpi_sheet("KPI actual", "Calc_actual_txt", "Actual",
                         ["vs budget ", field("Calc_budget_txt")], ["Calc_budget_txt"]))
    out.append(kpi_sheet("KPI budget", "Calc_budget_txt", "Budget", ["Plan across all months"], []))
    out.append(kpi_sheet("KPI variance", "Calc_var_txt", "Variance vs budget",
                         ["Net cost: expenses less revenue"], []))
    out.append(kpi_sheet("KPI variance pct", "Calc_var_pct_txt", "Variance % vs budget",
                         ["vs budget ", field("Calc_budget_txt")], ["Calc_budget_txt"]))

    month_tip = tooltip(run(f"&lt;{ref('month')}&gt;", INK, "Tableau Semibold", 11), NL,
                        run(f"Actual &lt;{ref('Calc_actual_txt')}&gt; vs budget &lt;{ref('Calc_budget_txt')}&gt;",
                            "#475569", "Tableau Book", 10), NL,
                        run(f"Variance &lt;{ref('Calc_var_txt')}&gt; · unfavorable &lt;{ref('Calc_adverse_txt')}&gt;",
                            "#475569", "Tableau Book", 10))
    out.append(sheet(
        "Monthly actual vs budget",
        used=["month", "Calc_actual", "Calc_budget", "Calc_flag_month", "Calc_actual_txt", "Calc_budget_txt", "Calc_var_txt",
              "Calc_adverse_txt"], mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_month')}' /><lod column='{ref('Calc_budget')}' />"
                   f"<text column='{ref('Calc_actual_txt')}' />"
                   f"<text column='{ref('Calc_var_txt')}' /><tooltip column='{ref('Calc_actual_txt')}' />"
                   f"<tooltip column='{ref('Calc_budget_txt')}' /><tooltip column='{ref('Calc_var_txt')}' />"
                   f"<tooltip column='{ref('Calc_adverse_txt')}' />"),
        rows=ref("Calc_actual"), cols=ref("month"), title="Monthly actual and variance to budget",
        subtitle="Columns are actual spend, the line is budget; the accent marks months over budget",
        tooltip=month_tip, label=month_label(), palette=palette_xml("Calc_flag_month", True),
        axis_hide=hide_axis("rows"), mark_style=MARK_BAR, cell_fmt=K_FMT, label_fmt=MONTH_FMT,
        reflines=budget_line()))

    dept_tip = tooltip(run(f"&lt;{ref('department')}&gt;", INK, "Tableau Semibold", 11), NL,
                       run(f"Unfavorable variance &lt;{ref('Calc_adverse_txt')}&gt;", "#475569", "Tableau Book", 10),
                       NL, run(f"Actual &lt;{ref('Calc_actual_txt')}&gt; vs budget &lt;{ref('Calc_budget_txt')}&gt;",
                               MUTED, "Tableau Book", 9))
    out.append(sheet(
        "Variance by department",
        used=["department", "Calc_adverse", "Calc_flag_unfav", "Calc_adverse_txt", "Calc_actual_txt",
              "Calc_budget_txt"], mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_unfav')}' /><text column='{ref('Calc_adverse_txt')}' />"
                   f"<tooltip column='{ref('Calc_adverse_txt')}' /><tooltip column='{ref('Calc_actual_txt')}' />"
                   f"<tooltip column='{ref('Calc_budget_txt')}' />"),
        rows=ref("department"), cols=ref("Calc_adverse"), title="Variance by department",
        subtitle="Unfavorable variance: over budget for expenses, under budget for revenue · click a bar to filter",
        tooltip=dept_tip, label=bar_label("Calc_adverse_txt"), palette=palette_xml("Calc_flag_unfav", True),
        sort=f"<sort class='computed' column='{ref('department')}' direction='DESC' using='{ref('Calc_adverse')}' />",
        axis_hide=hide_axis("cols", "Calc_adverse"), mark_style=MARK_BAR, cell_fmt=""))

    acc_tip = tooltip(run(f"&lt;{ref('account')}&gt;", INK, "Tableau Semibold", 11), NL,
                      run(f"Unfavorable variance &lt;{ref('Calc_adverse_txt')}&gt;",
                          "#475569", "Tableau Book", 10), NL,
                      run(f"Actual &lt;{ref('Calc_actual_txt')}&gt; vs budget &lt;{ref('Calc_budget_txt')}&gt;",
                          MUTED, "Tableau Book", 9))
    out.append(sheet(
        "Top 10 accounts",
        used=["account", "Calc_adverse", "tier", "Calc_flag_unfav", "Calc_adverse_txt", "Calc_actual_txt",
              "Calc_budget_txt"], mark="Bar",
        encodings=(f"<color column='{ref('Calc_flag_unfav')}' /><text column='{ref('Calc_adverse_txt')}' />"
                   f"<tooltip column='{ref('Calc_adverse_txt')}' />"
                   f"<tooltip column='{ref('Calc_actual_txt')}' /><tooltip column='{ref('Calc_budget_txt')}' />"),
        rows=ref("account"), cols=ref("Calc_adverse"), title="Top 10 accounts by unfavorable variance",
        subtitle="Accounts furthest on the wrong side of budget, across the selected departments",
        tooltip=acc_tip, label=bar_label("Calc_adverse_txt"), palette=palette_xml("Calc_flag_unfav", True),
        filters=top_filter(),
        sort=f"<sort class='computed' column='{ref('account')}' direction='DESC' using='{ref('Calc_adverse')}' />",
        slices=f"<slices><column>{ref('tier')}</column></slices>",
        axis_hide=hide_axis("cols", "Calc_adverse"), mark_style=MARK_BAR, cell_fmt=""))
    return "".join(out)


SHEETS = ["KPI actual", "KPI budget", "KPI variance", "KPI variance pct", "Monthly actual vs budget",
          "Variance by department", "Top 10 accounts"]
KPI_SHEETS = SHEETS[:4]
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
    w_dept = 640
    zones = [
        f'<zone {zone_box(OUTER, y_head, 640, h_head)} id="2" type-v2="text">'
        + formatted(lines(run("Budget vs Actual · Variance by Department", INK, "Tableau Bold", 20),
                          run("Actual against budget, by month, department and account · Click a department bar to filter",
                              MUTED, "Tableau Book", 9))) + PLAIN + "</zone>",
        f'<zone {zone_box(OUTER + 660, y_head + 6, iw - 660, 24)} id="3" type-v2="text">'
        + formatted(run("■ ", ACCENT, "Tableau Book", 11, 2),
                    run("Unfavorable     ", INK, "Tableau Book", 9, 2),
                    run("■ ", LIGHT, "Tableau Book", 11, 2), run("Favorable", INK, "Tableau Book", 9, 2))
        + PLAIN + "</zone>",
    ]
    for i, name in enumerate(KPI_SHEETS):
        zones.append(f'<zone {zone_box(OUTER + i * (kw + OUTER), y_kpi, kw, h_kpi)} id="{4 + i}" '
                     f'name="{esc(name)}" show-title="false">{CARD_STYLE}</zone>')
    zones += [
        f'<zone {zone_box(OUTER, y_trend, iw, h_trend)} id="8" name="Monthly actual vs budget" show-title="true">{CARD_STYLE}</zone>',
        f'<zone {zone_box(OUTER, y_low, w_dept, h_low)} id="9" name="Variance by department" show-title="true">{CARD_STYLE}</zone>',
        f'<zone {zone_box(OUTER + w_dept + OUTER, y_low, iw - w_dept - OUTER, h_low)} id="10" '
        f'name="Top 10 accounts" show-title="true">{CARD_STYLE}</zone>',
    ]
    return (f"    <dashboard name='{esc(DASH)}'>\n      <style><style-rule element='table'>"
            f"<format attr='background-color' value='{CANVAS}' /></style-rule></style>\n"
            f"      <size maxheight='{H}' maxwidth='{W}' minheight='{H}' minwidth='{W}' sizing-mode='fixed' />\n"
            f'      <zones><zone h="{U}" id="1" type-v2="layout-basic" w="{U}" x="0" y="0">'
            + "".join(zones) + "</zone></zones>\n    </dashboard>\n")


def actions() -> str:
    """One filter action: a department bar filters the monthly chart and the account ranking (not the KPI cards)."""
    src, fld = "Variance by department", "department"
    cap = f"Filter from {src}"
    exclude = ",".join([src, *KPI_SHEETS, *HIDDEN])
    expr = f"tsl:{DASH.replace(' ', '%20')}?%5B{DS}%5D.%5B{fld}%5D~s0=&lt;[{fld}]~na&gt;"
    return (
        f"    <action caption='{esc(cap)}' name='[Action1]'>\n"
        "      <activation auto-clear='true' type='on-select' />\n"
        f"      <source dashboard='{esc(DASH)}' type='sheet' worksheet='{esc(src)}' />\n"
        f"      <link caption='{esc(cap)}' delimiter=',' escape='\\' expression='{expr}' include-null='true' "
        "multi-select='true' url-escape='true' />"
        "<command command='tsc:tsl-filter'>\n"
        f"        <param name='exclude' value='{esc(exclude)}' />\n"
        f"        <param name='target' value='{esc(DASH)}' />\n      </command>\n    </action>\n")


def windows() -> str:
    cards = ("<cards><edge name='left'><strip size='160'><card type='pages' /><card type='filters' />"
             "<card type='marks' /></strip></edge></cards>")
    hidden = "".join(f"<window class='worksheet' hidden='true' name='{esc(n)}'>{cards}</window>"
                     for n in [*KPI_SHEETS, *HIDDEN, "Monthly actual vs budget", "Variance by department", "Top 10 accounts"])
    views = "".join(f"<viewpoint name='{esc(n)}'><zoom type='entire-view' /></viewpoint>" for n in SHEETS)
    return (f"  <windows source-height='30'>\n    {hidden}\n"
            f"    <window class='dashboard' maximized='true' name='{esc(DASH)}'>\n"
            f"      <viewpoints>{views}</viewpoints>\n      <active id='-1' />\n"
            "      <simple-id uuid='{8A3C5E91-7D24-4B6F-A1E8-3C9F2B7D5A64}' />\n    </window>\n  </windows>\n")


def datasource() -> str:
    cols = "".join(f"<column datatype='{dt}' name='{n}' ordinal='{i}' />" for i, (n, dt) in enumerate(CSV_COLUMNS))
    all_cols = "".join(column_xml(n) for n in [*BASE, *CALCS])
    instances = "".join(f"      {instance_xml(k)}\n" for k in ("Calc_flag_unfav", "Calc_flag_month"))
    pal = "".join(palette_xml(k, False) for k in PALETTES)
    return (
        f"    <datasource caption='{DS_CAPTION}' inline='true' name='{DS}' version='18.1'>\n"
        "      <connection class='federated'>\n        <named-connections>\n"
        f"          <named-connection caption='{DS_CAPTION}' name='textscan.variance'>\n"
        f"            <connection class='textscan' directory='.' filename='{DS_CAPTION}.csv' password='' server='' />\n"
        "          </named-connection>\n        </named-connections>\n"
        f"        <relation connection='textscan.variance' name='{DS_CAPTION}.csv' table='[{DS_CAPTION}#csv]' type='table'>\n"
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
    sample = ROOT / "examples" / "finance_variance" / "input" / "budget_actuals.csv"
    work = ROOT / "work" / "recipe_data"  # the workbook reads the CSV plus the derived rank columns
    derive.enrich(sample, work / sample.name, "variance", CONTRACT)
    result = twb_validate.validate(OUT, csv_dir=work)
    print(f"wrote {OUT.relative_to(ROOT)}: {twb_validate.summary(result)}")
    if not result["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
