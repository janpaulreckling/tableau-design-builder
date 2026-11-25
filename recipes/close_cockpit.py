"""Build close_cockpit.twb: the close dashboard in a 'cockpit' layout (dark sidebar, icon KPI cards
with daily sparklines, question-titled panels with ring/pie shares, ranked bars and compact tables).

Design pattern inspired by a public Tableau 'cockpit'-style dashboard the user supplied as a
screenshot; no workbook, text or assets from it are reused. Builds on recipes/close_v9.py.

Run: uv run python recipes/close_cockpit.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
import close_v9 as V  # noqa: E402

from tdb import twb_build  # noqa: E402  (close_v9 put src/ on sys.path)

OUT = V.ROOT / "work" / "cockpit" / "close_cockpit.twb"
W, H = 1280, 860
U = 100000
SIDEBAR, SIDE_INK, SIDE_MUTED, SIDE_ACTIVE = "#2B3440", "#FFFFFF", "#AAB4C3", "#3A4656"
INK, MUTED, BORDER, CANVAS = "#0F172A", "#64748B", "#E5E7EB", "#F4F6F9"
GREEN, RED, SPARK = "#16A34A", "#DC2626", "#CBD5E1"
# unified palette (user spec): auto-matched / tier bars dark slate navy, needs review slate blue-gray,
# unmatched burnt orange, SLA breach crimson. Aging is a one-hue violet ramp, light -> dark: orange,
# red and green collapse onto one olive axis for red-green colour blindness, so a warm aging ramp
# looked like Unmatched / Blocked / Ready. Every step keeps OKLab distance >= 8.9 (x100) to the
# status colours under normal, protan, deutan and tritan vision; steps differ by >= 9.9.
C_AUTO, C_REVIEW, C_UNM = "#2B3A4A", "#5C6F82", "#D9531E"
C_AGE = {"0-3 days": "#CCA0FD", "4-7 days": "#B07BE6", "8-14 days": "#915DC5", "15+ days": "#5F3487"}
DS = "federated.cash"
Q = "&quot;"
REVIEW_STATUSES = ["Matched, needs review", "Unmatched"]

DERIV = {"none": "None", "sum": "Sum", "usr": "User", "tdy": "Day-Trunc", "avg": "Avg", "min": "Min", "max": "Max",
         "cnt": "Count"}
TYPE = {"nk": "nominal", "qk": "quantitative", "ok": "ordinal"}

COCKPIT_CALCS = [
    *[(f"Calc_z{i}", f"Column {i}", "real", "measure", "quantitative", "MIN(0.0)", f"usr:Calc_z{i}:qk") for i in range(1, 12)],
    ("Calc_rest", "Rest of payments", "real", "measure", "quantitative", "1 - [Calc_share]", "usr:Calc_rest:qk", "p0%"),
    ("Calc_reason_share", "Share of cash at stake", "real", "measure", "quantitative",
     f"SUM([amount_usd]) / MIN({{FIXED : SUM(IIF([status]&lt;&gt;{Q}Auto-matched{Q},[amount_usd],0))}})",
     "usr:Calc_reason_share:qk", "p0.0%"),
    ("Calc_cash_k_row", "Cash (K)", "string", "measure", "nominal",
     f"{Q}${Q} + STR(ROUND(SUM([amount_usd]) / 1000, 1)) + {Q}K{Q}", "usr:Calc_cash_k_row:nk"),
    ("Calc_status_label", "Status label", "string", "dimension", "nominal",
     f"IF [status] = {Q}Matched, needs review{Q} THEN {Q}Needs review{Q} ELSE [status] END", "none:Calc_status_label:nk"),
    ("Calc_tier_label", "Tier label", "string", "measure", "nominal",
     f"STR(SUM([Number of Records])) + IIF(SUM([Number of Records]) = 1, {Q} payment  ·  ${Q}, {Q} payments  ·  ${Q}) + STR(ROUND(SUM([amount_usd]) / 1000, 1)) + {Q}K  ·  {Q}"
     # open items in the tier: a click lists exactly these, so '0 open' explains an empty list
     f" + STR(SUM(IIF([status] &lt;&gt; {Q}Auto-matched{Q}, 1, 0))) + {Q} open{Q}",
     "usr:Calc_tier_label:nk"),
    ("Calc_age_tag", "Age tag", "string", "measure", "nominal", f"{Q}·  {Q} + STR(MAX([age_days])) + {Q} d{Q}",
     "usr:Calc_age_tag:nk"),
    ("Calc_sla_flag", "SLA flag", "string", "measure", "nominal",
     f"IF MAX([age_days]) &gt; 7 THEN {Q}  past SLA{Q} ELSE {Q}{Q} END", "usr:Calc_sla_flag:nk"),
    ("Calc_sla7", "SLA days", "integer", "measure", "quantitative", "MIN(7)", "usr:Calc_sla7:qk"),
    ("Calc_k_share_review", "Share of cash awaiting review", "real", "measure", "quantitative",
     f"MIN({{FIXED : SUM(IIF([status]&lt;&gt;{Q}Auto-matched{Q},[amount_usd],0))}}) / MIN({{FIXED : SUM([amount_usd])}})",
     "usr:Calc_k_share_review:qk", "p0.0%"),
]


CALCS = {c[0]: c for c in COCKPIT_CALCS}


def u(x: float, y: float, w: float, h: float) -> str:
    return f'x="{round(x * U / W)}" y="{round(y * U / H)}" w="{round(w * U / W)}" h="{round(h * U / H)}"'


def zstyle(bg: str | None = "#FFFFFF", pad: int = 0, border: bool = False) -> str:
    b = (f"<format attr='border-color' value='{BORDER}' /><format attr='border-style' value='solid' />"
         f"<format attr='border-width' value='1' />") if border else "<format attr='border-style' value='none' />"
    bgf = f"<format attr='background-color' value='{bg}' />" if bg else ""
    return f"<zone-style>{b}<format attr='margin' value='0' /><format attr='padding' value='{pad}' />{bgf}</zone-style>"


def run(text: str, size: int, color: str, font: str = "Tableau Book") -> str:
    return f"<run fontcolor='{color}' fontname='{font}' fontsize='{size}'>{text}</run>"


NL = "<run>Æ&#10;</run>"


def ref(inst: str) -> str:
    return f"&lt;[{DS}].[{inst}]&gt;"


class Book:
    """Text-level editor for the workbook: column definitions, new worksheets, windows."""

    def __init__(self, text: str) -> None:
        self.text = text
        ws0 = text.index("<worksheets>")
        self.ds = text[:ws0]

    def coldef(self, field: str) -> str:
        # calculated column (with formula) or raw column, copied from the datasource
        m = re.search(r"<column [^>]*name='\[%s\]'[^>]*>\s*<calculation[^>]*>(?:</calculation>)?\s*</column>" % re.escape(field),
                      self.ds, re.S)
        if not m:
            m = re.search(r"<column [^>]*name='\[%s\]'[^>]*/>" % re.escape(field), self.ds)
        if not m:
            raise SystemExit(f"no column definition for {field}")
        return m.group(0)

    def deps(self, insts: list[str]) -> str:
        fields, out = [], []
        for inst in insts:
            if inst == ":Measure Names":
                continue
            kind, field, t = inst.split(":")
            if field not in fields:
                fields.append(field)
                out.append(self.coldef(field))
        for inst in insts:
            if inst == ":Measure Names":
                continue
            kind, field, t = inst.split(":")
            out.append(f"<column-instance column='[{field}]' derivation='{DERIV[kind]}' name='[{inst}]' pivot='key' "
                       f"type='{TYPE[t]}' />")
        return f"<datasource-dependencies datasource='{DS}'>{''.join(out)}</datasource-dependencies>"

    def add_calcs(self, calcs: list[tuple[str, ...]]) -> None:
        anchor = re.search(r"<column [^>]*name='\[Calc_age\]'[^>]*>.*?</column>", self.text[: self.text.index("<worksheets>")], re.S)
        assert anchor
        new = "".join(V.coldef(c) for c in calcs if f"name='[{c[0]}]'" not in self.ds)
        self.text = self.text[: anchor.end()] + new + self.text[anchor.end():]
        self.ds = self.text[: self.text.index("<worksheets>")]

    def add_sheet(self, name: str, xml: str) -> None:
        if f"<worksheet name='{name}'>" in self.text:
            self.text = re.sub(r"<worksheet name='%s'>.*?</worksheet>" % re.escape(name), lambda _: xml, self.text,
                               count=1, flags=re.S)
            return
        self.text = self.text.replace("</worksheets>", xml + "</worksheets>", 1)
        win = (f"<window class='worksheet' hidden='true' name='{name}'><cards><edge name='left'><strip size='160'>"
               f"<card type='pages' /><card type='filters' /><card type='marks' /></strip></edge></cards></window>")
        self.text = re.sub(r"(<windows[^>]*>)", lambda m: m.group(1) + win, self.text, count=1)


QUIET = ("<style-rule element='gridline'><format attr='line-visibility' value='off' /></style-rule>"
         "<style-rule element='zeroline'><format attr='line-visibility' value='off' /></style-rule>"
         "<style-rule element='table-div'><format attr='line-visibility' scope='rows' value='off' />"
         "<format attr='line-visibility' scope='cols' value='off' /></style-rule>"
         "<style-rule element='header'><format attr='border-style' value='none' /></style-rule>"
         "<style-rule element='worksheet'><format attr='display-field-labels' scope='rows' value='false' />"
         "<format attr='display-field-labels' scope='cols' value='false' /></style-rule>"
         f"<style-rule element='cell'><format attr='font-family' value='Tableau Book' /><format attr='font-size' value='10' />"
         f"<format attr='color' value='{INK}' /></style-rule>"
         f"<style-rule element='label'><format attr='font-family' value='Tableau Book' /><format attr='font-size' value='10' />"
         f"<format attr='color' value='{INK}' /></style-rule>"
         "<style-rule element='table'><format attr='background-color' value='#FFFFFF' /></style-rule>")


def hide_axes(fields: list[tuple[str, str]]) -> str:
    return "<style-rule element='axis'>" + "".join(
        f"<format attr='display' class='0' field='[{DS}].[{f}]' scope='{scope}' value='false' />" for f, scope in fields
    ) + "</style-rule>"


def header_width(widths: dict[str, int], size: int = 9) -> str:
    """Fixed row-header widths (px) so labels are not truncated."""
    return ("<style-rule element='header'>" + "".join(
        f"<format attr='width' field='[{DS}].[{f}]' value='{w}' />" for f, w in widths.items())
        + f"<format attr='font-size' value='{size}' /></style-rule>")


def tiny_header(field: str) -> str:
    """Collapse a row header (labels are drawn in their own text column instead)."""
    return (f"<style-rule element='header'><format attr='width' field='[{DS}].[{field}]' scope='rows' value='1' />"
            f"<format attr='color' value='#FFFFFF' /><format attr='font-size' value='1' /></style-rule>")


def fixed_range(inst: str, hi: float, scope: str = "cols") -> str:
    return (f"<encoding attr='space' class='0' field='[{DS}].[{inst}]' field-type='quantitative' max='{float(hi)}' "
            f"min='0.0' range-type='fixed' scope='{scope}' type='space' />")


def status_filter(members: list[str]) -> str:
    g = "".join(f"<groupfilter function='member' level='[none:status:nk]' member='{Q}{m}{Q}' />" for m in members)
    return (f"<filter class='categorical' column='[{DS}].[none:status:nk]'><groupfilter function='union' "
            f"user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate'>{g}</groupfilter></filter>")


def measure_names_filter(insts: list[str]) -> str:
    g = "".join(f"<groupfilter function='member' level='[:Measure Names]' member='{Q}[{DS}].[{i}]{Q}' />" for i in insts)
    return (f"<filter class='categorical' column='[{DS}].[:Measure Names]'><groupfilter function='union' "
            f"user:op='manual'>{g}</groupfilter></filter>")


def worksheet(book: Book, name: str, insts: list[str], rows: str, cols: str, mark: str, encodings: str,
              style: str = "", view_extra: str = "", pane_extra: str = "", labels: bool = True,
              mark_style: str = "", slices: list[str] | None = None, axis_panes: list[tuple[str, ...]] | None = None,
              axis: str = "x") -> str:
    """axis_panes: one extra pane per concatenated measure: (measure-instance, mark, encodings) - each pane
    gets its own label, the way Tableau writes concatenated axes (pane x-axis-name=...)."""
    sl = "".join(f"<column>[{DS}].[{s}]</column>" for s in (slices or []))
    extra = "".join(
        f"<pane id='{i + 2}' selection-relaxation-option='selection-relaxation-allow' {axis}-axis-name='[{DS}].[{m}]'"
        f"{(' ' + p[5]) if len(p) > 5 else ''}>"
        f"<view><breakdown value='auto' /></view><mark class='{mk}' /><encodings>{enc}</encodings>"
        + (f"<customized-label><formatted-text>{p[3]}</formatted-text></customized-label>" if len(p) > 3 else "")
        + f"<style><style-rule element='mark'><format attr='mark-labels-show' value='{'false' if mk in ('Pie', 'Circle') else 'true'}' />"
        f"<format attr='mark-labels-cull' value='false' />{(p[4] if len(p) > 4 else mark_style)}</style-rule></style></pane>"
        for i, p in enumerate(axis_panes or []) for (m, mk, enc) in [p[:3]])
    return (
        f"<worksheet name='{name}'><table><view><datasources><datasource caption='cash_items' name='{DS}' /></datasources>"
        f"{book.deps(insts)}{view_extra}{f'<slices>{sl}</slices>' if sl else ''}<aggregation value='true' /></view>"
        f"<style>{QUIET}{style}</style><panes><pane selection-relaxation-option='selection-relaxation-allow'>"
        f"<view><breakdown value='auto' /></view><mark class='{mark}' /><encodings>{encodings}</encodings>{pane_extra}"
        f"<style><style-rule element='mark'><format attr='mark-labels-show' value='{'true' if labels else 'false'}' />"
        f"<format attr='mark-labels-cull' value='false' />{mark_style}</style-rule></style></pane>{extra}</panes>"
        f"<rows>{rows}</rows><cols>{cols}</cols></table></worksheet>"
    )


def f_(inst: str) -> str:
    return f"[{DS}].[{inst}]"


STATUS_PALETTE = (f"<encoding attr='color' field='[{DS}].[none:status:nk]' type='palette'>"
                  f"<map to='{C_AUTO}'><bucket>{Q}Auto-matched{Q}</bucket></map>"
                  f"<map to='{C_REVIEW}'><bucket>{Q}Matched, needs review{Q}</bucket></map>"
                  f"<map to='{C_UNM}'><bucket>{Q}Unmatched{Q}</bucket></map></encoding>")


def build_sheets(book: Book) -> None:
    book.add_calcs(COCKPIT_CALCS)
    mn = (f"<encoding attr='color' field='[:Measure Names]' type='palette'>"
          f"<map to='{C_AUTO}'><bucket>{Q}[{DS}].[usr:Calc_share:qk]{Q}</bucket></map>"
          f"<map to='#E5E7EB'><bucket>{Q}[{DS}].[usr:Calc_rest:qk]{Q}</bucket></map></encoding>")
    anchor = "<style><style-rule element='mark'>"
    i = book.text.index(anchor)
    assert i < book.text.index("<worksheets>")
    book.text = book.text[: i + len(anchor)] + mn + book.text[i + len(anchor):]
    book.ds = book.text[: book.text.index("<worksheets>")]
    # ---- sparklines (daily, November) for the four KPI cards
    sparks = {"Spark rate": "usr:Calc_rate:qk", "Spark cash": "sum:amount_usd:qk",
              "Spark review": "usr:Calc_review:qk", "Spark review cash": "usr:Calc_review_usd:qk"}
    for name, meas in sparks.items():
        xml = worksheet(
            book, name, ["tdy:cash_date:qk", meas, "none:status:nk", "sum:Number of Records:qk", "usr:Calc_auto:qk"],
            rows=f_(meas), cols=f_("tdy:cash_date:qk"), mark="Area", encodings="", labels=False,
            style=hide_axes([("tdy:cash_date:qk", "cols"), (meas, "rows")])
            + f"<style-rule element='mark'><format attr='mark-color' value='{SPARK}' /></style-rule>",
        )
        book.add_sheet(name, xml)

    # ---- P1: one sheet, five concatenated zero-axes: pie | share | payments | cash | avg age
    z = [f"usr:Calc_z{i}:qk" for i in range(1, 6)]
    status_sort = (f"<sort class='manual' column='[{DS}].[none:Calc_status_label:nk]' direction='ASC'><dictionary>"
                   f"<bucket>{Q}Auto-matched{Q}</bucket><bucket>{Q}Needs review{Q}</bucket>"
                   f"<bucket>{Q}Unmatched{Q}</bucket></dictionary></sort>")
    book.add_sheet("Status panel", worksheet(
        book, "Status panel", ["none:Calc_status_label:nk", "usr:Calc_z6:qk", "none:Calc_status_short:nk", *z, "usr:Calc_share:qk", "usr:Calc_rest:qk", ":Measure Names",
                               "sum:Number of Records:qk", "sum:amount_usd:qk", "avg:age_days:qk", "usr:Calc_cash_k_row:nk"],
        rows=f_("none:Calc_status_label:nk"), cols="(" + " + ".join(f_(c) for c in [z[0], z[0], z[1], z[2], z[3], z[4]]) + ")",
        mark="Automatic", encodings="",
        labels=False,
        view_extra=measure_names_filter(["usr:Calc_share:qk", "usr:Calc_rest:qk"]) + status_sort,
        slices=[":Measure Names"],
        style=hide_axes([(c, "cols") for c in [*z, "usr:Calc_z6:qk"]]).replace(
            "</style-rule>",
            f"<format attr='display' class='1' field='[{DS}].[{z[0]}]' scope='cols' value='false' />"
            f"<encoding attr='space' class='1' field='[{DS}].[{z[0]}]' field-type='quantitative' fold='true' "
            f"scope='cols' synchronized='true' type='space' /></style-rule>", 1)
        + (f"<style-rule element='mark'><encoding attr='color' field='[:Measure Names]' type='palette'>"
           f"<map to='{C_AUTO}'><bucket>{Q}[{DS}].[usr:Calc_share:qk]{Q}</bucket></map>"
           f"<map to='#E5E7EB'><bucket>{Q}[{DS}].[usr:Calc_rest:qk]{Q}</bucket></map></encoding></style-rule>")
        + header_width({"none:Calc_status_label:nk": 94}),
        axis_panes=[
            (z[0], "Pie", f"<color column='[{DS}].[:Measure Names]' /><wedge-size column='[{DS}].[Multiple Values]' />", "",
             "<format attr='size' value='1.3' />"),
            (z[0], "Circle", "", "",
             "<format attr='size' value='0.8' /><format attr='mark-color' value='#FFFFFF' />", "x-index='1'"),
            (z[1], "Text", f"<text column='[{DS}].[usr:Calc_share:qk]' />",
             run(ref("usr:Calc_share:qk"), 12, INK, "Tableau Semibold")),
            (z[2], "Text", f"<text column='[{DS}].[sum:Number of Records:qk]' />",
             run(ref("sum:Number of Records:qk"), 11, INK) + NL + run("payments", 8, MUTED)),
            (z[3], "Text", f"<text column='[{DS}].[usr:Calc_cash_k_row:nk]' />",
             run(ref("usr:Calc_cash_k_row:nk"), 11, INK) + NL + run("cash", 8, MUTED)),
            (z[4], "Text", f"<text column='[{DS}].[avg:age_days:qk]' />",
             run(ref("avg:age_days:qk"), 11, INK) + NL + run("avg age", 8, MUTED)),
        ],
    ).replace("<style-rule element='cell'><format attr='font-family'",
              f"<style-rule element='cell'><format attr='text-format' field='[{DS}].[sum:amount_usd:qk]' value='c\"$\"#,##0' />"
              f"<format attr='text-format' field='[{DS}].[avg:age_days:qk]' value='n#,##0.0\" d\"' /><format attr='font-family'", 1))

    # ---- P4: match tiers - daily sparkline per tier + payments / cash bars
    tier_sort = (f"<sort class='manual' column='[{DS}].[none:match_tier:nk]' direction='ASC'><dictionary>"
                 f"<bucket>{Q}Tier 1 · Exact{Q}</bucket><bucket>{Q}Tier 2 · Fuzzy{Q}</bucket>"
                 f"<bucket>{Q}Tier 3 · One-to-many{Q}</bucket><bucket>{Q}Not matched{Q}</bucket></dictionary></sort>")
    book.add_sheet("Tier spark", worksheet(
        book, "Tier spark", ["none:match_tier:nk", "tdy:cash_date:qk", "sum:Number of Records:qk"],
        rows=f_("none:match_tier:nk"), cols=f_("tdy:cash_date:qk"), mark="Area", encodings="", labels=False,
        view_extra=tier_sort,
        style=hide_axes([("tdy:cash_date:qk", "cols"), ("sum:Number of Records:qk", "rows")]).replace(
            "</style-rule>", f"<encoding attr='space' class='0' field='[{DS}].[sum:Number of Records:qk]' "
            f"field-type='quantitative' range-type='independent' scope='rows' type='space' /></style-rule>", 1)
        + f"<style-rule element='mark'><format attr='mark-color' value='{SPARK}' /></style-rule>"
        + f"<style-rule element='header'><format attr='width' field='[{DS}].[none:match_tier:nk]' scope='rows' value='1' />"
          f"<format attr='color' value='#FFFFFF' /><format attr='font-size' value='1' /></style-rule>",
    ).replace(f"<rows>{f_('none:match_tier:nk')}</rows>",
              f"<rows>({f_('none:match_tier:nk')} / {f_('sum:Number of Records:qk')})</rows>"))
    book.add_sheet("Tier bars", worksheet(
        book, "Tier bars", ["none:match_tier:nk", "sum:Number of Records:qk", "sum:amount_usd:qk", "usr:Calc_tier_label:nk",
                            "none:status:nk"],
        rows=f_("none:match_tier:nk"), cols=f_("sum:Number of Records:qk"), mark="Bar",
        encodings=f"<text column='[{DS}].[usr:Calc_tier_label:nk]' />",
        pane_extra="<customized-label><formatted-text>" + run(ref("usr:Calc_tier_label:nk"), 10, INK) + "</formatted-text></customized-label>",
        view_extra=tier_sort,
        style=hide_axes([("sum:Number of Records:qk", "cols")]).replace(
            "</style-rule>", fixed_range("sum:Number of Records:qk", 110) + "</style-rule>", 1)  # room for the longer label
        + header_width({"none:match_tier:nk": 150}, 10)
        + f"<style-rule element='mark'><format attr='mark-color' value='{C_AUTO}' /></style-rule>",
        mark_style="<format attr='size' value='0.45' />",
    ))

    # ---- P5: largest open items - one amount bar per item, label: amount · age, red flag past the 7-day SLA
    book.add_sheet("Open items bars", worksheet(
        book, "Open items bars", ["none:exception_reason:nk", "none:Calc_ref:nk", "none:status:nk", "sum:amount_usd:qk",
                                  "usr:Calc_age_tag:nk", "usr:Calc_sla_flag:nk", "none:source_id:nk", "usr:Calc_z3:qk"],
        rows=f"{f_('none:exception_reason:nk')} / {f_('none:Calc_ref:nk')}",
        cols=f"({f_('sum:amount_usd:qk')} + {f_('usr:Calc_z3:qk')})", mark="Bar",
        encodings=f"<color column='[{DS}].[none:status:nk]' /><lod column='[{DS}].[none:source_id:nk]' />",
        labels=False,
        axis_panes=[
            ("sum:amount_usd:qk", "Bar", f"<color column='[{DS}].[none:status:nk]' /><lod column='[{DS}].[none:source_id:nk]' />",
             "", "<format attr='size' value='0.5' /><format attr='mark-labels-show' value='false' />"),
            ("usr:Calc_z3:qk", "Text", f"<text column='[{DS}].[sum:amount_usd:qk]' /><text column='[{DS}].[usr:Calc_age_tag:nk]' />"
             f"<text column='[{DS}].[usr:Calc_sla_flag:nk]' /><lod column='[{DS}].[none:source_id:nk]' />",
             run(ref("sum:amount_usd:qk"), 9, INK) + run("  " + ref("usr:Calc_age_tag:nk"), 9, MUTED)
             + run(ref("usr:Calc_sla_flag:nk"), 9, RED, "Tableau Semibold"),
             "<format attr='text-align' value='left' />"),
        ],
        view_extra=status_filter(REVIEW_STATUSES)
        + f"<sort class='computed' column='[{DS}].[none:exception_reason:nk]' direction='DESC' using='[{DS}].[sum:amount_usd:qk]' />"
          f"<sort class='computed' column='[{DS}].[none:Calc_ref:nk]' direction='DESC' using='[{DS}].[sum:amount_usd:qk]' />",
        slices=["none:status:nk"],
        style=header_width({"none:exception_reason:nk": 140, "none:Calc_ref:nk": 74})
        + hide_axes([("sum:amount_usd:qk", "cols"), ("usr:Calc_z3:qk", "cols")]).replace(
            "</style-rule>", fixed_range("sum:amount_usd:qk", 8000) + "</style-rule>", 1)
        + f"<style-rule element='mark'>{STATUS_PALETTE}</style-rule>"
          f"<style-rule element='cell'><format attr='text-format' field='[{DS}].[sum:amount_usd:qk]' value='c\"$\"#,##0' /></style-rule>",
        mark_style="<format attr='size' value='0.5' />",
    ))


def restyle_existing(book: Book, bg: bool = False) -> None:
    t = book.text

    def head(icon: str, label: str, value: str, color: str = INK) -> str:
        if bg:  # icon and label are part of the background image
            return run(value, 22, color, "Tableau Bold")
        return run(icon + " ", 13, MUTED) + run(label, 10, INK) + NL + run(value, 20, color, "Tableau Bold")

    def kpi(name: str, icon: str, label: str, value: str, value_color: str, delta: str, delta_color: str) -> None:
        nonlocal t
        m = re.search(r"<worksheet name='%s'>.*?</worksheet>" % re.escape(name), t, re.S)
        assert m
        ws = V.set_label(m.group(0), head(icon, label, value, value_color) + NL + run(delta, 10 if bg else 9, delta_color,
                                                                                      "Tableau Semibold"))
        t = t.replace(m.group(0), ws)

    kpi("KPI rate", "✓", "Auto-match rate", ref("usr:Calc_k_rate:qk"), INK, f"{ref('usr:Calc_k_gap:qk')} vs target", RED)
    kpi("KPI payments", "$", "Cash received", ref("usr:Calc_cash_k:nk"), INK, f"{ref('usr:Calc_k_n:qk')} payments", MUTED)
    kpi("KPI review", "◷", "Waiting for review", ref("usr:Calc_k_review:qk"), INK,
        f"{ref('usr:Calc_n_unm:qk')} unmatched · {ref('usr:Calc_n_rev:qk')} review", MUTED)
    # KPI cash gets the share-of-cash delta
    m = re.search(r"<worksheet name='KPI cash'>.*?</worksheet>", t, re.S)
    assert m
    ws = V.add_deps(m.group(0), V.coldef(CALCS['Calc_k_share_review']) + V.colinst(CALCS['Calc_k_share_review']))
    ws = ws.replace("<encodings>", f"<encodings><text column='[{DS}].[usr:Calc_k_share_review:qk]' />", 1)
    ws = V.set_label(ws, head("⚠", "Cash to review", ref("usr:Calc_k_review_usd:qk")) + NL
                     + run(f"{ref('usr:Calc_k_share_review:qk')} of cash received", 10, MUTED, "Tableau Semibold"))
    t = t.replace(m.group(0), ws)

    # reasons: semantic colours stay; label adds the share of cash at stake
    m = re.search(r"<worksheet name='Exception queue by reason'>.*?</worksheet>", t, re.S)
    assert m
    ws = V.add_deps(m.group(0), V.coldef(CALCS['Calc_reason_share']) + V.colinst(CALCS['Calc_reason_share']))
    ws = ws.replace("<encodings>", f"<encodings><text column='[{DS}].[usr:Calc_reason_share:qk]' />", 1)
    ws = V.set_label(ws, run(f"{ref('none:Calc_prefix:nk')}{ref('usr:Calc_metric:qk')}", 10, INK))
    ws = re.sub(r"(<customized-tooltip><formatted-text>.*?)(</formatted-text></customized-tooltip>)",
                lambda m: m.group(1) + NL + run(f"{ref('usr:Calc_reason_share:qk')} of cash awaiting review", 10, MUTED)
                + m.group(2), ws, count=1, flags=re.S)
    t = t.replace(m.group(0), ws)
    book.text = t


def card(zid: int, x: float, y: float, w: float, h: float) -> str:
    """White card background with a light border. Content zones are placed on top of it (absolute
    positions) - Tableau ignores child widths inside layout containers, so no containers are used."""
    return f'<zone {u(x, y, w, h)} id="{zid}" type-v2="empty">{zstyle(border=True)}</zone>'


def panel(zid: int, x: float, y: float, w: float, h: float, title: str, note: str, body: str) -> str:
    """Card + 40 px title row; `body` holds zones already positioned inside the card."""
    head = (f'<zone {u(x + 1, y + 1, w - 2, 40)} id="{zid}" type-v2="text"><formatted-text>'
            f"{run(title, 11, INK, 'Tableau Semibold')}{run('   ' + note, 9, MUTED) if note else ''}</formatted-text>"
            f"{zstyle(pad=14)}</zone>")
    return card(zid + 1, x, y, w, h) + head + body


def sheet_zone(zid: int, name: str, x: float, y: float, w: float, h: float, pad: int = 8) -> str:
    return f'<zone {u(x, y, w, h)} id="{zid}" name="{name}" show-title="false">{zstyle(pad=pad)}</zone>'


def build_dashboard(book: Book) -> None:
    t = book.text
    dm = re.search(r"<dashboard name='%s'>.*?</dashboard>" % V.DASH, t, re.S)
    assert dm
    dash = dm.group(0)
    zones_el = ET.fromstring(dash[dash.index("<zones>"):dash.index("</zones>") + len("</zones>")])

    def zone_xml(zid: str) -> str:
        el = next(z for z in zones_el.iter("zone") if z.get("id") == zid)
        el.tail = None
        return ET.tostring(el, encoding="unicode")

    side = 200
    x0, pad, gap = side + 20, 20, 16
    cw = W - x0 - pad
    # sidebar
    sidebar = (f'<zone {u(0, 0, side, H)} id="100" type-v2="empty">{zstyle(SIDEBAR)}</zone>'
               f'<zone {u(20, 28, side - 40, 90)} id="101" type-v2="text"><formatted-text>'
               f"{run('◉', 22, '#38BDF8', 'Tableau Bold')}{NL}{run('Cash Reconciliation', 10, SIDE_MUTED)}{NL}"
               f"{run('Close Cockpit', 18, SIDE_INK)}</formatted-text>{zstyle(SIDEBAR)}</zone>"
               f'<zone {u(16, 180, side - 32, 40)} id="102" type-v2="text"><formatted-text>'
               f"{run('▤   Cockpit', 11, SIDE_INK)}</formatted-text>{zstyle(SIDE_ACTIVE, 10)}</zone>"
               f'<zone {u(20, H - 120, side - 40, 100)} id="103" type-v2="text"><formatted-text>'
               f"{run('Northwind Outfitters', 9, SIDE_INK)}{NL}{run('Fictional company. Data: Stripe test mode,', 8, SIDE_MUTED)}{NL}"
               f"{run('Plaid Sandbox, Odoo ERP.', 8, SIDE_MUTED)}</formatted-text>{zstyle(SIDEBAR)}</zone>")
    header = (f'<zone {u(x0, 18, cw - 380, 64)} id="104" type-v2="text"><formatted-text>'
              f"{run('Cash reconciliation · November 2026 close', 20, INK, 'Tableau Bold')}{NL}"
              f"{run('Showing results for ', 10, MUTED)}{run('Nov 1–17, 2026', 12, INK, 'Tableau Semibold')}"
              f"{run('  ·  as of Nov 17, 2026  ·  click a bar to filter', 10, MUTED)}</formatted-text>{zstyle(None)}</zone>"
              f'<zone {u(W - pad - 370, 26, 370, 24)} id="105" type-v2="text"><formatted-text>'
              f"{run('■ ', 11, C_AUTO)}{run('Auto-matched    ', 9, INK)}{run('■ ', 11, C_REVIEW)}"
              f"{run('Needs review    ', 9, INK)}{run('■ ', 11, C_UNM)}{run('Unmatched', 9, INK)}"
              f"</formatted-text>{zstyle(None)}</zone>")
    # KPI cards: text (left) + sparkline (right)
    ky, kh = 96, 100
    kw = (cw - 3 * gap) / 4
    cards = []
    for i, (kpi, spark) in enumerate([("KPI rate", "Spark rate"), ("KPI payments", "Spark cash"),
                                      ("KPI review", "Spark review"), ("KPI cash", "Spark review cash")]):
        x = x0 + i * (kw + gap)
        kid = {"KPI rate": "3", "KPI payments": "4", "KPI review": "5", "KPI cash": "6"}[kpi]
        cards.append(card(110 + i, x, ky, kw, kh)
                     + f'<zone {u(x + 1, ky + 1, kw * 0.68, kh - 2)} id="{kid}" name="{kpi}" show-title="false">{zstyle(pad=10)}</zone>'
                     + f'<zone {u(x + kw * 0.68 + 1, ky + 1, kw * 0.32 - 2, kh - 2)} id="{120 + i}" name="{spark}" show-title="false">'
                     f"{zstyle(pad=14)}</zone>")
    # row 2: three question panels
    r2y, r2h = ky + kh + gap, 300
    widths = [380, 300, 328]
    scale = (cw - 2 * gap) / sum(widths)
    w1, w2, w3 = (w * scale for w in widths)
    p1x, p2x, p3x = x0, x0 + w1 + gap, x0 + w1 + w2 + 2 * gap
    body_y = r2y + 42
    p1_body = sheet_zone(131, "Status panel", p1x + 1, body_y, w1 - 2, r2h - 43)
    row2 = (panel(140, p1x, r2y, w1, r2h, "Which statuses hold the cash?", "share of payments", p1_body)
            + panel(142, p2x, r2y, w2, r2h, "Which reasons hold up the close?", "",
                    sheet_zone(9, "Exception queue by reason", p2x + 1, body_y, w2 - 2, r2h - 43))
            + panel(144, p3x, r2y, w3, r2h, "How long has cash waited for review?", "",
                    sheet_zone(10, "Unmatched cash aging", p3x + 1, body_y, w3 - 2, r2h - 43)))
    # row 3: tiers + largest open items
    r3y = r2y + r2h + gap
    r3h = H - 20 - r3y
    hw = (cw - gap) / 2
    q1x, q2x = x0, x0 + hw + gap
    b3 = r3y + 42
    tiers = (sheet_zone(152, "Tier bars", q1x + 1, b3, hw * 0.62, r3h - 43)
             + sheet_zone(151, "Tier spark", q1x + hw * 0.62 + 1, b3, hw * 0.38 - 2, r3h - 43))
    row3 = (panel(160, q1x, r3y, hw, r3h, "Which match tiers clear the most payments?", "payments · cash · daily", tiers)
            + panel(162, q2x, r3y, hw, r3h, "What are the largest open items?", "amount · age (red line = 7-day SLA)",
                    sheet_zone(153, "Open items bars", q2x + 1, b3, hw - 2, r3h - 43)))
    root = (f'<zone h="{U}" id="1" type-v2="layout-basic" w="{U}" x="0" y="0">' + sidebar + header + "".join(cards)
            + row2 + row3 + "</zone>")
    # floating: open-items panel + toggle button in the sidebar
    panel_xml = zone_xml("40")
    panel_xml = re.sub(r"^<zone [^>]*>", f'<zone {u(x0, ky, cw, H - 20 - ky)} hidden-by-user="true" id="40" '
                       f'param="vert" type-v2="layout-flow">', panel_xml, count=1)
    pe = ET.fromstring(panel_xml)
    twb_build._layout_children(pe, (W, H))
    for z in pe.iter("zone"):
        if z is not pe:
            z.set("hidden-by-user", "true")
    panel_xml = ET.tostring(pe, encoding="unicode")
    button = zone_xml("43")
    button = re.sub(r"^<zone [^>]*>", f'<zone {u(16, 228, side - 32, 40)} id="43" type-v2="dashboard-object">', button, count=1)
    button = (button.replace("View 14 Open Items", "☰   Open items (14)").replace("#1D4ED8", SIDEBAR)
              .replace("Close</caption>", "×   Close open items</caption>").replace("#475569", SIDE_ACTIVE))
    zones = f"<zones>{root}{panel_xml}{button}</zones>"
    new = re.sub(r"<zones>.*</zones>", lambda _: zones, dash, count=1, flags=re.S)
    new = re.sub(r"<size [^>]*/>", f"<size maxheight='{H}' maxwidth='{W}' minheight='{H}' minwidth='{W}' sizing-mode='fixed' />",
                 new, count=1)
    t = t.replace(dash, new)
    placed = ["KPI rate", "KPI payments", "KPI review", "KPI cash", "Spark rate", "Spark cash", "Spark review",
              "Spark review cash", "Status panel", "Exception queue by reason", "Unmatched cash aging",
              "Tier spark", "Tier bars", "Open items bars", "Action_Table"]
    vps = "".join(f"<viewpoint name='{n}'><zoom type='entire-view' /></viewpoint>" for n in placed)
    t = re.sub(r"(<window class='dashboard'[^>]*name='%s'>\s*)<viewpoints>.*?</viewpoints>" % V.DASH,
               lambda m: m.group(1) + f"<viewpoints>{vps}</viewpoints>", t, count=1, flags=re.S)
    book.text = t


def build_dashboard_bg(book: Book) -> None:
    """Background image (sidebar, cards, icons, titles) as the only tiled zone; every sheet floats on its card."""
    lay = json.loads((OUT.parent / "layout.json").read_text())
    assert (lay["W"], lay["H"]) == (W, H)
    cards = lay["cards"]
    t = book.text
    dm = re.search(r"<dashboard name='%s'>.*?</dashboard>" % V.DASH, t, re.S)
    assert dm
    dash = dm.group(0)
    zones_el = ET.fromstring(dash[dash.index("<zones>"):dash.index("</zones>") + len("</zones>")])

    def zone_xml(zid: str) -> str:
        el = next(z for z in zones_el.iter("zone") if z.get("id") == zid)
        el.tail = None
        return ET.tostring(el, encoding="unicode")

    def float_sheet(zid: int | str, name: str, x: float, y: float, w: float, h: float, pad: int = 0) -> str:
        return f'<zone {u(x, y, w, h)} id="{zid}" name="{name}" show-title="false">{zstyle(pad=pad)}</zone>'

    floats = []
    for i, (key, kpi, spark) in enumerate([("kpi_rate", "KPI rate", "Spark rate"), ("kpi_cash", "KPI payments", "Spark cash"),
                                           ("kpi_review", "KPI review", "Spark review"),
                                           ("kpi_review_cash", "KPI cash", "Spark review cash")]):
        x, y, w, h = cards[key]
        kid = {"KPI rate": "3", "KPI payments": "4", "KPI review": "5", "KPI cash": "6"}[kpi]
        floats.append(float_sheet(kid, kpi, x + 8, y + 38, w * 0.66 - 8, h - 42))
        floats.append(float_sheet(120 + i, spark, x + w * 0.66, y + 40, w * 0.34 - 12, h - 50))
    body = lay["title_h"] + 12
    for key, name, zid in [("status", "Status panel", 131), ("reasons", "Exception queue by reason", 9),
                           ("aging", "Unmatched cash aging", 10), ("open", "Open items bars", 153)]:
        x, y, w, h = cards[key]
        floats.append(float_sheet(zid, name, x + 10, y + body, w - 20, h - body - 10))
    x, y, w, h = cards["tiers"]
    floats.append(float_sheet(152, "Tier bars", x + 10, y + body, w - 20, h - body - 10))

    root = (f'<zone h="{U}" id="1" type-v2="layout-basic" w="{U}" x="0" y="0">'
            f'<zone {u(0, 0, W, H)} id="200" is-scaled="1" param="{lay["bg"]}" type-v2="bitmap">{zstyle(None)}</zone></zone>')
    panel_xml = zone_xml("40")
    px0, py0 = cards["kpi_rate"][0], cards["kpi_rate"][1]
    panel_xml = re.sub(r"^<zone [^>]*>", f'<zone {u(px0, py0, W - 24 - px0, H - 20 - py0)} hidden-by-user="true" id="40" '
                       f'param="vert" type-v2="layout-flow">', panel_xml, count=1)
    pe = ET.fromstring(panel_xml)
    twb_build._layout_children(pe, (W, H))
    for z in pe.iter("zone"):
        if z is not pe:
            z.set("hidden-by-user", "true")
    panel_xml = ET.tostring(pe, encoding="unicode")
    bx, by, bw, bh = lay["nav_open_items"]
    button = zone_xml("43")
    button = re.sub(r"^<zone [^>]*>", f'<zone {u(bx, by, bw, bh)} id="43" type-v2="dashboard-object">', button, count=1)
    button = (button.replace("View 14 Open Items", "☰   Open items (14)").replace("#1D4ED8", SIDEBAR)
              .replace(C_AUTO, SIDEBAR).replace("Close</caption>", "×   Close open items</caption>").replace("#475569", SIDE_ACTIVE))
    zones = f"<zones>{root}{''.join(floats)}{panel_xml}{button}</zones>"
    new = re.sub(r"<zones>.*</zones>", lambda _: zones, dash, count=1, flags=re.S)
    new = re.sub(r"<size [^>]*/>", f"<size maxheight='{H}' maxwidth='{W}' minheight='{H}' minwidth='{W}' sizing-mode='fixed' />",
                 new, count=1)
    t = t.replace(dash, new)
    placed = ["KPI rate", "KPI payments", "KPI review", "KPI cash", "Spark rate", "Spark cash", "Spark review",
              "Spark review cash", "Status panel", "Exception queue by reason", "Unmatched cash aging",
              "Tier spark", "Tier bars", "Open items bars", "Action_Table"]
    vps = "".join(f"<viewpoint name='{n}'><zoom type='entire-view' /></viewpoint>" for n in placed)
    t = re.sub(r"(<window class='dashboard'[^>]*name='%s'>\s*)<viewpoints>.*?</viewpoints>" % V.DASH,
               lambda m: m.group(1) + f"<viewpoints>{vps}</viewpoints>", t, count=1, flags=re.S)
    # tier bars take over the template's tier filter action (finish_actions then trims the exclude lists)
    t = t.replace("worksheet='Match rate by tier' />", "worksheet='Tier bars' />").replace(
        "Filter from Match rate by tier", "Filter from Tier bars")
    t = t.replace("<param name='exclude' value='Match rate by tier,KPI rate", "<param name='exclude' value='Tier bars,KPI rate")
    # the template's 'KPI tiles: no selection' action fires on every non-excluded sheet - drop it
    t = re.sub(r"\s*<action caption='KPI tiles: no selection'.*?</action>", "", t, count=1, flags=re.S)
    m = re.search(r"<worksheet name='Unmatched cash aging'>.*?</worksheet>", t, re.S)
    assert m
    t = t.replace(m.group(0), m.group(0).replace("<format attr='size' value='0.42' />", "<format attr='size' value='0.62' />"))
    book.text = t


# Sheets that summarise the whole close: a chart click must not filter them (their totals would change).
SUMMARY_SHEETS = ["Spark rate", "Spark cash", "Spark review", "Spark review cash", "Status panel", "Tier spark"]


def review_scope_aging(book: Book) -> None:
    """The aging chart counted only Unmatched, while the open-items list and 'Cash to review' cover both
    review statuses: clicking '0-3 days' (5 payments) then listed 10. Give it the same two statuses."""
    def fix(ws: str) -> str:
        ws, n = re.subn(r"<filter class='categorical' column='\[%s\]\.\[none:status:nk\]'>.*?</filter>" % re.escape(DS),
                        lambda _m: status_filter(REVIEW_STATUSES), ws, count=1, flags=re.S)
        assert n == 1, "aging sheet has no status filter"
        return V.set_title(ws, "Cash awaiting review by age (USD)",
                           "Unmatched and needs-review payments · 8–14 days = past the 7-day SLA")
    book.text = V.edit_sheet(book.text, "Unmatched cash aging", fix)


def finish_actions(book: Book) -> None:
    """Drop actions whose source sheet is not on the dashboard (e.g. 'Match rate by tier', replaced by
    'Tier bars'), and keep chart clicks off the summary sheets. Exclude lists name only placed sheets."""
    t = book.text
    dm = re.search(r"<dashboard name='%s'>.*?</dashboard>" % V.DASH, t, re.S)
    assert dm
    sheets = set(re.findall(r"<worksheet name='([^']*)'", t))
    placed = [n for n in dict.fromkeys(re.findall(r'<zone [^>]*name="([^"]*)"', dm.group(0))) if n in sheets]
    for am in list(re.finditer(r"\s*<action caption='([^']*)' name='[^']*'>.*?</action>", t, re.S)):
        act = am.group(0)
        src = re.search(r"<source dashboard='%s' type='sheet' worksheet='([^']*)'" % V.DASH, act)
        if not src:
            continue
        if src.group(1) not in placed:
            t = t.replace(act, "", 1)
            continue
        em = re.search(r"<param name='exclude' value='([^']*)' />", act)
        if "command='tsc:tsl-filter'" not in act or not em:
            continue
        keep = [n for n in dict.fromkeys([*em.group(1).split(","), *SUMMARY_SHEETS]) if n in placed]
        t = t.replace(act, act.replace(em.group(0), "<param name='exclude' value='%s' />" % ",".join(keep)), 1)
    book.text = t


def main() -> None:
    V.main()  # writes work/v9/close_v9.twb (verified base)
    text = V.OUT.read_text(encoding="utf-8")
    text = text.replace(V.C_AUTO, C_AUTO).replace(V.C_UNM, C_UNM)
    text = text.replace(f"<map to='#64748B'><bucket>{Q}Matched, needs review{Q}", f"<map to='{C_REVIEW}'><bucket>{Q}Matched, needs review{Q}")
    for bucket, col in C_AGE.items():
        text = re.sub(r"<map to='#[0-9A-Fa-f]{6}'><bucket>%s%s%s</bucket></map>" % (Q, re.escape(bucket), Q),
                      f"<map to='{col}'><bucket>{Q}{bucket}{Q}</bucket></map>", text)
    book = Book(text)
    build_sheets(book)
    review_scope_aging(book)
    bg = "--bg" in sys.argv
    restyle_existing(book, bg=bg)
    global OUT
    if bg:
        build_dashboard_bg(book)
        OUT = OUT.with_name("close_cockpit_bg.twb")
    else:
        build_dashboard(book)
    finish_actions(book)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(book.text, encoding="utf-8")
    ET.fromstring(book.text.encode())
    ws = set(re.findall(r"<worksheet name='([^']*)'", book.text))
    checks = twb_build.validate(book.text, V.DASH, (W, H), ws)
    print("cockpit:", {k: v for k, v in checks.items()})
    print(f"written {OUT}")


if __name__ == "__main__":
    main()
