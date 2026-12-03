"""finance_variance template: routing against the other two templates, the workbook, sign logic, sample and app."""

from __future__ import annotations

import csv
import importlib.util
import re
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from helpers import build_dir
from tdb import data as D
from tdb import fmt, paths, templates, twb_validate
from tdb.app.api import Api

ROOT = paths.ROOT
TWB = ROOT / "templates" / "finance_variance.twb"
VAR = ROOT / "examples" / "finance_variance" / "input" / "budget_actuals.csv"
EX_TABLEAU = ROOT / "examples" / "finance_variance" / "output" / "tableau"  # CSV the workbook opens
SALES = ROOT / "examples" / "sales_growth" / "input" / "sales_orders.csv"
CASH = ROOT / "examples" / "cash_close_review" / "input" / "cash_items.csv"
NEUTRALS = {"#FFFFFF", "#0F172A", "#172033", "#334155", "#475569", "#64748B", "#94A3B8", "#CBD5E1",
            "#E5E7EB", "#F4F6F9"}
ACCENT = "#D9531E"
SHEETS = ("Monthly actual vs budget", "Variance by department", "Top 10 accounts")


def _load(path: str, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _actual() -> float:
    """Headline Actual: net cost, revenue rows count as an offset."""
    return round(sum(-float(r["actual_usd"]) if r["account_type"] == "revenue" else float(r["actual_usd"])
                     for r in csv.DictReader(VAR.open(encoding="utf-8"))), 2)


def _raw_actual() -> float:
    return round(sum(float(r["actual_usd"]) for r in csv.DictReader(VAR.open(encoding="utf-8"))), 2)


def _form(out: Path, control: float | None = None) -> dict[str, Any]:
    return {"audience": "CFO and department heads", "decision": "Which departments are over budget?",
            "control_total": control, "out_dir": str(out), "template": None}


def _roles(info: dict[str, Any]) -> dict[str, str]:
    return {r["role"]: r["column"] for r in info["roles"] if r["column"]}


# --- routing -------------------------------------------------------------------------------------

def test_each_sample_routes_to_its_own_template() -> None:
    assert templates.match(CASH).name == "finance_close"
    assert templates.match(SALES).name == "sales_growth"
    assert templates.match(VAR).name == "finance_variance"


def test_each_sample_fails_the_other_templates_loudly() -> None:
    with pytest.raises(templates.TemplateError, match="period"):
        templates.match(SALES, "finance_variance")
    with pytest.raises(templates.TemplateError, match="period"):
        templates.match(CASH, "finance_variance")
    with pytest.raises(templates.TemplateError, match="order_date"):
        templates.match(VAR, "sales_growth")
    with pytest.raises(templates.TemplateError, match="source_id"):
        templates.match(VAR, "finance_close")


def test_unrelated_csv_fits_no_template(tmp_path: Path) -> None:
    f = tmp_path / "staff.csv"
    f.write_text("employee,team,salary\nAda,Eng,100\n")
    with pytest.raises(templates.TemplateError, match="no template fits"):
        templates.match(f)
    info = Api().inspect(str(f))
    assert info["ok"] and info["template"] is None and "No template fits" in info["no_fit_reason"]


def test_contract_is_registered() -> None:
    assert templates.contract_path("finance_variance").name == "budget_actuals.yaml"
    assert templates.contract_path("finance_variance").is_file()


def test_the_app_routes_every_sample_to_its_own_contract() -> None:
    api = Api()
    for path, name in ((CASH, "finance_close"), (SALES, "sales_growth"), (VAR, "finance_variance")):
        info = api.inspect(str(path))
        assert info["template"] and info["template"]["name"] == name and info["contract"] == name, path.name
        assert info["no_fit_reason"] is None


# --- sample data -----------------------------------------------------------------------------------

def test_sample_is_deterministic_and_shaped_as_specified(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load("scripts/make_variance_sample.py", "make_variance_sample")
    monkeypatch.setattr(mod, "OUT", tmp_path / "x.csv")
    mod.main()
    assert (tmp_path / "x.csv").read_bytes() == VAR.read_bytes()
    rows = list(csv.DictReader(VAR.open(encoding="utf-8")))
    assert list(rows[0]) == ["period", "department", "account", "account_type", "actual_usd", "budget_usd",
                             "prior_year_usd"]
    assert 300 <= len(rows) <= 400 and len({r["period"] for r in rows}) == 12
    assert len({r["department"] for r in rows}) == 6 and {r["account_type"] for r in rows} == {"expense", "revenue"}
    assert all(re.fullmatch(r"2026-\d{2}-01", r["period"]) for r in rows)


def test_sample_has_over_budget_departments() -> None:
    vd = D.load(ROOT / "datasets" / "budget_actuals.yaml")
    over = {d for d in vd.dimensions["department"]
            if sum(D.adverse_variance(float(r["actual_usd"]), float(r["budget_usd"]), r["account_type"], ["revenue"])
                   for r in vd.items if r["department"] == d) > 0}
    assert {"Marketing", "IT", "Operations"} <= over and "HR" not in over


# --- sign logic ------------------------------------------------------------------------------------

def test_sign_logic_expense_over_budget_is_unfavorable_and_revenue_under_budget_is_unfavorable() -> None:
    hib = ["revenue"]
    assert D.is_unfavorable(120, 100, "expense", hib) and not D.is_unfavorable(80, 100, "expense", hib)
    assert D.is_unfavorable(80, 100, "revenue", hib) and not D.is_unfavorable(120, 100, "revenue", hib)
    assert D.is_unfavorable(120, 100, "", hib) and D.is_unfavorable(120, 100, "Opex", hib)  # default = expense
    assert D.is_unfavorable(80, 100, " Revenue ", hib)  # case and blanks do not matter
    assert not D.is_unfavorable(100, 100, "expense", hib)
    assert D.adverse_variance(120, 100, "expense", hib) == 20 and D.adverse_variance(120, 100, "revenue", hib) == -20


def test_metrics_variance_and_net_unfavorable_are_recomputed_from_the_rows() -> None:
    vd = D.load(ROOT / "datasets" / "budget_actuals.yaml")
    rows = list(csv.DictReader(VAR.open(encoding="utf-8")))
    sign = {"revenue": -1.0}  # net cost: revenue is an offset
    actual = round(sum(sign.get(r["account_type"], 1.0) * float(r["actual_usd"]) for r in rows), 2)
    budget = round(sum(sign.get(r["account_type"], 1.0) * float(r["budget_usd"]) for r in rows), 2)
    assert vd.metrics["actual_usd"].value == actual and vd.metrics["budget_usd"].value == budget
    assert vd.metrics["variance_usd"].value == round(actual - budget, 2)
    assert vd.metrics["variance_pct"].value == round((actual - budget) / budget, 4)
    net = round(sum(float(r["actual_usd"]) - float(r["budget_usd"]) if r["account_type"] != "revenue"
                    else float(r["budget_usd"]) - float(r["actual_usd"]) for r in rows), 2)
    assert vd.metrics["unfavorable_usd"].value == net
    assert vd.metrics["variance_usd"].value == net  # A4: the headline variance IS the net unfavorable variance


def test_workbook_formula_follows_the_contract_sign_list() -> None:
    mod = _load("recipes/finance_variance.py", "finance_variance_recipe")
    assert 'LOWER(TRIM([account_type])) = "revenue"' in mod.ADVERSE_ROW
    text = TWB.read_text(encoding="utf-8")
    assert "LOWER(TRIM([account_type])) = &quot;revenue&quot;" in text
    assert "[budget_usd] - [actual_usd]" in text and "[actual_usd] - [budget_usd]" in text


# --- the workbook ----------------------------------------------------------------------------------

def test_recipe_output_is_the_committed_template() -> None:
    mod = _load("recipes/finance_variance.py", "finance_variance_recipe")
    assert mod.build() == TWB.read_text(encoding="utf-8")


def test_workbook_passes_validation_and_fits_the_canvas() -> None:
    r = twb_validate.validate(TWB, csv_dir=EX_TABLEAU, portable=True)
    assert r["ok"], twb_validate.summary(r)
    assert r["info"]["canvas_px"] == [1280, 860] and r["info"]["floating_zones"] == 0
    assert r["checks"]["in_bounds"] is True and r["checks"]["no_overlaps"] is True
    assert r["checks"]["formulas_balanced"] is True and r["checks"]["datatypes_valid"] is True


def test_workbook_has_at_most_three_views_below_the_kpi_row_and_one_filter_action() -> None:
    text = TWB.read_text(encoding="utf-8")
    sheets = re.findall(r"<worksheet name='([^']*)'", text)
    kpis = ["KPI actual", "KPI budget", "KPI variance", "KPI variance pct"]
    assert sheets == [*kpis, *(f"{k} trend" for k in kpis), *SHEETS, "KPI period shown"]  # sparklines per card; status line last
    actions = re.findall(r"<source dashboard='Budget variance dashboard' type='sheet' worksheet='([^']*)'", text)
    assert actions == ["Variance by department"]
    (exclude,) = re.findall(r"<param name='exclude' value='([^']*)'", text)
    targets = set(exclude.split(","))
    assert not targets & {"Monthly actual vs budget", "Top 10 accounts"}  # these two are filtered
    assert {*kpis, "KPI period shown", *(f"{k} trend" for k in kpis)} <= targets  # the cards and their sparklines never filter


def test_single_accent_and_colour_only_through_encodings() -> None:
    text = TWB.read_text(encoding="utf-8")
    colours = {h.upper() for h in re.findall(r"#[0-9A-Fa-f]{6}\b", text)}
    assert colours - NEUTRALS == {ACCENT}
    for rule in re.findall(r"<style-rule element='mark'>.*?</style-rule>", text):
        assert "attr='color' value=" not in rule
    for name in SHEETS:
        ws = re.search(rf"<worksheet name='{name}'>.*?</worksheet>", text, re.S)
        assert ws and re.search(r"<encodings><color column='\[federated\.variance\]\.\[[^\]]+\]' />", ws.group(0))
    # the accent is mapped to the unfavorable buckets only
    for m in re.finditer(r"<map to='(#[0-9A-Fa-f]{6})'><bucket>&quot;([^&]*)&quot;</bucket>", text):
        assert (m.group(1) == ACCENT) == m.group(2).startswith("Unfavorable"), m.group(0)


def test_card_standard_and_no_arrows() -> None:
    text = TWB.read_text(encoding="utf-8")
    assert "value='#F4F6F9'" in text and "value='#E5E7EB'" in text and "value='#FFFFFF'" in text
    assert "padding' value='16'" in text and "vs budget" in text
    assert not re.search(r"[▲▼↑↓]", text)


def test_template_has_no_dataset_specific_text() -> None:
    text = re.sub(r"source-build='[^']*'", "", TWB.read_text(encoding="utf-8"))
    for s in ("Marketing", "Northwind", "/Users/", "FY 2026", "2026-"):
        assert s not in text, s


# --- the app on the variance sample ------------------------------------------------------------------

def test_inspect_picks_the_variance_contract() -> None:
    info = Api().inspect(str(VAR))
    assert info["ok"] and info["template"]["name"] == "finance_variance" and info["no_fit_reason"] is None
    assert info["contract"] == "finance_variance"
    assert all(r["confidence"] == "exact" for r in info["roles"])
    assert {r["role"] for r in info["roles"] if r["required"]} == {"date", "department", "amount", "budget"}
    assert next(r for r in info["roles"] if r["role"] == "amount")["label"] == "Actual (USD)"


def test_build_verified_with_the_exact_actual_total(tmp_path: Path) -> None:
    api = Api()
    out = tmp_path / "out"
    res = api.build(str(VAR), _roles(api.inspect(str(VAR))), _form(out, _raw_actual()))
    assert res["ok"], res
    assert res["template"] == "finance_variance"
    assert res["validation"]["ok"] and res["validation"]["summary"] == "PASSED"
    assert res["reconciliation"]["status"] == "verified"
    assert D.fmt_value(_raw_actual(), "usd") in res["reconciliation"]["detail"][0]
    assert {p.name for p in build_dir(out).iterdir()} == {"finance_variance.twb", "budget_actuals.csv", "handoff.md"}
    assert twb_validate.validate(build_dir(out) / "finance_variance.twb", csv_dir=build_dir(out))["ok"]
    kpis = {k["label"]: k["value"] for k in res["kpis"]}
    assert kpis["Actual (net cost)"] == fmt.money(_actual())
    assert kpis["Variance vs budget"].startswith("+$")  # signed, scaled
    md = (build_dir(out) / "handoff.md").read_text()
    assert "## Design rationale" in md and "## Verification checklist" in md and "compare.html" not in md
    assert "Clicking a department leaves the four KPI cards unchanged" in md
    assert "## Publish to Tableau Public" in md and "**Extract**" in md and ".twbx" in md
    assert "After publishing to Tableau Public: accent colours and mark labels" in md


def test_control_total_that_does_not_tie_fails_and_none_is_not_reconciled(tmp_path: Path) -> None:
    api = Api()
    roles = _roles(api.inspect(str(VAR)))
    assert api.build(str(VAR), roles, _form(tmp_path / "a"))["reconciliation"]["status"] == "not_reconciled"
    assert api.build(str(VAR), roles, _form(tmp_path / "b", _actual() + 0.01))["reconciliation"]["status"] == "failed"


def test_other_files_still_build_their_own_template(tmp_path: Path) -> None:
    api = Api()
    res = api.build(str(CASH), _roles(api.inspect(str(CASH))), _form(tmp_path / "o", 210423.98))
    assert res["ok"] and res["template"] == "finance_close"
    res = api.build(str(SALES), _roles(api.inspect(str(SALES))), _form(tmp_path / "p"))
    assert res["ok"] and res["template"] == "sales_growth"


def test_synonyms_and_excel_formats(tmp_path: Path) -> None:
    f = tmp_path / "plan.csv"
    f.write_text('Month,Dept,GL Account,Type,Actuals,Plan\n3/1/2026,IT,Cloud,Expense,"$1,200.50","$1,000.00"\n'
                 '3/1/2026,Sales,Rebates,Revenue,(20.00),50\n4/1/2026,IT,Cloud,Expense,300,400\n')
    api = Api()
    info = api.inspect(str(f))
    assert info["template"] and info["template"]["name"] == "finance_variance", info
    roles = _roles(info)
    assert roles["date"] == "Month" and roles["department"] == "Dept" and roles["amount"] == "Actuals"
    assert roles["budget"] == "Plan" and roles["account"] == "GL Account" and roles["account_type"] == "Type"
    res = api.build(str(f), roles, _form(tmp_path / "out", 1480.50))
    assert res["ok"] and res["reconciliation"]["status"] == "verified", res
    body = list(csv.DictReader((build_dir(tmp_path / "out") / "budget_actuals.csv").open()))
    assert [r["period"] for r in body] == ["2026-03-01", "2026-03-01", "2026-04-01"]
    assert [r["actual_usd"] for r in body] == ["1200.50", "-20.00", "300.00"]
    assert [r["budget_usd"] for r in body] == ["1000.00", "50.00", "400.00"]
    kpis = {k["label"]: k["value"] for k in res["kpis"]}
    # net cost: expense +200.50 over, revenue 70 short (unfavorable), expense 100 under -> +170.50; net budget 1,350
    assert kpis["Variance vs budget"] == "+$171" and kpis["Variance % vs budget"] == "+12.6%"
    deltas = {k["label"]: k["delta"] for k in res["kpis"]}
    assert deltas["Variance vs budget"] == "▲ +$171 vs budget · unfavorable" and deltas["Actual (net cost)"] == ""
    assert D.fmt_value(-69.5, "usd") == "-$69.50"  # a negative variance reads -$69.50, not $-69.50


def test_text_in_the_actual_column_is_a_plain_error(tmp_path: Path) -> None:
    f = tmp_path / "bad.csv"
    f.write_text("period,department,actual_usd,budget_usd\n2026-01-01,IT,lots,10\n")
    api = Api()
    res = api.build(str(f), _roles(api.inspect(str(f))), _form(tmp_path / "o"))
    assert res["ok"] is False and "Actual (USD)" in res["error"] and "row 2" in res["error"]


def test_headline_variance_equals_net_unfavorable_with_a_revenue_row_under_budget(tmp_path: Path) -> None:
    """A4: expense +100 over budget, revenue 40 under budget (unfavorable): net unfavorable 140, and the
    headline variance, Actual and Budget are net cost, so the card agrees with it."""
    f = tmp_path / "ledger.csv"
    f.write_text("period,department,account,account_type,actual_usd,budget_usd,prior_year_usd\n"
                 "2026-01-01,IT,Cloud,expense,1100,1000,900\n2026-01-01,Sales,Rebates,revenue,60,100,90\n")
    shutil_cfg = ROOT / "datasets" / "budget_actuals.yaml"
    out_csv = tmp_path / "data"
    out_csv.mkdir()
    (out_csv / "budget_actuals.csv").write_text(f.read_text())
    cfg = D.load_config(shutil_cfg)
    cfg.update({"primary_source": str(out_csv), "fallback_source": str(out_csv)})
    ds = tmp_path / "ds.yaml"
    ds.write_text(yaml.safe_dump(cfg))
    vd = D.load(ds)
    assert vd.metrics["unfavorable_usd"].value == 140.0
    assert vd.metrics["variance_usd"].value == 140.0
    assert vd.metrics["actual_usd"].value == 1040.0 and vd.metrics["budget_usd"].value == 900.0  # 1100-60, 1000-100
    assert D.fmt(vd.metrics["variance_usd"]) == "+$140"
    # the workbook states the same arithmetic in Tableau terms
    text = TWB.read_text(encoding="utf-8").replace("&quot;", '"')
    assert "THEN -[actual_usd] ELSE [actual_usd] END" in text and "THEN -[budget_usd] ELSE [budget_usd] END" in text


def test_control_total_hint_says_what_gets_summed() -> None:
    """Variance reconciles the raw Actual sum while the headline is net cost; the app must say so. Others name the column."""
    var = Api().inspect(str(VAR))
    assert "sum of the Actual column" in var["control_hint"] and "net cost" in var["control_hint"]
    sales = Api().inspect(str(SALES))
    assert sales["control_hint"].startswith("Enter the expected sum of Revenue (USD)")
