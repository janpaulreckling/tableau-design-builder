"""pnl_margin workbook: recipe output equals the committed template, validates against the real sample's CSV copy,
and follows the design rules (four KPI cards, three views, one accent, flags as aggregate usr: measures that compare
two margins, Budget rows filtered out, cost shares over all revenue in the view, KPI cards outside every action)."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from tdb import derive, paths, twb_validate

ROOT = paths.ROOT
TWB = ROOT / "templates" / "pnl_margin.twb"
SAMPLE = ROOT / "examples" / "pnl_margin" / "input" / "pnl_lines.csv"
KPIS = ["KPI revenue", "KPI gross margin", "KPI operating margin", "KPI operating income"]
CHARTS = ["Monthly revenue and margin", "Gross margin by segment", "Costs as a share of revenue"]


def _recipe() -> Any:
    spec = importlib.util.spec_from_file_location("pnl_margin_recipe", ROOT / "recipes" / "pnl_margin.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pnl_margin_recipe"] = mod
    spec.loader.exec_module(mod)
    return mod


def _ws(root: ET.Element, name: str) -> ET.Element:
    return next(w for w in root.iter("worksheet") if w.get("name") == name)


def _formula(root: ET.Element, name: str) -> str:
    col = next(c for c in root.find("datasources").iter("column") if c.get("name") == f"[{name}]")  # type: ignore[union-attr]
    calc = col.find("calculation")
    assert calc is not None
    return str(calc.get("formula"))


def test_recipe_output_is_the_committed_template_and_validates(tmp_path: Path) -> None:
    mod = _recipe()
    assert mod.build() == TWB.read_text(encoding="utf-8")
    derive.enrich(SAMPLE, tmp_path / SAMPLE.name, "pnl", mod.CONTRACT)
    r = twb_validate.validate(TWB, csv_dir=tmp_path, portable=True)
    assert r["ok"], r["checks"]
    assert r["info"]["canvas_px"] == [1280, 860] and r["info"]["floating_zones"] == 0


def test_four_kpi_cards_compare_with_the_prior_year_or_say_why_not() -> None:
    root = ET.parse(TWB).getroot()
    sparks = [f"{k} trend" for k in KPIS]  # each card carries a sparkline sheet
    assert [w.get("name") for w in root.iter("worksheet")] == [*KPIS, *sparks, *CHARTS, "KPI period shown"]
    for vs in ("Calc_revenue_vs", "Calc_gm_vs", "Calc_om_vs", "Calc_opinc_vs"):
        text = _formula(root, vs)
        assert "MIN([py_ok]) = 1" in text and "MIN([py_note])" in text and '" vs PY"' in text
    assert "* 10000" in _formula(root, "Calc_gm_vs")          # basis points, as in the app
    assert "ABS([Calc_revenue_py])" in _formula(root, "Calc_revenue_vs")  # growth vs PY
    for side, comp in (("cur", "Current"), ("py", "Prior")):  # never a sum across scenarios
        assert _formula(root, f"Calc_revenue_{side}") == f'ZN(SUM(IF [comp_period] = "{comp}" THEN [revenue_amt] END))'


def test_flags_are_aggregate_measures_comparing_two_margins_in_slate_and_one_accent() -> None:
    root = ET.parse(TWB).getroot()
    for sheet, flag in zip(CHARTS, ("Calc_flag_gm", "Calc_flag_gm", "Calc_flag_cost"), strict=True):
        ws = _ws(root, sheet)
        col = next(c for c in ws.iter("column") if c.get("name") == f"[{flag}]")
        inst = next(i for i in ws.iter("column-instance") if i.get("column") == f"[{flag}]")
        assert (col.get("role"), col.get("type"), inst.get("derivation")) == ("measure", "nominal", "User")
        color = ws.find("table/panes/pane/encodings/color")
        assert color is not None and color.get("column", "").endswith(f".{inst.get('name')}")
    assert _formula(root, "Calc_flag_gm") == 'IF [Calc_gm_cur] < [Calc_gm_py] THEN "Below PY" ELSE "Other" END'
    assert 'MIN([category_norm]) <> "Interest/Tax"' in _formula(root, "Calc_flag_cost")  # tax rises with profit
    text = TWB.read_text(encoding="utf-8")
    assert set(re.findall(r"<map to='(#[0-9A-Fa-f]{6})'>", text)) == {"#D9531E", "#94A3B8", "#64748B"}  # + slate sparklines


def test_every_chart_keeps_only_current_and_prior_rows_and_months_sort_by_their_csv_order() -> None:
    root = ET.parse(TWB).getroot()
    for name in CHARTS:
        flt = next(f for f in _ws(root, name).iter("filter") if "comp_period" in (f.get("column") or ""))
        assert [g.get("member") for g in flt.iter("groupfilter") if g.get("member")] == ['"Current"', '"Prior"']
    sort = _ws(root, CHARTS[0]).find("table/view/sort")
    assert sort is not None and "Calc_month_order" in (sort.get("using") or "") and sort.get("direction") == "ASC"
    tier = [f for f in _ws(root, CHARTS[1]).iter("filter") if "segment_tier" in (f.get("column") or "")]
    assert [g.get("member") for g in tier[0].iter("groupfilter") if g.get("member")] == ['"Top 10"']


def test_cost_shares_divide_by_all_revenue_in_the_view_and_hide_non_cost_rows_after_the_lod() -> None:
    root = ET.parse(TWB).getroot()
    share = _formula(root, "Calc_share_cur")
    assert "{EXCLUDE [category_norm] : ZN(SUM(IF [comp_period] = \"Current\" THEN [revenue_amt] END))}" in share
    ws = _ws(root, CHARTS[2])
    q = [f for f in ws.iter("filter") if f.get("class") == "quantitative"]
    assert len(q) == 1 and "Calc_is_cost" in (q[0].get("column") or "")
    assert (q[0].findtext("min"), q[0].findtext("max")) == ("1", "1")
    assert not [f for f in ws.iter("filter") if "category_norm" in (f.get("column") or "")]  # would drop revenue


def test_filter_actions_link_months_and_segments_and_never_touch_the_kpi_cards() -> None:
    root = ET.parse(TWB).getroot()
    acts = list(root.iter("action"))
    assert [a.find("source").get("worksheet") for a in acts] == CHARTS[:2]  # type: ignore[union-attr]
    excl = [set(next(p.get("value", "") for p in a.iter("param") if p.get("name") == "exclude").split(","))
            for a in acts]
    sparks = {f"{k} trend" for k in KPIS} | {"KPI period shown"}  # the cards and their sparklines never filter
    assert excl == [{CHARTS[0], *KPIS, *sparks}, {CHARTS[1], *KPIS, *sparks}]
    exprs = [str(a.find("link").get("expression")) for a in acts]  # type: ignore[union-attr]
    assert "%5Bmonth_label%5D" in exprs[0] and "%5Bsegment%5D" in exprs[1]
