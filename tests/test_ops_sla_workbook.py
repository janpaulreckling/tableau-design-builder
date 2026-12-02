"""ops_sla workbook: generated from recipes/ops_sla.py, validated against the hand-made fixture CSV."""

from __future__ import annotations

import importlib.util
import re
import sys
from typing import Any
from xml.etree import ElementTree as ET

import yaml

from tdb import paths, twb_validate

ROOT = paths.ROOT
TWB = ROOT / "templates" / "ops_sla.twb"
FIXTURE = ROOT / "tests" / "fixtures" / "ops_sla"
CONTRACT = yaml.safe_load((ROOT / "datasets" / "support_tickets.yaml").read_text(encoding="utf-8"))
NEUTRALS = {"#FFFFFF", "#0F172A", "#172033", "#334155", "#475569", "#64748B", "#94A3B8", "#CBD5E1",
            "#E5E7EB", "#F4F6F9"}
ACCENT = "#D9531E"
KPIS = ["KPI tickets", "KPI median", "KPI backlog", "KPI sla"]
CHARTS = ["SLA breach rate by month", "SLA breach rate by category", "Resolution time by priority"]
INTERFACE = ["ticket_id", "created_at", "resolved_at", "priority", "category", "agent", "sla_hours", "created_date",
             "resolution_hours", "sla_target_hours", "sla_status", "is_open", "is_met", "is_breached"]


def _recipe() -> Any:
    spec = importlib.util.spec_from_file_location("ops_sla_recipe", ROOT / "recipes" / "ops_sla.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ops_sla_recipe"] = mod
    spec.loader.exec_module(mod)
    return mod


def _text() -> str:
    return TWB.read_text(encoding="utf-8")


def test_recipe_output_is_the_committed_template() -> None:
    assert _recipe().build() == _text()


def test_fixture_has_the_14_interface_columns_in_order() -> None:
    header = (FIXTURE / "support_tickets.csv").read_text(encoding="utf-8").splitlines()[0].split(",")
    assert header == INTERFACE
    assert [n for n, _ in _recipe().CSV_COLUMNS] == INTERFACE


def test_workbook_passes_validation_and_fits_the_canvas() -> None:
    r = twb_validate.validate(TWB, csv_dir=FIXTURE, portable=True)
    assert r["ok"], twb_validate.summary(r)
    assert r["info"]["canvas_px"] == [1280, 860] and r["info"]["floating_zones"] == 0
    assert r["checks"]["in_bounds"] is True and r["checks"]["no_overlaps"] is True
    assert r["checks"]["formulas_balanced"] is True and r["checks"]["datatypes_valid"] is True


def test_four_kpis_and_three_views() -> None:
    text = _text()
    sparks = [f"{k} trend" for k in KPIS]  # each card carries a sparkline sheet
    assert re.findall(r"<worksheet name='([^']*)'", text) == [*KPIS, *sparks, *CHARTS, "KPI period shown"]
    assert "<dashboard name='SLA dashboard'>" in text
    assert "Support SLA · Resolution and Backlog" in text and "Click a bar to filter" in text
    assert "Above ceiling / over SLA" in text and "Within ceiling" in text
    assert "textscan.ops" in text and "federated.ops" in text and "filename='support_tickets.csv'" in text


def test_single_accent_and_colour_only_through_encodings() -> None:
    text = _text()
    colours = {h.upper() for h in re.findall(r"#[0-9A-Fa-f]{6}\b", text)}
    assert colours - NEUTRALS == {ACCENT}
    for rule in re.findall(r"<style-rule element='mark'>.*?</style-rule>", text):
        assert "attr='color' value=" not in rule
    for name in CHARTS:
        ws = re.search(rf"<worksheet name='{name}'>.*?</worksheet>", text, re.S)
        assert ws and re.search(r"<encodings><color column='\[federated\.ops\]\.\[usr:Calc_flag_[^\]]+\]' />",
                                ws.group(0))
    for m in re.finditer(r"<map to='(#[0-9A-Fa-f]{6})'><bucket>&quot;([^&]*)&quot;</bucket>", text):
        assert (m.group(1) == ACCENT) == m.group(2).startswith(("Above", "Over")), m.group(0)


def test_labels_never_cull() -> None:
    for rule in re.findall(r"<style-rule element='mark'>.*?</style-rule>", _text()):
        if "mark-labels-mode" in rule:
            assert "mark-labels-cull' value='false'" in rule and "mark-labels-mode' value='all'" in rule


def test_flag_calcs_are_aggregate_measure_nominal_with_usr_instances() -> None:
    root = ET.parse(TWB).getroot()
    for ws in root.iter("worksheet"):
        color = ws.find("table/panes/pane/encodings/color")
        if color is None or ws.get("name", "").endswith(" trend"):  # sparklines: one-value series colour (Calc_one)
            continue
        flag = re.search(r"\[usr:(Calc_[a-z_]+):nk\]", color.get("column", ""))
        assert flag, ws.get("name")
        col = next(c for c in ws.iter("column") if c.get("name") == f"[{flag.group(1)}]")
        assert (col.get("role"), col.get("type")) == ("measure", "nominal")
        assert any(i.get("column") == f"[{flag.group(1)}]" and i.get("derivation") == "User"
                   for i in ws.iter("column-instance"))
        calc = col.find("calculation")
        assert calc is not None and re.search(r"\[Calc_(breach_pct|median)\]", calc.get("formula", ""))


def test_target_comes_from_the_contract_and_is_not_hard_coded() -> None:
    mod = _recipe()
    assert float(CONTRACT["max_breach_pct"]) == mod.CEILING
    root = ET.parse(TWB).getroot()
    ds = root.find("datasources/datasource")
    assert ds is not None
    target = next(c for c in ds.iter("column") if c.get("name") == "[Calc_ceiling]")
    calc = target.find("calculation")
    assert calc is not None and float(calc.get("formula", "")) == float(CONTRACT["max_breach_pct"])
    other = [c.get("formula", "") for c in ds.iter("calculation") if c is not calc]
    assert not any("0.1" in f for f in other)  # every other formula reads [Calc_ceiling]
    assert "0.1" not in (ROOT / "recipes" / "ops_sla.py").read_text(encoding="utf-8")
    assert "Ceiling " in _text()  # the card's context line is computed


def test_two_filter_actions_with_the_right_sources_and_excludes() -> None:
    root = ET.parse(TWB).getroot()
    acts = list(root.iter("action"))
    assert [a.find("source").get("worksheet") for a in acts] == [CHARTS[1], CHARTS[2]]  # type: ignore[union-attr]
    for a, src, fld in zip(acts, (CHARTS[1], CHARTS[2]), ("category", "priority"), strict=True):
        exclude = set(next(p.get("value", "") for p in a.iter("param") if p.get("name") == "exclude").split(","))
        assert exclude == {src, *KPIS, "KPI period shown", *(f"{k} trend" for k in KPIS)}  # cards never
        link = a.find("link")
        assert link is not None and f"%5B{fld}%5D" in link.get("expression", "")


def test_every_worksheet_field_reference_is_declared_in_its_dependencies() -> None:
    root = ET.parse(TWB).getroot()
    for ws in root.iter("worksheet"):
        view = ws.find("table/view")
        assert view is not None
        declared: set[str] = set()
        for dep in view.findall("datasource-dependencies"):
            declared |= {c.get("name", "").strip("[]") for c in dep.findall("column")}
            declared |= {c.get("name", "").strip("[]") for c in dep.findall("column-instance")}
        body = ET.tostring(ws, encoding="unicode")
        body = re.sub(r"<datasource-dependencies.*?</datasource-dependencies>", "", body, flags=re.S)
        used = {u for u in re.findall(r"\[federated\.[^\]]+\]\.\[([^\]]+)\]", body) if not u.startswith(":")}
        assert used <= declared, f"{ws.get('name')}: undeclared {sorted(used - declared)}"
    # the datasource itself declares all 14 interface columns
    ds = root.find("datasources/datasource")
    assert ds is not None
    assert [c.get("name") for c in ds.iter("column") if c.get("ordinal") is not None] == INTERFACE
    assert {c.get("name", "").strip("[]") for c in ds.findall("column")} >= set(INTERFACE)


def test_month_chart_has_a_per_cell_target_line_and_bars_are_sorted_worst_first() -> None:
    root = ET.parse(TWB).getroot()
    sheets = {w.get("name"): w for w in root.iter("worksheet")}
    for name in (CHARTS[0], CHARTS[1], CHARTS[2]):
        line = sheets[name].find("table/panes/pane/reference-line")
        assert line is not None and line.get("scope") == "per-cell"
        assert line.get("value-column", "").split(".")[-1] in ("[usr:Calc_ceiling_line:qk]", "[usr:Calc_sla_hours:qk]")
    sort = sheets[CHARTS[1]].find("table/view/sort")
    assert sort is not None and sort.get("direction") == "DESC" and "Calc_breach_pct" in sort.get("using", "")


def test_card_standard_and_no_arrows() -> None:
    text = _text()
    assert "value='#F4F6F9'" in text and "value='#E5E7EB'" in text and "value='#FFFFFF'" in text
    assert "padding' value='16'" in text and not re.search(r"[▲▼↑↓]", text)


def test_template_has_no_dataset_specific_text() -> None:
    text = re.sub(r"source-build='[^']*'", "", _text())
    for s in ("T-10", "/Users/", "2026-"):
        assert s not in text, s
