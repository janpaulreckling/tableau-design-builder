"""Shared XML building blocks for the dashboard recipes (recipes/sales_growth.py, finance_variance.py, ops_sla.py).

Design tokens, text runs, zone geometry and the worksheet/KPI-card writers live here once; each recipe keeps
only what is specific to its dashboard (columns, calculated fields, sheets, layout, actions). The idioms are
copied from workbooks Tableau Desktop saved (see CLAUDE.md section 8); the committed templates are
byte-identical to what the recipes wrote before this module existed (tests/test_twb_kit.py).
"""

from __future__ import annotations

import re
from typing import Any

# ---- design tokens (CLAUDE.md section 7) -----------------------------------------------------------------
W, H, U = 1280, 860, 100000  # canvas px; Tableau's zone grid is 0..100000 on each axis
OUTER, PAD = 12, 16
INK, MUTED, BORDER, CANVAS, CARD = "#0F172A", "#64748B", "#E5E7EB", "#F4F6F9", "#FFFFFF"
ACCENT, SLATE, DARK, LIGHT = "#D9531E", "#64748B", "#334155", "#94A3B8"  # one accent; slate for everything else
NL = "<run>Æ&#10;</run>"  # Tableau's line break between text runs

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
MARK_BAR = ("<format attr='mark-labels-show' value='true' /><format attr='mark-labels-cull' value='false' />"
            "<format attr='mark-labels-mode' value='all' /><format attr='size' value='0.85' />")
PLAIN = ("<zone-style><format attr='border-style' value='none' /><format attr='margin' value='0' />"
         "<format attr='padding' value='0' /></zone-style>")
CARD_STYLE = (f"<zone-style><format attr='border-color' value='{BORDER}' /><format attr='border-style' value='solid' />"
              f"<format attr='border-width' value='1' /><format attr='margin' value='0' />"
              f"<format attr='padding' value='{PAD}' /><format attr='background-color' value='{CARD}' /></zone-style>")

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


def esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("'", "&apos;").replace('"', "&quot;"))


def run(text: str, color: str, font: str, size: int, align: int | None = None) -> str:
    a = f" fontalignment='{align}'" if align is not None else ""
    return f"<run fontcolor='{color}' fontname='{font}' fontsize='{size}'{a}>{text}</run>"


def formatted(*parts: str) -> str:
    return "<formatted-text>" + "".join(parts) + "</formatted-text>"


def lines(*runs: str) -> str:
    return NL.join(runs)


def tooltip(*parts: str) -> str:
    return "<customized-tooltip>" + formatted(*parts) + "</customized-tooltip>"


def zone_box(x: int, y: int, w: int, h: int) -> str:
    """px -> Tableau's 0..100000 grid, rounding the edges (not the sizes) so neighbours never overlap."""
    x0, y0, x1, y1 = (round(x * U / W), round(y * U / H), round((x + w) * U / W), round((y + h) * U / H))
    return f'x="{x0}" y="{y0}" w="{x1 - x0}" h="{y1 - y0}"'


def assemble(datasource: str, actions: str, worksheets: str, dashboard: str, windows: str) -> str:
    return (HEADER + "  <datasources>\n" + datasource + "  </datasources>\n  <actions>\n" + actions
            + "  </actions>\n  <worksheets>\n" + worksheets + "  </worksheets>\n  <dashboards>\n"
            + dashboard + "  </dashboards>\n" + windows + "</workbook>\n")


class Kit:
    """One workbook's data source: its base columns, calculated fields, fixed instances and colour palettes.

    base:      column -> (datatype, role, type, caption, default format)
    inst_base: key -> (column, derivation, instance name, type) for base-column instances
    palettes:  colour-flag calc -> [(value, colour)]
    """

    def __init__(self, ds: str, ds_caption: str, base: dict[str, Any]) -> None:
        self.ds, self.ds_caption, self.base = ds, ds_caption, base
        self.calcs: dict[str, dict[str, object]] = {}
        self.inst_base: dict[str, tuple[str, str, str, str]] = {}
        self.palettes: dict[str, list[tuple[str, str]]] = {}

    def calc(self, name: str, caption: str, datatype: str, role: str, type_: str, formula: str, fmt: str = "",
             tc: bool = False) -> None:
        self.calcs[name] = dict(caption=caption, datatype=datatype, role=role, type=type_, formula=formula, fmt=fmt,
                                tc=tc)

    def inst(self, key: str) -> tuple[str, str, str, str]:
        """(column, derivation, instance name, type) for a base key or a calculated field name."""
        if key in self.inst_base:
            return self.inst_base[key]
        c = self.calcs[key]
        if c["role"] == "dimension":
            return key, "None", f"none:{key}:nk", "nominal"
        return key, "User", f"usr:{key}:{'qk' if c['type'] == 'quantitative' else 'nk'}", str(c["type"])

    def ref(self, key: str) -> str:
        return f"[{self.ds}].[{self.inst(key)[2]}]"

    def field(self, key: str) -> str:
        return f"&lt;{self.ref(key)}&gt;"

    def deps_of(self, columns: set[str]) -> list[str]:
        """Every base/calculated column the given columns need, dependencies included, in a stable order."""
        seen: list[str] = []

        def visit(name: str) -> None:
            if name in seen:
                return
            seen.append(name)
            if name in self.calcs:
                for m in re.findall(r"\[([^\]]+)\]", str(self.calcs[name]["formula"])):
                    if m in self.calcs or m in self.base:
                        visit(m)

        for c in sorted(columns):
            visit(c)
        return [n for n in [*self.base, *self.calcs] if n in seen]

    def column_xml(self, name: str) -> str:
        if name in self.calcs:
            c = self.calcs[name]
            fmt = f" default-format='{esc(str(c['fmt']))}'" if c["fmt"] else ""
            tc = "<table-calc ordering-type='Rows' />" if c.get("tc") else ""
            return (f"<column caption='{esc(str(c['caption']))}' datatype='{c['datatype']}' name='[{name}]' "
                    f"role='{c['role']}' type='{c['type']}'{fmt}>"
                    f"<calculation class='tableau' formula='{esc(str(c['formula']))}'>{tc}</calculation></column>")
        dt, role, typ, cap, dfmt = self.base[name]
        f = f" default-format='{esc(dfmt)}'" if dfmt else ""
        return f"<column caption='{esc(cap)}' datatype='{dt}' name='[{name}]' role='{role}' type='{typ}'{f} />"

    def instance_xml(self, key: str) -> str:
        col, der, name, typ = self.inst(key)
        return f"<column-instance column='[{col}]' derivation='{der}' name='[{name}]' pivot='key' type='{typ}' />"

    def palette_xml(self, key: str, qualified: bool) -> str:
        f = self.ref(key) if qualified else f"[{self.inst(key)[2]}]"
        maps = "".join(f"<map to='{c}'><bucket>&quot;{esc(v)}&quot;</bucket></map>" for v, c in self.palettes[key])
        return f"<encoding attr='color' field='{f}' type='palette'>{maps}</encoding>"

    def sheet(self, name: str, *, used: list[str], mark: str, encodings: str, rows: str = "", cols: str = "",
              title: str = "", subtitle: str = "", tooltip: str = "", label: str = "", palette: str = "",
              filters: str = "", sort: str = "", slices: str = "", axis_hide: str = "", mark_style: str = "",
              table_bg: str = "", cell_fmt: str = "", label_fmt: str = "", reflines: str = "") -> str:
        """One <worksheet>. `used` = column keys the sheet uses (base keys or calculated names)."""
        columns = {self.inst(k)[0] for k in used}
        dep = "".join(self.column_xml(n) for n in self.deps_of(columns)) + "".join(self.instance_xml(k) for k in used)
        head = ""
        if title:
            head = ("<layout-options><title><formatted-text>" + run(esc(title), INK, "Tableau Semibold", 13)
                    + (NL + run(esc(subtitle), MUTED, "Tableau Book", 9) if subtitle else "")
                    + "</formatted-text></title></layout-options>")
        style = ""
        if table_bg:
            style = (f"<style><style-rule element='table'><format attr='background-color' value='{table_bg}' />"
                     "</style-rule></style>")
        elif mark != "Text":
            pal = f"<style-rule element='mark'>{palette}</style-rule>" if palette else ""
            style = ("<style>" + pal + axis_hide + CHART_STYLE.format(cellfmt=cell_fmt, labelfmt=label_fmt) + "</style>")
        return (
            f"    <worksheet name='{esc(name)}'>\n      {head}\n      <table>\n        <view>\n"
            f"          <datasources><datasource caption='{self.ds_caption}' name='{self.ds}' /></datasources>\n"
            f"          <datasource-dependencies datasource='{self.ds}'>{dep}</datasource-dependencies>\n"
            f"          {filters}{sort}{slices}<aggregation value='true' />\n        </view>\n        {style}\n"
            "        <panes>\n          <pane selection-relaxation-option='selection-relaxation-allow'>\n"
            f"            <view><breakdown value='auto' /></view>\n            <mark class='{mark}' />\n"
            f"            <encodings>{encodings}</encodings>{reflines}{tooltip}{label}\n"
            f"            <style><style-rule element='mark'>{mark_style}</style-rule></style>\n"
            f"          </pane>\n        </panes>\n        <rows>{rows}</rows>\n        <cols>{cols}</cols>\n"
            "      </table>\n    </worksheet>\n")

    def status_sheet(self, name: str, calc: str) -> str:
        """Header status line (right-aligned text from one string calc). Name it "KPI ..." so no filter action reaches it."""
        return self.sheet(
            name, used=[calc], mark="Text", encodings=f"<text column='{self.ref(calc)}' />",
            label="<customized-label>" + formatted(run(self.field(calc), INK, "Tableau Semibold", 9))
            + "</customized-label>", table_bg=CANVAS,
            mark_style="<format attr='mark-labels-show' value='true' /><format attr='mark-labels-cull' value='false' />"
                       "<format attr='mark-labels-mode' value='all' /><format attr='text-align' value='right' />")

    def kpi_sheet(self, name: str, value: str, label: str, context: list[str], extra: list[str],
                  label_field: str = "") -> str:
        """A KPI card: big value, label, grey context line. `label_field` takes the label from a calc (a card whose
        title is decided per build, e.g. DSO vs average days past due); it must also be listed in `extra`."""
        keys = [value, *extra]
        enc = "".join(f"<text column='{self.ref(k)}' />" for k in keys)
        title = self.field(label_field) if label_field else esc(label)
        lab = ("<customized-label>" + formatted(
            lines(run(self.field(value), INK, "Tableau Bold", 26), run(title, INK, "Tableau Semibold", 10),
                  run("".join(context), MUTED, "Tableau Book", 9))) + "</customized-label>")
        return self.sheet(name, used=keys, mark="Text", encodings=enc, label=lab, table_bg="#ffffff",
                          mark_style="<format attr='mark-labels-show' value='true' />"
                                     "<format attr='mark-labels-cull' value='false' />"
                                     "<format attr='mark-labels-mode' value='all' /><format attr='text-align' value='left' />")

    def bar_label(self, key: str, size: int = 10) -> str:
        return "<customized-label>" + formatted(run(self.field(key), INK, "Tableau Book", size)) + "</customized-label>"

    def hide_axis(self, scope: str, key: str) -> str:
        return (f"<style-rule element='axis'><format attr='display' class='0' field='{self.ref(key)}' "
                f"scope='{scope}' value='false' /></style-rule>")

    def month_fmt(self, key: str = "month") -> str:
        """'Mar 26' instead of 'March 2026': custom date formats are written with a leading '*'."""
        return f"<format attr='text-format' field='{self.ref(key)}' value='*mmm yy' />"

    def spark_calc(self, name: str, caption: str, expr: str) -> None:
        """The plotted sparkline series: the aggregate `expr` minus its lowest point in the window. Tableau's automatic
        axis starts at zero, which flattens a line far from zero; shifted, zero is the line's own minimum, so the
        shape fills the strip. WINDOW_MIN is a table calc like LOOKUP (same <table-calc ordering-type='Rows' />)."""
        self.calc(name, caption, "real", "measure", "quantitative", f"{expr} - WINDOW_MIN({expr})", tc=True)

    def spark_sheet(self, name: str, *, month: str, plot: str, value: str, color_flag: str, used: list[str],
                    filters: str = "", tip: str = "") -> str:
        """A KPI sparkline: one slate line over a continuous month axis, both axes hidden, no gridlines or headers.
        `plot` is a spark_calc series (own y-axis per card: never compare heights across cards); `value` the real
        measure, shown in the tooltip. `month` must be a continuous Month-Trunc instance (tmn:...:qk, as Desktop
        saves it); `color_flag` a one-value palette calc. The null indicator is off (the growth line's first month
        has no prior month): show-null-value-warning, as in Tableau's World Indicators sample."""
        enc = f"<color column='{self.ref(color_flag)}' /><tooltip column='{self.ref(value)}' />"
        no_null = ("<style-rule element='table'><format attr='show-null-value-warning' value='false' /></style-rule>"
                   "<style-rule element='zeroline'><format attr='line-visibility' value='off' /></style-rule>")
        return self.sheet(name, used=[month, plot, value, color_flag, *used], mark="Line", encodings=enc,
                          rows=self.ref(plot), cols=self.ref(month), filters=filters, tooltip=tip,
                          palette=self.palette_xml(color_flag, True),
                          axis_hide=self.hide_axis("rows", plot) + self.hide_axis("cols", month) + no_null)


SPARK_PX, CARD_INNER = 36, 8  # sparkline strip height; card and child padding (8 + 8 = the 16px card inset)


def kpi_card(x: int, y: int, w: int, h: int, ids: tuple[int, int, int], kpi: str, spark: str) -> str:
    """A KPI card as Desktop saves one with a mini chart (templates/finance_close.twb, zone 80): a vertical flow
    container carrying the card border, the KPI text sheet, then the sparkline sheet at a fixed pixel height."""
    cid, kid, sid = ids
    child = (f"<zone-style><format attr='border-style' value='none' /><format attr='margin' value='0' />"
             f"<format attr='padding' value='{CARD_INNER}' /><format attr='background-color' value='{CARD}' /></zone-style>")
    box = (f"<zone-style><format attr='border-color' value='{BORDER}' /><format attr='border-style' value='solid' />"
           f"<format attr='border-width' value='1' /><format attr='margin' value='0' />"
           f"<format attr='padding' value='{CARD_INNER}' /><format attr='background-color' value='{CARD}' /></zone-style>")
    ih = h - 2 * CARD_INNER
    return (f'<zone {zone_box(x, y, w, h)} id="{cid}" param="vert" type-v2="layout-flow">'
            f'<zone {zone_box(x + CARD_INNER, y + CARD_INNER, w - 2 * CARD_INNER, ih - SPARK_PX)} id="{kid}" '
            f'name="{esc(kpi)}" show-title="false">{child}</zone>'
            f'<zone {zone_box(x + CARD_INNER, y + CARD_INNER + ih - SPARK_PX, w - 2 * CARD_INNER, SPARK_PX)} '
            f'fixed-size="{SPARK_PX}" is-fixed="true" id="{sid}" name="{esc(spark)}" show-title="false">{child}</zone>'
            f"{box}</zone>")


def status_zone(x: int, y: int, w: int, name: str, zone_id: int = 20) -> str:
    """Dashboard zone for a status sheet, 22 px high, under the header legend."""
    return f'<zone {zone_box(x, y, w, 22)} id="{zone_id}" name="{esc(name)}" show-title="false">' + PLAIN + "</zone>"
