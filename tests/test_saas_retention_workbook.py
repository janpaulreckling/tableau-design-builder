"""saas_retention workbook: recipe output equals the committed template, validates against the real sample's
customer-month copy, and follows the design rules (four KPI cards, three views, one accent, flags as aggregate usr:
measures, the 12-month window as a measure filter, ratios of sums, KPI cards outside every action)."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from tdb import derive, paths, twb_validate

ROOT = paths.ROOT
TWB = ROOT / "templates" / "saas_retention.twb"
SAMPLE = ROOT / "examples" / "saas_retention" / "input" / "mrr_by_customer.csv"
KPIS = ["KPI ending MRR", "KPI net new MRR", "KPI NRR", "KPI logo churn"]
CHARTS = ["MRR by month", "Net revenue retention by segment", "Customers with the largest MRR loss"]


def _recipe() -> Any:
    spec = importlib.util.spec_from_file_location("saas_retention_recipe", ROOT / "recipes" / "saas_retention.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["saas_retention_recipe"] = mod
    spec.loader.exec_module(mod)
    return mod


def _ws(root: ET.Element, name: str) -> ET.Element:
    return next(w for w in root.iter("worksheet") if w.get("name") == name)


def _formula(root: ET.Element, name: str) -> str:
    ds = root.find("datasources")
    assert ds is not None
    col = next(c for c in ds.iter("column") if c.get("name") == f"[{name}]")
    calc = col.find("calculation")
    assert calc is not None
    return str(calc.get("formula"))


def test_recipe_output_is_the_committed_template_and_validates(tmp_path: Path) -> None:
    mod = _recipe()
    assert mod.build() == TWB.read_text(encoding="utf-8")
    assert [c for c, _ in mod.CSV_COLUMNS] == [mod.CONTRACT["roles"][r] for r in derive.SAAS_RAW_ROLES] + \
        derive.SAAS_DERIVED
    derive.enrich(SAMPLE, tmp_path / SAMPLE.name, "subscriptions", mod.CONTRACT)
    r = twb_validate.validate(TWB, csv_dir=tmp_path, portable=True)
    assert r["ok"], r["checks"]
    assert r["info"]["canvas_px"] == [1280, 860] and r["info"]["floating_zones"] == 0


def test_kpi_cards_compare_with_last_month_and_retention_is_a_ratio_of_sums() -> None:
    root = ET.parse(TWB).getroot()
    sparks = [f"{k} trend" for k in KPIS[:2]]  # MRR cards carry a sparkline; NRR and churn are cohort ratios
    assert [w.get("name") for w in root.iter("worksheet")] == [*KPIS, *sparks, *CHARTS, "KPI period shown"]
    assert _formula(root, "Calc_end_cur") == "ZN(SUM(IF [months_back] = 0 THEN [mrr] END))"
    assert _formula(root, "Calc_end_prev") == "ZN(SUM(IF [months_back] = 1 THEN [mrr] END))"
    assert "ABS([Calc_end_prev])" in _formula(root, "Calc_end_vs") and '" vs last month"' in _formula(root, "Calc_end_vs")
    assert "MAX([months_back]) >= 2" in _formula(root, "Calc_new_vs")
    assert _formula(root, "Calc_nrr") == "IF SUM([nrr_base]) = 0 THEN NULL ELSE SUM([nrr_end]) / SUM([nrr_base]) END"
    assert _formula(root, "Calc_grr") == "IF SUM([nrr_base]) = 0 THEN NULL ELSE SUM([grr_end]) / SUM([nrr_base]) END"
    assert _formula(root, "Calc_churn") == (
        "IF SUM([logo_start]) = 0 THEN NULL ELSE SUM([logo_churned]) / SUM([logo_start]) END")


def test_flags_are_aggregate_measures_in_slate_and_one_accent() -> None:
    root = ET.parse(TWB).getroot()
    for sheet, flag in zip(CHARTS, ("Calc_flag_month", "Calc_flag_nrr", "Calc_flag_lost"), strict=True):
        ws = _ws(root, sheet)
        col = next(c for c in ws.iter("column") if c.get("name") == f"[{flag}]")
        inst = next(i for i in ws.iter("column-instance") if i.get("column") == f"[{flag}]")
        assert (col.get("role"), col.get("type"), inst.get("derivation")) == ("measure", "nominal", "User")
        color = ws.find("table/panes/pane/encodings/color")
        assert color is not None and color.get("column", "").endswith(f".{inst.get('name')}")
    assert _formula(root, "Calc_flag_month") == 'IF [Calc_net_new] < 0 THEN "Net loss" ELSE "Other" END'
    assert _formula(root, "Calc_flag_nrr") == 'IF [Calc_nrr] < 1 THEN "Below 100%" ELSE "Other" END'
    text = TWB.read_text(encoding="utf-8")
    assert set(re.findall(r"<map to='(#[0-9A-Fa-f]{6})'>", text)) == {"#D9531E", "#94A3B8", "#64748B"}  # + slate sparklines


def test_net_loss_month_label_carries_the_accent_when_its_column_is_flat() -> None:
    """Filtered to one churned customer, the churn month's MRR column is 0 high: the label keeps the accent."""
    root = ET.parse(TWB).getroot()
    assert _formula(root, "Calc_net_loss_txt") == "IF [Calc_net_new] < 0 THEN [Calc_net_new_txt] END"
    assert _formula(root, "Calc_net_gain_txt") == "IF [Calc_net_new] >= 0 THEN [Calc_net_new_txt] END"
    runs = _ws(root, CHARTS[0]).findall(".//customized-label/formatted-text/run")
    colors = {next(k for k in ("gain", "loss") if f"Calc_net_{k}_txt" in (r.text or "")): r.get("fontcolor")
              for r in runs}
    assert colors["loss"] == "#D9531E" and colors["gain"] != "#D9531E"


def test_months_show_the_window_in_csv_order_and_customers_the_top_ten() -> None:
    root = ET.parse(TWB).getroot()
    ws = _ws(root, CHARTS[0])
    q = [f for f in ws.iter("filter") if f.get("class") == "quantitative"]
    assert len(q) == 1 and "Calc_in_window" in (q[0].get("column") or "")
    assert (q[0].findtext("min"), q[0].findtext("max")) == ("1", "1")
    sort = ws.find("table/view/sort")
    assert sort is not None and "Calc_month_order" in (sort.get("using") or "") and sort.get("direction") == "ASC"
    tier = [f for f in _ws(root, CHARTS[2]).iter("filter") if "lost_tier" in (f.get("column") or "")]
    assert [g.get("member") for g in tier[0].iter("groupfilter") if g.get("member")] == ['"Top 10"']
    assert not list(_ws(root, CHARTS[1]).iter("filter"))  # every segment, no top-N cut


def test_filter_actions_start_at_segments_and_customers_and_never_touch_the_kpi_cards() -> None:
    root = ET.parse(TWB).getroot()
    acts = list(root.iter("action"))
    src = [a.find("source") for a in acts]
    assert [s.get("worksheet") for s in src if s is not None] == CHARTS[1:]
    excl = [set(next(p.get("value", "") for p in a.iter("param") if p.get("name") == "exclude").split(","))
            for a in acts]
    sparks = {f"{k} trend" for k in KPIS[:2]} | {"KPI period shown"}  # the cards and their sparklines never filter
    assert excl == [{CHARTS[1], *KPIS, *sparks}, {CHARTS[2], CHARTS[1], *KPIS, *sparks}]
    links = [a.find("link") for a in acts]
    exprs = [str(lk.get("expression")) for lk in links if lk is not None]
    assert "%5Bsegment%5D" in exprs[0] and "%5Bcustomer_name%5D" in exprs[1]
