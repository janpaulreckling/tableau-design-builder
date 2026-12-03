"""pnl_margin through the desktop app's API (headless): an ERP P&L export with its own headers, US dates and
accounting-formatted amounts is matched, mapped, reconciled on the raw sum and written as a validated workbook;
every example routes to its own template; the new synonyms leave every older template's mapping unchanged."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest

from helpers import build_dir
from tdb import paths, twb_validate
from tdb import templates as TL
from tdb.app import api as A
from tdb.app.api import Api

ROOT = paths.ROOT
SAMPLE = ROOT / "examples" / "pnl_margin" / "input" / "pnl_lines.csv"
RENAME = {"period": "Fiscal Period", "segment": "Entity", "line_item": "Account", "category": "Account Type",
          "scenario": "Version", "amount_usd": "Amount"}
EXAMPLES = {"cash_close_review": ("cash_items.csv", "finance_close"), "sales_growth": ("sales_orders.csv", "sales_growth"),
            "finance_variance": ("budget_actuals.csv", "finance_variance"),
            "ops_sla": ("support_tickets.csv", "ops_sla"), "ar_aging": ("open_invoices.csv", "ar_aging"),
            "pnl_margin": ("pnl_lines.csv", "pnl_margin")}
OLDER = ["ar_aging", "finance_close", "finance_variance", "ops_sla", "sales_growth"]
# P&L-like headers: every pnl synonym plus line_item, segment, scenario and a few generic finance headers
PNL_HEADERS = ["line_item", "account", "segment", "entity", "business_unit", "division", "scenario", "version",
               "amount", "net_amount", "balance", "class", "type", "account_type", "month", "pnl_line", "region",
               "product", "fiscal_period", "value", "line", "account_name", "gl_account", "gl_account_name",
               "description", "account_description", "segment_name", "profit_center", "profit_centre", "bu",
               "product_line", "channel", "data_type", "amount_type", "plan_version", "scenario_name", "amount_lc",
               "net_value", "ytd_amount", "account_class", "account_category", "pnl_type", "line_type",
               "category_name", "fs_category"]


def _acct(v: float) -> str:
    return f"(${-v:,.2f})" if v < 0 else f"${v:,.2f}"


def _export(tmp: Path, rows: list[dict[str, str]] | None = None, name: str = "gl_pnl.csv") -> Path:
    rows = rows if rows is not None else list(csv.DictReader(SAMPLE.open(encoding="utf-8")))
    dest = tmp / "in" / name
    dest.parent.mkdir(exist_ok=True)
    with dest.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([RENAME[c] for c in rows[0]])
        for r in rows:
            y, m, d = r["period"].split("-")
            w.writerow([f"{int(m)}/{int(d)}/{y}" if c == "period" else _acct(float(v)) if c == "amount_usd" else v
                        for c, v in r.items()])
    return dest


def _form(out: Path, control: float | None) -> dict[str, Any]:
    return {"audience": "CFO", "decision": "Where are we losing margin?", "control_total": control,
            "out_dir": str(out), "template": None}


def test_erp_export_routes_to_pnl_margin_and_reconciles_on_the_raw_sum(tmp_path: Path) -> None:
    src = _export(tmp_path)
    api = Api()
    info = api.inspect(str(src))
    assert info["ok"] and info["template"]["name"] == "pnl_margin", info
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    assert roles == {"date": "Fiscal Period", "segment": "Entity", "line": "Account", "category": "Account Type",
                     "amount": "Amount", "scenario": "Version"}
    assert "original signs" in info["control_hint"]

    raw = round(sum(float(r["amount_usd"]) for r in csv.DictReader(SAMPLE.open(encoding="utf-8"))), 2)
    out = tmp_path / "out"
    ok = api.build(str(src), roles, _form(out, raw))
    assert ok["ok"], ok
    assert ok["reconciliation"]["status"] == "verified"
    assert ok["validation"]["ok"] and twb_validate.validate(build_dir(out) / "pnl_margin.twb", csv_dir=build_dir(out))["ok"]
    kpis = {k["label"]: (k["value"], k["delta"]) for k in ok["kpis"]}
    assert kpis == {"Revenue": ("$47.54M", "▲ +6.6% vs PY · favorable"), "Gross margin": ("42.8%", "▲ +15 bps vs PY · favorable"),
                    "Operating margin": ("15.3%", "▲ +47 bps vs PY · favorable"),
                    "Operating income": ("$7.26M", "▲ +$657.9K vs PY · favorable")}
    assert any("'Budget' (390 rows)" in w for w in ok["warnings"])
    copy = list(csv.DictReader((build_dir(out) / "pnl_lines.csv").open(encoding="utf-8")))
    assert copy[0]["period"] == "2024-11-01" and copy[0]["amount_usd"] == "999590.25"  # ISO dates, plain numbers
    assert {r["comp_period"] for r in copy} == {"Current", "Prior", ""}

    assert api.build(str(src), roles, _form(tmp_path / "o2", None))["reconciliation"]["status"] == "not_reconciled"
    assert api.build(str(src), roles, _form(tmp_path / "o3", raw + 10))["reconciliation"]["status"] == "failed"


def test_one_year_without_scenario_column_builds_without_deltas_and_says_why(tmp_path: Path) -> None:
    rows = [{k: v for k, v in r.items() if k != "scenario"} for r in csv.DictReader(SAMPLE.open(encoding="utf-8"))
            if r["scenario"] == "Actual" and r["period"] >= "2025-11-01"]
    src = _export(tmp_path, rows, "one_year.csv")
    api = Api()
    info = api.inspect(str(src))
    assert info["template"]["name"] == "pnl_margin"
    ok = api.build(str(src), {r["role"]: r["column"] for r in info["roles"] if r["column"]}, _form(tmp_path / "o", None))
    assert ok["ok"], ok
    assert all(k["delta"] == "" for k in ok["kpis"]) and len(ok["kpis"]) == 4
    assert any("No like-for-like prior year" in w for w in ok["warnings"])
    copy = list(csv.DictReader((build_dir(tmp_path / "o") / "pnl_lines.csv").open(encoding="utf-8")))
    assert {r["py_note"] for r in copy} == {"No prior year in the file"} and {r["py_ok"] for r in copy} == {"0"}
    assert {r["scenario"] for r in copy} == {""}  # optional column added blank: every row is Actual


@pytest.mark.parametrize("example", sorted(EXAMPLES))
def test_every_example_routes_to_its_own_template_in_the_cli_and_the_app(example: str) -> None:
    csv_name, template = EXAMPLES[example]
    src = ROOT / "examples" / example / "input" / csv_name
    assert TL.match(src).name == template
    info = Api().inspect(str(src))
    assert info["ok"] and info["template"]["name"] == template


def test_pnl_synonyms_leave_every_older_template_mapping_unchanged() -> None:
    """All P&L-like headers at once sit next to each older template's own columns (dropped one at a time). The
    proposed mapping must equal the baseline frozen from the code before pnl_margin existed (commit 843e7e4).
    A new pnl synonym must join PNL_HEADERS, and both baselines be re-frozen from that commit."""
    pnl_synonyms = {*A.SYNONYMS["line_item"], *A.SYNONYMS["segment"], *A.SYNONYMS["scenario"],
                    *(s for syns in A.KIND_SYNONYMS["pnl"].values() for s in syns)}
    assert pnl_synonyms <= set(PNL_HEADERS), sorted(pnl_synonyms - set(PNL_HEADERS))
    baseline: dict[str, dict[str, str]] = json.loads(
        (ROOT / "tests" / "fixtures" / "pnl_margin" / "synonym_baseline.json").read_text())
    seen = set()
    for name in OLDER:
        contract = A._contract(name)
        new_roles = {"sla_met"}  # optional roles added after the baseline was frozen
        cols = [c for r, c in contract["roles"].items() if r not in new_roles]
        for drop in [None, *cols]:
            header = [c for c in cols if c != drop] + PNL_HEADERS
            got = {r["role"]: r["column"] for r in A._propose(header, contract, A._required_columns(name))
                   if r["column"] and r["role"] not in new_roles}
            key = f"{name}|{drop or ''}"
            seen.add(key)
            assert got == baseline[key], key
    assert seen == set(baseline) and {k.split("|")[0] for k in seen} == set(OLDER)


def test_no_pnl_header_alone_fills_an_older_template_role_it_did_not_fill_before() -> None:
    """One P&L-like header at a time in place of one dropped column, so an older synonym listed earlier in the
    header cannot hide a new match. Which headers the dropped role takes must equal the pre-pnl_margin probe."""
    probes: dict[str, dict[str, str]] = json.loads(
        (ROOT / "tests" / "fixtures" / "pnl_margin" / "synonym_probes.json").read_text())
    got: dict[str, dict[str, str]] = {}
    for name in OLDER:
        contract = A._contract(name)
        cols, req = list(contract["roles"].values()), A._required_columns(name)
        for role, drop in contract["roles"].items():
            for extra in PNL_HEADERS:
                header = [c for c in cols if c != drop] + [extra]
                hit = next(r["column"] for r in A._propose(header, contract, req) if r["role"] == role)
                if hit:
                    got.setdefault(f"{name}|{drop}", {})[extra] = hit
    assert got == probes
