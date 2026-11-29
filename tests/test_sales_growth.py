"""sales_growth template: routing against the cash template, the generated workbook, the sample data and the app."""

from __future__ import annotations

import csv
import importlib.util
import re
import sys
from pathlib import Path
from typing import Any

import pytest

from helpers import build_dir
from tdb import data as D
from tdb import paths, templates, twb_validate
from tdb.app.api import Api

ROOT = paths.ROOT
TWB = ROOT / "templates" / "sales_growth.twb"
SALES = ROOT / "examples" / "sales_growth" / "input" / "sales_orders.csv"
CASH = ROOT / "examples" / "cash_close_review" / "input" / "cash_items.csv"
NEUTRALS = {"#FFFFFF", "#0F172A", "#172033", "#334155", "#475569", "#64748B", "#94A3B8", "#CBD5E1",
            "#E5E7EB", "#F4F6F9"}
ACCENT = "#D9531E"


def _load(path: str, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _revenue() -> float:
    return round(sum(float(r["revenue_usd"]) for r in csv.DictReader(SALES.open(encoding="utf-8"))), 2)


def _form(out: Path, control: float | None = None) -> dict[str, Any]:
    return {"audience": "Sales leadership", "decision": "Where does growth come from?",
            "control_total": control, "out_dir": str(out), "template": None}


def _roles(info: dict[str, Any]) -> dict[str, str]:
    return {r["role"]: r["column"] for r in info["roles"] if r["column"]}


# --- routing -------------------------------------------------------------------------------------

def test_cash_routes_to_finance_close_and_sales_to_sales_growth() -> None:
    assert templates.match(CASH).name == "finance_close"
    assert templates.match(SALES).name == "sales_growth"


def test_each_sample_fails_the_other_template_loudly() -> None:
    with pytest.raises(templates.TemplateError, match="order_date"):
        templates.match(CASH, "sales_growth")
    with pytest.raises(templates.TemplateError, match="source_id"):
        templates.match(SALES, "finance_close")


def test_unrelated_csv_fits_no_template(tmp_path: Path) -> None:
    f = tmp_path / "staff.csv"
    f.write_text("employee,department,salary\nAda,Eng,100\n")
    with pytest.raises(templates.TemplateError, match="no template fits"):
        templates.match(f)


def test_every_template_names_an_existing_contract() -> None:
    for name in templates.load_manifest():
        assert templates.contract_path(name).is_file(), name
    assert templates.contract_path("finance_close").name == "cash_recon.yaml"
    assert templates.contract_path("sales_growth").name == "sales_orders.yaml"


# --- sample data -----------------------------------------------------------------------------------

def test_sample_is_deterministic_and_shaped_as_specified(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load("scripts/make_sales_sample.py", "make_sales_sample")
    monkeypatch.setattr(mod, "OUT", tmp_path / "x.csv")
    mod.main()
    assert (tmp_path / "x.csv").read_bytes() == SALES.read_bytes()
    rows = list(csv.DictReader(SALES.open(encoding="utf-8")))
    assert list(rows[0]) == ["order_id", "order_date", "product", "category", "region", "revenue_usd",
                             "cost_usd", "units"]
    assert 550 <= len(rows) <= 650 and len({r["order_date"][:7] for r in rows}) >= 13
    assert all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["order_date"]) for r in rows)


def test_metrics_growth_is_latest_month_against_the_prior_month() -> None:
    vd = D.load(ROOT / "datasets" / "sales_orders.yaml")
    months: dict[str, float] = {}
    for r in vd.items:
        months[r["order_date"][:7]] = months.get(r["order_date"][:7], 0.0) + float(r["revenue_usd"])
    ks = sorted(months)
    assert abs(vd.metrics["mom_growth"].value - round((months[ks[-1]] - months[ks[-2]]) / months[ks[-2]], 4)) < 1e-9
    assert vd.metrics["revenue_usd"].value == _revenue() and vd.metrics["orders"].value == 600
    assert vd.reconciliation["status"] == "not_reconciled"


# --- the workbook ----------------------------------------------------------------------------------

def test_recipe_output_is_the_committed_template() -> None:
    mod = _load("recipes/sales_growth.py", "sales_growth_recipe")
    assert mod.build() == TWB.read_text(encoding="utf-8")


def test_workbook_passes_validation_and_fits_the_canvas() -> None:
    r = twb_validate.validate(TWB, csv_dir=ROOT / "examples" / "sales_growth" / "output" / "tableau", portable=True)
    assert r["ok"], twb_validate.summary(r)
    assert r["info"]["canvas_px"] == [1280, 860] and r["info"]["floating_zones"] == 0
    # zones sit inside the canvas and tile without overlap (the validator's in_bounds / no_overlaps)
    assert r["checks"]["in_bounds"] is True and r["checks"]["no_overlaps"] is True


def test_workbook_has_the_required_sheets_and_actions() -> None:
    text = TWB.read_text(encoding="utf-8")
    sheets = set(re.findall(r"<worksheet name='([^']*)'", text))
    assert {"KPI revenue", "KPI margin", "KPI growth", "KPI orders", "Monthly revenue", "Top 10 products",
            "Revenue by category"} <= sheets
    assert "Click any bar to filter" in text
    actions = re.findall(r"<source dashboard='Sales growth dashboard' type='sheet' worksheet='([^']*)'", text)
    assert actions == ["Top 10 products", "Revenue by category"]
    # both actions exclude every sheet except the monthly trend
    for ex in re.findall(r"<param name='exclude' value='([^']*)'", text):
        assert "Monthly revenue" not in ex.split(",")


def test_single_accent_and_colour_only_through_encodings() -> None:
    text = TWB.read_text(encoding="utf-8")
    colours = {h.upper() for h in re.findall(r"#[0-9A-Fa-f]{6}\b", text)}
    assert colours - NEUTRALS == {ACCENT}
    for rule in re.findall(r"<style-rule element='mark'>.*?</style-rule>", text):
        assert "attr='color' value=" not in rule  # no static mark colour next to the encodings
    for ws in re.findall(r"<worksheet name='(?:Monthly revenue|Top 10 products|Revenue by category)'>.*?</worksheet>",
                         text, re.S):
        assert re.search(r"<encodings><color column='\[federated\.sales\]\.\[[^\]]+\]' />", ws)


def test_card_standard_and_no_arrows() -> None:
    text = TWB.read_text(encoding="utf-8")
    assert "value='#F4F6F9'" in text and "value='#E5E7EB'" in text and "value='#FFFFFF'" in text
    assert "padding' value='16'" in text
    assert not re.search(r"[▲▼↑↓]", text)


def test_formulas_are_balanced_and_datatypes_are_tableau_types() -> None:
    r = twb_validate.validate(TWB, csv_dir=ROOT / "examples" / "sales_growth" / "output" / "tableau")
    assert r["checks"]["formulas_balanced"] is True and r["checks"]["datatypes_valid"] is True


def test_template_has_no_dataset_specific_text() -> None:
    text = re.sub(r"source-build='[^']*'", "", TWB.read_text(encoding="utf-8"))
    for s in ("Northwind", "/Users/", "Summit", "2026"):
        assert s not in text, s


# --- the app on the sales sample --------------------------------------------------------------------

def test_inspect_picks_the_sales_contract() -> None:
    info = Api().inspect(str(SALES))
    assert info["ok"] and info["template"]["name"] == "sales_growth" and info["no_fit_reason"] is None
    assert info["contract"] == "sales_growth"
    assert all(r["confidence"] == "exact" for r in info["roles"])
    assert {r["role"] for r in info["roles"] if r["required"]} == {"date", "amount", "product"}
    assert next(r for r in info["roles"] if r["role"] == "amount")["label"] == "Revenue (USD)"
    assert "chosen with --template" not in info["template"]["reasons"]


def test_build_verified_with_the_exact_revenue_total(tmp_path: Path) -> None:
    api = Api()
    out = tmp_path / "out"
    res = api.build(str(SALES), _roles(api.inspect(str(SALES))), _form(out, _revenue()))
    assert res["ok"], res
    assert res["template"] == "sales_growth"
    assert res["validation"]["ok"] and res["validation"]["summary"] == "PASSED"
    assert res["reconciliation"]["status"] == "verified"
    assert D.fmt_value(_revenue(), "usd") in res["reconciliation"]["detail"][0]
    assert {p.name for p in build_dir(out).iterdir()} == {"sales_growth.twb", "sales_orders.csv", "handoff.md"}
    assert twb_validate.validate(build_dir(out) / "sales_growth.twb", csv_dir=build_dir(out))["ok"]
    kpis = {k["label"]: k["value"] for k in res["kpis"]}
    assert kpis["Revenue"] == D.fmt_value(_revenue(), "usd") and kpis["Orders"] == "600"
    md = (build_dir(out) / "handoff.md").read_text()
    assert "## Design rationale" in md and "## Verification checklist" in md
    assert D.fmt_value(_revenue(), "usd") in md and "compare.html" not in md


def test_not_reconciled_without_control_total_and_failed_when_it_does_not_tie(tmp_path: Path) -> None:
    api = Api()
    roles = _roles(api.inspect(str(SALES)))
    none = api.build(str(SALES), roles, _form(tmp_path / "a"))
    assert none["ok"] and none["reconciliation"]["status"] == "not_reconciled"
    off = api.build(str(SALES), roles, _form(tmp_path / "b", _revenue() + 0.01))
    assert off["ok"] and off["reconciliation"]["status"] == "failed"


def test_cash_file_still_builds_finance_close(tmp_path: Path) -> None:
    api = Api()
    res = api.build(str(CASH), _roles(api.inspect(str(CASH))), _form(tmp_path / "o", 210423.98))
    assert res["ok"] and res["template"] == "finance_close" and res["reconciliation"]["status"] == "verified"
    md = (build_dir(tmp_path / "o") / "handoff.md").read_text()
    assert "## Design rationale" in md and "## Verification checklist" in md


def test_sales_synonyms_and_excel_formats(tmp_path: Path) -> None:
    f = tmp_path / "shop.csv"
    f.write_text('Order,Date,SKU,Sales\nA1,3/14/2026,Widget,"$1,200.50"\nA2,3/15/2026,Gadget,(20.00)\n'
                 'A3,4/02/2026,Widget,300\n')
    api = Api()
    info = api.inspect(str(f))
    assert info["template"] and info["template"]["name"] == "sales_growth", info
    roles = _roles(info)
    assert roles["date"] == "Date" and roles["amount"] == "Sales" and roles["product"] == "SKU"
    res = api.build(str(f), roles, _form(tmp_path / "out", 1480.50))
    assert res["ok"] and res["reconciliation"]["status"] == "verified", res
    body = list(csv.DictReader((build_dir(tmp_path / "out") / "sales_orders.csv").open()))
    assert [r["order_date"] for r in body] == ["2026-03-14", "2026-03-15", "2026-04-02"]
    assert [r["revenue_usd"] for r in body] == ["1200.50", "-20.00", "300.00"]
    assert {k["label"]: k["value"] for k in res["kpis"]}["Revenue growth vs prior month"] == "-74.6%"


def test_text_in_the_date_column_is_a_plain_error(tmp_path: Path) -> None:
    f = tmp_path / "bad.csv"
    f.write_text("order_date,product,revenue_usd\nsoon,Widget,10\n")
    api = Api()
    res = api.build(str(f), _roles(api.inspect(str(f))), _form(tmp_path / "o"))
    assert res["ok"] is False and "Order date" in res["error"] and "row 2" in res["error"]
