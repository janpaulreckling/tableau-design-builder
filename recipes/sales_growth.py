"""Generate templates/sales_growth.twb from scratch (the finance_close blueprint came from a hand-made workbook).

Run: .venv/bin/python recipes/sales_growth.py   (writes templates/sales_growth.twb)

Archetype: sales and e-commerce growth. One dashboard, 1280x860, tiled zones only:
  header (title + subtitle + colour key) -> 4 KPI cards -> monthly revenue -> top-10 products | revenue by category.
Design standard (see CLAUDE.md and the dashboard spec): canvas #F4F6F9, cards #FFFFFF with a 1px #E5E7EB border,
12px outer spacing, 16px card padding, one accent (#D9531E) on muted slate, no categorical palette, no red/green.
Colour is always an explicit <encodings><color> on a calculated flag field mapped to accent or slate; there are
no static mark-colour rules. The XML idioms (textscan connection with directory '.', text-run newline, filter
actions, CDATA viz-in-tooltip) are the ones templates/finance_close.twb already uses; the validator
(src/tdb/twb_validate.py) is the gate, Tableau Desktop is the final check.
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

OUT = ROOT / "templates" / "sales_growth.twb"
DS, DS_CAPTION = "federated.sales", "sales_orders"
DASH = "Sales growth dashboard"
W, H, U = 1280, 860, 100000
OUTER, PAD = 12, 16
INK, MUTED, BORDER, CANVAS, CARD = "#0F172A", "#64748B", "#E5E7EB", "#F4F6F9", "#FFFFFF"
ACCENT, SLATE = "#D9531E", "#64748B"  # the one accent; muted slate for everything else
NL = "<run>Æ&#10;</run>"  # Tableau's line break between text runs

CSV_COLUMNS = [("order_id", "string"), ("order_date", "date"), ("product", "string"), ("category", "string"),
               ("region", "string"), ("revenue_usd", "real"), ("cost_usd", "real"), ("units", "integer"),
               ("product_rank", "integer"), ("product_tier", "string")]  # the last two are derived (src/tdb/derive.py)
USD = 'c"$"#,##0'
USD_K = 'c"$"#,##0,"K"'

# base columns: name -> (datatype, role, type, caption, default-format)
BASE = {
    "order_id": ("string", "dimension", "nominal", "Order ID", ""),
    "order_date": ("date", "dimension", "ordinal", "Order date", ""),
    "product": ("string", "dimension", "nominal", "Product", ""),
    "category": ("string", "dimension", "nominal", "Category", ""),
    "region": ("string", "dimension", "nominal", "Region", ""),
    "revenue_usd": ("real", "measure", "quantitative", "Revenue", USD),
    "cost_usd": ("real", "measure", "quantitative", "Cost", USD),
    "units": ("integer", "measure", "quantitative", "Units", "n#,##0"),
    "product_tier": ("string", "dimension", "nominal", "Product tier", ""),
}


def esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("'", "&apos;").replace('"', "&quot;"))


def money(e: str) -> str:
    """Tableau string expression: $1.23M / $525.2K / $850 (shared rule, src/tdb/fmt.py)."""
    return fmt.tableau_money(e)


LATEST = "DATETRUNC('month',[order_date]) = [Calc_latest_m]"
PRIOR = "DATETRUNC('month',[order_date]) = DATEADD('month',-1,[Calc_latest_m])"
PCT = 'p0.0%'

# calculated fields: name -> dict(caption, datatype, role, type, formula, fmt, tc)
CALCS: dict[str, dict[str, object]] = {}


def calc(name: str, caption: str, datatype: str, role: str, type_: str, formula: str, fmt: str = "",
         tc: bool = False) -> None:
    CALCS[name] = dict(caption=caption, datatype=datatype, role=role, type=type_, formula=formula, fmt=fmt, tc=tc)


calc("Number of Records", "Order rows", "integer", "measure", "quantitative", "1")
calc("Calc_latest_m", "Latest month", "date", "dimension", "ordinal", "{FIXED : MAX(DATETRUNC('month',[order_date]))}")
calc("Calc_flag_latest", "Month flag", "string", "dimension", "nominal",
     f'IF {LATEST} THEN "Latest month" ELSE "Earlier months" END')
calc("Calc_one", "Revenue (series)", "string", "dimension", "nominal", '"Revenue"')
calc("Calc_rev_total", "Revenue", "real", "measure", "quantitative", "SUM([revenue_usd])", USD)
calc("Calc_rev_latest", "Revenue, latest month", "real", "measure", "quantitative",
     f"ZN(SUM(IF {LATEST} THEN [revenue_usd] END))", USD)
calc("Calc_rev_prior", "Revenue, prior month", "real", "measure", "quantitative",
     f"ZN(SUM(IF {PRIOR} THEN [revenue_usd] END))", USD)
calc("Calc_mom", "Revenue growth vs prior month", "real", "measure", "quantitative",
     "IF [Calc_rev_prior] = 0 THEN NULL ELSE ([Calc_rev_latest] - [Calc_rev_prior]) / [Calc_rev_prior] END", PCT)
calc("Calc_margin", "Gross margin", "real", "measure", "quantitative",
     "IF COUNT([cost_usd]) = 0 OR SUM([revenue_usd]) = 0 THEN NULL "
     "ELSE (SUM([revenue_usd]) - SUM([cost_usd])) / SUM([revenue_usd]) END", PCT)
calc("Calc_margin_latest", "Gross margin, latest month", "real", "measure", "quantitative",
     "IF COUNT([cost_usd]) = 0 OR [Calc_rev_latest] = 0 THEN NULL "
     f"ELSE ([Calc_rev_latest] - ZN(SUM(IF {LATEST} THEN [cost_usd] END))) / [Calc_rev_latest] END", PCT)
calc("Calc_orders", "Orders", "integer", "measure", "quantitative",
     "IF COUNTD([order_id]) = 0 THEN SUM([Number of Records]) ELSE COUNTD([order_id]) END", "n#,##0")
calc("Calc_aov", "Average order value", "real", "measure", "quantitative",
     "IF [Calc_orders] = 0 THEN NULL ELSE SUM([revenue_usd]) / [Calc_orders] END", 'c"$"#,##0.00')
calc("Calc_rev_txt", "Revenue (text)", "string", "measure", "nominal", money("[Calc_rev_total]"))
calc("Calc_rev_latest_txt", "Revenue, latest month (text)", "string", "measure", "nominal", money("[Calc_rev_latest]"))
calc("Calc_margin_txt", "Gross margin (text)", "string", "measure", "nominal",
     'IF ISNULL([Calc_margin]) THEN "n/a" ELSE ' + fmt.tableau_pct("[Calc_margin]", signed=False) + " END")
calc("Calc_margin_latest_txt", "Gross margin, latest month (text)", "string", "measure", "nominal",
     'IF ISNULL([Calc_margin_latest]) THEN "n/a" ELSE ' + fmt.tableau_pct("[Calc_margin_latest]", signed=False) + " END")
calc("Calc_mom_txt", "Revenue growth (text)", "string", "measure", "nominal",
     'IF ISNULL([Calc_mom]) THEN "n/a" ELSE ' + fmt.tableau_pct("[Calc_mom]", signed=True) + " END")
calc("Calc_latest_lbl", "Latest month (label)", "string", "measure", "nominal",
     'MIN(LEFT(DATENAME(\'month\',[Calc_latest_m]), 3) + " " + STR(YEAR([Calc_latest_m])))')
calc("Calc_prior_lbl", "Prior month (label)", "string", "measure", "nominal",
     "MIN(LEFT(DATENAME('month',DATEADD('month',-1,[Calc_latest_m])), 3) + \" \" "
     "+ STR(YEAR(DATEADD('month',-1,[Calc_latest_m]))))")
# Tableau Desktop renders an empty sheet when a row-level dimension that reads a base column absent from every
# shelf (product_tier here, filter-only) sits on colour or tooltip. Same idiom as finance_variance's working
# colour flag: an aggregate measure calc (ATTR over the tier), usr: instance, nominal.
calc("Calc_top_flag", "Top 3 flag", "string", "measure", "nominal",
     'IF ATTR([product_tier]) = "Top 3" THEN "Top 3" ELSE "Other top 10" END')

# Rank and top-N come from the CSV (product_tier, written by src/tdb/derive.py), not from table calculations.

# fixed instances of base columns
INST_BASE = {
    "rev": ("revenue_usd", "Sum", "sum:revenue_usd:qk", "quantitative"),
    "product": ("product", "None", "none:product:nk", "nominal"),
    "tier": ("product_tier", "None", "none:product_tier:nk", "nominal"),
    "category": ("category", "None", "none:category:nk", "nominal"),
    "month": ("order_date", "Month-Trunc", "tmn:order_date:ok", "ordinal"),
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
        tc = "<table-calc ordering-type='Rows' />" if c["tc"] else ""
        return (f"<column caption='{esc(str(c['caption']))}' datatype='{c['datatype']}' name='[{name}]' "
                f"role='{c['role']}' type='{c['type']}'{fmt}>"
                f"<calculation class='tableau' formula='{esc(str(c['formula']))}'>{tc}</calculation></column>")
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
    "Calc_flag_latest": [("Latest month", ACCENT), ("Earlier months", SLATE)],
    "Calc_top_flag": [("Top 3", ACCENT), ("Other top 10", SLATE)],
    "Calc_one": [("Revenue", SLATE)],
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
          table_bg: str = "", cell_fmt: str = "", label_fmt: str = "") -> str:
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
        f"            <encodings>{encodings}</encodings>{tooltip}{label}\n"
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


def hide_axis(scope: str) -> str:
    return (f"<style-rule element='axis'><format attr='display' class='0' field='{ref('rev')}' "
            f"scope='{scope}' value='false' /></style-rule>")


K_FMT = f"<format attr='text-format' field='{ref('rev')}' value='{esc(USD_K)}' />"
MARK_BAR = ("<format attr='mark-labels-show' value='true' /><format attr='mark-labels-cull' value='false' /><format attr='mark-labels-mode' value='all' />"
            "<format attr='size' value='0.85' />")


def top_filter() -> str:
    """Categorical filter (same XML as the status filters in finance_close.twb): keep the top-10 tiers."""
    lvl = f"[{inst('tier')[2]}]"
    members = "".join(f"<groupfilter function='member' level='{lvl}' member='&quot;{v}&quot;' />"
                      for v in ("Top 3", "Other top 10"))
    return (f"<filter class='categorical' column='{ref('tier')}'><groupfilter function='union' "
            "user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate'>"
            f"{members}</groupfilter></filter>")


# 'Sep 25' instead of 'September 2025' (custom date formats start with '*', cf. '*m/d/yyyy' on a month-truncated
# field in Tableau's Superstore sample; discrete headers take it in the label rule)
MONTH_FMT = f"<format attr='text-format' field='{ref('month')}' value='*mmm yy' />"


def worksheets() -> str:
    out = []
    out.append(kpi_sheet("KPI revenue", "Calc_rev_txt", "Revenue",
                         ["Latest month (", field("Calc_latest_lbl"), "): ", field("Calc_rev_latest_txt")],
                         ["Calc_latest_lbl", "Calc_rev_latest_txt"]))
    out.append(kpi_sheet("KPI margin", "Calc_margin_txt", "Gross margin",
                         ["Latest month: ", field("Calc_margin_latest_txt")], ["Calc_margin_latest_txt"]))
    out.append(kpi_sheet("KPI growth", "Calc_mom_txt", "Revenue growth vs prior month",
                         [field("Calc_latest_lbl"), " vs ", field("Calc_prior_lbl")],
                         ["Calc_latest_lbl", "Calc_prior_lbl"]))
    out.append(kpi_sheet("KPI orders", "Calc_orders", "Orders",
                         ["Average order value ", field("Calc_aov")], ["Calc_aov"]))

    month_tip = tooltip(run(f"&lt;{ref('month')}&gt;", INK, "Tableau Semibold", 11), NL,
                        run(f"&lt;{ref('rev')}&gt; revenue in the month", "#475569", "Tableau Book", 10))
    out.append(sheet(
        "Monthly revenue", used=["month", "rev", "Calc_flag_latest"], mark="Bar",
        encodings=f"<color column='{ref('Calc_flag_latest')}' /><text column='{ref('rev')}' /><tooltip column='{ref('rev')}' />",
        rows=ref("rev"), cols=ref("month"), title="Monthly revenue",
        subtitle="Revenue per month, latest month highlighted · click a bar below to filter",
        tooltip=month_tip, label=bar_label("rev", 9), palette=palette_xml("Calc_flag_latest", True),
        axis_hide=hide_axis("rows"), mark_style=MARK_BAR, cell_fmt=K_FMT, label_fmt=MONTH_FMT))

    prod_tip = tooltip(run(f"&lt;{ref('product')}&gt;", INK, "Tableau Semibold", 11), NL,
                       run(f"&lt;{ref('rev')}&gt; revenue (&lt;{ref('Calc_top_flag')}&gt;)", "#475569", "Tableau Book", 10),
                       NL, run('<![CDATA[<Sheet name="Tooltip_Product_Trend" maxwidth="320" maxheight="150" '
                               'filter="<All Fields>">]]>', MUTED, "Tableau Book", 9))
    out.append(sheet(
        "Top 10 products", used=["product", "rev", "tier", "Calc_top_flag"], mark="Bar",
        encodings=(f"<color column='{ref('Calc_top_flag')}' /><text column='{ref('rev')}' />"
                   f"<tooltip column='{ref('Calc_top_flag')}' /><tooltip column='{ref('rev')}' />"),
        rows=ref("product"), cols=ref("rev"), title="Top 10 products by revenue",
        subtitle="Top 3 highlighted · click a bar to filter the monthly trend",
        tooltip=prod_tip, label=bar_label("rev"), palette=palette_xml("Calc_top_flag", True),
        filters=top_filter(),
        sort=f"<sort class='computed' column='{ref('product')}' direction='DESC' using='{ref('rev')}' />",
        slices=f"<slices><column>{ref('tier')}</column></slices>",
        axis_hide=hide_axis("cols"), mark_style=MARK_BAR, cell_fmt=K_FMT))

    cat_tip = tooltip(run(f"&lt;{ref('category')}&gt;", INK, "Tableau Semibold", 11), NL,
                      run(f"&lt;{ref('rev')}&gt; revenue", "#475569", "Tableau Book", 10))
    out.append(sheet(
        "Revenue by category", used=["category", "rev", "Calc_one"], mark="Bar",
        encodings=f"<color column='{ref('Calc_one')}' /><text column='{ref('rev')}' /><tooltip column='{ref('rev')}' />",
        rows=ref("category"), cols=ref("rev"), title="Revenue by category",
        subtitle="Click a bar to filter the monthly trend", tooltip=cat_tip, label=bar_label("rev"),
        palette=palette_xml("Calc_one", True),
        sort=f"<sort class='computed' column='{ref('category')}' direction='DESC' using='{ref('rev')}' />",
        axis_hide=hide_axis("cols"), mark_style=MARK_BAR, cell_fmt=K_FMT))

    out.append(sheet(
        "Tooltip_Product_Trend", used=["month", "rev", "Calc_one"], mark="Bar",
        encodings=f"<color column='{ref('Calc_one')}' />", rows=ref("rev"), cols=ref("month"),
        palette=palette_xml("Calc_one", True), axis_hide=hide_axis("rows"),
        mark_style="<format attr='size' value='0.85' />", cell_fmt=K_FMT, label_fmt=MONTH_FMT))
    return "".join(out)


SHEETS = ["KPI revenue", "KPI margin", "KPI growth", "KPI orders", "Monthly revenue", "Top 10 products",
          "Revenue by category"]
KPI_SHEETS = SHEETS[:4]
HIDDEN = ["Tooltip_Product_Trend"]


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
    y_trend, h_trend = y_kpi + h_kpi + OUTER, 292
    y_low = y_trend + h_trend + OUTER
    h_low = H - OUTER - y_low
    w_prod = 740
    zones = [
        f'<zone {zone_box(OUTER, y_head, 780, h_head)} id="2" type-v2="text">'
        + formatted(lines(run("Sales Growth · Revenue &amp; Top Products", INK, "Tableau Bold", 20),
                          run("Revenue, margin and month-over-month growth · Click any bar to filter", MUTED,
                              "Tableau Book", 9))) + PLAIN + "</zone>",
        f'<zone {zone_box(OUTER + 800, y_head + 6, iw - 800, 24)} id="3" type-v2="text">'
        + formatted(run("■ ", ACCENT, "Tableau Book", 11, 2),
                    run("Latest month · top 3 products     ", INK, "Tableau Book", 9, 2),
                    run("■ ", SLATE, "Tableau Book", 11, 2), run("Other", INK, "Tableau Book", 9, 2))
        + PLAIN + "</zone>",
    ]
    for i, name in enumerate(KPI_SHEETS):
        zones.append(f'<zone {zone_box(OUTER + i * (kw + OUTER), y_kpi, kw, h_kpi)} id="{4 + i}" '
                     f'name="{esc(name)}" show-title="false">{CARD_STYLE}</zone>')
    zones += [
        f'<zone {zone_box(OUTER, y_trend, iw, h_trend)} id="8" name="Monthly revenue" show-title="true">{CARD_STYLE}</zone>',
        f'<zone {zone_box(OUTER, y_low, w_prod, h_low)} id="9" name="Top 10 products" show-title="true">{CARD_STYLE}</zone>',
        f'<zone {zone_box(OUTER + w_prod + OUTER, y_low, iw - w_prod - OUTER, h_low)} id="10" '
        f'name="Revenue by category" show-title="true">{CARD_STYLE}</zone>',
    ]
    return (f"    <dashboard name='{esc(DASH)}'>\n      <style><style-rule element='table'>"
            f"<format attr='background-color' value='{CANVAS}' /></style-rule></style>\n"
            f"      <size maxheight='{H}' maxwidth='{W}' minheight='{H}' minwidth='{W}' sizing-mode='fixed' />\n"
            f'      <zones><zone h="{U}" id="1" type-v2="layout-basic" w="{U}" x="0" y="0">'
            + "".join(zones) + "</zone></zones>\n    </dashboard>\n")


def actions() -> str:
    out = []
    for n, (src, fld, other) in enumerate([("Top 10 products", "product", "Revenue by category"),
                                            ("Revenue by category", "category", "Top 10 products")], start=1):
        cap = f"Filter from {src}"
        exclude = ",".join([src, other, *KPI_SHEETS, *HIDDEN])
        expr = (f"tsl:{DASH.replace(' ', '%20')}?%5B{DS}%5D.%5B{fld}%5D~s0=&lt;[{fld}]~na&gt;")
        out.append(
            f"    <action caption='{esc(cap)}' name='[Action{n}]'>\n"
            "      <activation auto-clear='true' type='on-select' />\n"
            f"      <source dashboard='{esc(DASH)}' type='sheet' worksheet='{esc(src)}' />\n"
            f"      <link caption='{esc(cap)}' delimiter=',' escape='\\' expression='{expr}' include-null='true' "
            "multi-select='true' url-escape='true' />"
            "<command command='tsc:tsl-filter'>\n"
            f"        <param name='exclude' value='{esc(exclude)}' />\n"
            f"        <param name='target' value='{esc(DASH)}' />\n      </command>\n    </action>\n")
    return "".join(out)


def windows() -> str:
    cards = ("<cards><edge name='left'><strip size='160'><card type='pages' /><card type='filters' />"
             "<card type='marks' /></strip></edge></cards>")
    hidden = "".join(f"<window class='worksheet' hidden='true' name='{esc(n)}'>{cards}</window>"
                     for n in [*KPI_SHEETS, *HIDDEN, "Monthly revenue", "Top 10 products", "Revenue by category"])
    views = "".join(f"<viewpoint name='{esc(n)}'><zoom type='entire-view' /></viewpoint>" for n in SHEETS)
    return (f"  <windows source-height='30'>\n    {hidden}\n"
            f"    <window class='dashboard' maximized='true' name='{esc(DASH)}'>\n"
            f"      <viewpoints>{views}</viewpoints>\n      <active id='-1' />\n"
            "      <simple-id uuid='{5E1D7B2A-3C94-4A6F-8B10-2F7C9D4E6A31}' />\n    </window>\n  </windows>\n")


def datasource() -> str:
    cols = "".join(f"<column datatype='{dt}' name='{n}' ordinal='{i}' />" for i, (n, dt) in enumerate(CSV_COLUMNS))
    all_cols = "".join(column_xml(n) for n in [*BASE, *CALCS])
    instances = "".join(f"      {instance_xml(k)}\n" for k in ("Calc_flag_latest", "Calc_top_flag", "Calc_one"))
    pal = "".join(palette_xml(k, False) for k in PALETTES)
    return (
        f"    <datasource caption='{DS_CAPTION}' inline='true' name='{DS}' version='18.1'>\n"
        "      <connection class='federated'>\n        <named-connections>\n"
        f"          <named-connection caption='{DS_CAPTION}' name='textscan.sales'>\n"
        f"            <connection class='textscan' directory='.' filename='{DS_CAPTION}.csv' password='' server='' />\n"
        "          </named-connection>\n        </named-connections>\n"
        f"        <relation connection='textscan.sales' name='{DS_CAPTION}.csv' table='[{DS_CAPTION}#csv]' type='table'>\n"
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
    sample = ROOT / "examples" / "sales_growth" / "input" / "sales_orders.csv"
    cfg = yaml.safe_load((ROOT / "datasets" / "sales_orders.yaml").read_text(encoding="utf-8"))
    work = ROOT / "work" / "recipe_data"  # the workbook reads the CSV plus the derived rank columns
    derive.enrich(sample, work / sample.name, "sales", cfg)
    result = twb_validate.validate(OUT, csv_dir=work)
    print(f"wrote {OUT.relative_to(ROOT)}: {twb_validate.summary(result)}")
    if not result["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
