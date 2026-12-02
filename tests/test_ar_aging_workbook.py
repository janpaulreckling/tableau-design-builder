"""ar_aging workbook: recipe output equals the committed template, validates against the real sample's CSV copy,
and follows the design rules (four KPI cards, three views, one accent, flags as aggregate usr: measures,
bucket order from the CSV, KPI cards outside every filter action)."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from tdb import derive, paths, twb_validate
from tdb import receivables as R

ROOT = paths.ROOT
TWB = ROOT / "templates" / "ar_aging.twb"
SAMPLE = ROOT / "examples" / "ar_aging" / "input" / "open_invoices.csv"
KPIS = ["KPI open AR", "KPI overdue share", "KPI over 60", "KPI days"]
CHARTS = ["Open AR by days past due", "Top 10 overdue customers", "Coming due"]


def _recipe() -> Any:
    spec = importlib.util.spec_from_file_location("ar_aging_recipe", ROOT / "recipes" / "ar_aging.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ar_aging_recipe"] = mod
    spec.loader.exec_module(mod)
    return mod


def _ws(root: ET.Element, name: str) -> ET.Element:
    return next(w for w in root.iter("worksheet") if w.get("name") == name)


def test_recipe_output_is_the_committed_template_and_validates(tmp_path: Path) -> None:
    mod = _recipe()
    assert mod.build() == TWB.read_text(encoding="utf-8")
    cfg = mod.CONTRACT
    derive.enrich(SAMPLE, tmp_path / SAMPLE.name, "receivables", cfg)
    r = twb_validate.validate(TWB, csv_dir=tmp_path, portable=True)
    assert r["ok"], r["checks"]
    assert r["info"]["canvas_px"] == [1280, 860] and r["info"]["floating_zones"] == 0


def test_four_kpi_cards_and_three_views_and_the_fourth_card_takes_its_label_from_the_csv() -> None:
    root = ET.parse(TWB).getroot()
    assert [w.get("name") for w in root.iter("worksheet")] == [*KPIS, *CHARTS, "KPI as-of date"]
    card = ET.tostring(_ws(root, "KPI days"), encoding="unicode")
    assert "usr:Calc_kpi4_label:nk" in card and "usr:Calc_kpi4_context:nk" in card and ">DSO<" not in card


def test_flags_are_aggregate_measures_and_the_only_colours_are_slate_and_one_accent() -> None:
    root = ET.parse(TWB).getroot()
    for sheet, flag in zip(CHARTS, ("Calc_flag_risk", "Calc_flag_top", "Calc_flag_due"), strict=True):
        ws = _ws(root, sheet)
        col = next(c for c in ws.iter("column") if c.get("name") == f"[{flag}]")
        inst = next(i for i in ws.iter("column-instance") if i.get("column") == f"[{flag}]")
        assert (col.get("role"), col.get("type"), inst.get("derivation")) == ("measure", "nominal", "User")
        color = ws.find("table/panes/pane/encodings/color")
        assert color is not None and color.get("column", "").endswith(f".{inst.get('name')}")
    text = TWB.read_text(encoding="utf-8")
    mapped = set(re.findall(r"<map to='(#[0-9A-Fa-f]{6})'>", text))
    assert mapped == {"#D9531E", "#94A3B8"}


def test_bucket_and_due_window_views_keep_their_values_in_csv_order() -> None:
    root = ET.parse(TWB).getroot()
    for sheet, col, values, order in ((CHARTS[0], "aging_bucket", R.BUCKETS, "Calc_bucket_order"),
                                      (CHARTS[2], "due_window", R.DUE_WINDOWS, "Calc_window_order")):
        ws = _ws(root, sheet)
        flt = ws.find("table/view/filter")
        assert flt is not None and col in (flt.get("column") or "")
        members = [g.get("member") for g in flt.iter("groupfilter") if g.get("function") == "member"]
        assert members == [f'"{v}"' for v in values]
        sort = ws.find("table/view/sort")
        assert sort is not None and order in (sort.get("using") or "") and sort.get("direction") == "ASC"
    tier = _ws(root, CHARTS[1]).find("table/view/filter")
    assert tier is not None and [g.get("member") for g in tier.iter("groupfilter") if g.get("member")] == [
        '"Top 3"', '"Other top 10"']


def test_filter_actions_never_touch_the_kpi_cards() -> None:
    root = ET.parse(TWB).getroot()
    acts = list(root.iter("action"))
    src = [a.find("source").get("worksheet") for a in acts]  # type: ignore[union-attr]
    assert src == [CHARTS[0], CHARTS[1]]
    excl = [set(next(p.get("value", "") for p in a.iter("param") if p.get("name") == "exclude").split(","))
            for a in acts]
    assert excl[0] == {CHARTS[0], CHARTS[2], *KPIS, "KPI as-of date"}  # a bucket filters only the customers
    assert excl[1] == {CHARTS[1], *KPIS, "KPI as-of date"}             # a customer filters the buckets and coming due
