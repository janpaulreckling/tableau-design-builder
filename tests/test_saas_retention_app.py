"""saas_retention through the desktop app's API (headless): a billing-system MRR export with its own headers, US dates
and formatted amounts is matched, mapped, reconciled on ending MRR and written as a validated workbook; every
example routes to its own template; the MRR synonyms leave every older template's mapping and routing unchanged."""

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
SAMPLE = ROOT / "examples" / "saas_retention" / "input" / "mrr_by_customer.csv"
FIXTURES = ROOT / "tests" / "fixtures" / "saas_retention"
RENAME = {"customer_id": "Account ID", "customer_name": "Company", "segment": "Plan", "month": "Billing Month",
          "mrr": "Monthly Recurring Revenue"}
EXAMPLES = {"cash_close_review": ("cash_items.csv", "finance_close"), "sales_growth": ("sales_orders.csv", "sales_growth"),
            "finance_variance": ("budget_actuals.csv", "finance_variance"),
            "ops_sla": ("support_tickets.csv", "ops_sla"), "ar_aging": ("open_invoices.csv", "ar_aging"),
            "pnl_margin": ("pnl_lines.csv", "pnl_margin"), "saas_retention": ("mrr_by_customer.csv", "saas_retention")}
OLDER = ["ar_aging", "finance_close", "finance_variance", "ops_sla", "pnl_margin", "sales_growth"]
# MRR-like headers: the contract's five columns plus every subscriptions synonym. The baselines in FIXTURES were
# frozen from commit 10a107c (before these synonyms existed); a new synonym joins this list and both are re-frozen.
SAAS_HEADERS = ["customer_id", "customer_name", "segment", "month", "mrr",
                "account_id", "client_id", "subscriber_id", "company_id", "cust_id", "customer_number", "customer_key",
                "account_number", "customer", "account_name", "company", "company_name", "client", "client_name",
                "account", "plan", "plan_name", "tier", "subscription_plan", "customer_segment", "package",
                "pricing_plan", "period", "date", "billing_month", "invoice_month", "month_start", "snapshot_month",
                "revenue_month", "billing_period", "monthly_recurring_revenue", "mrr_usd", "recurring_revenue",
                "subscription_revenue", "mrr_amount", "monthly_mrr", "current_mrr"]


def _export(tmp: Path, rows: list[dict[str, str]] | None = None, name: str = "billing_mrr.csv") -> Path:
    rows = rows if rows is not None else list(csv.DictReader(SAMPLE.open(encoding="utf-8")))
    dest = tmp / "in" / name
    dest.parent.mkdir(exist_ok=True)
    with dest.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([RENAME[c] for c in rows[0]])
        for r in rows:
            y, m, d = r["month"].split("-")
            w.writerow([f"{int(m)}/{int(d)}/{y}" if c == "month" else f"${float(v):,.2f}" if c == "mrr" else v
                        for c, v in r.items()])
    return dest


def _form(out: Path, control: float | None) -> dict[str, Any]:
    return {"audience": "CRO", "decision": "Which segments need a retention play?", "control_total": control,
            "out_dir": str(out), "template": None,
            # the samples answer the pre-build questions explicitly (src/tdb/app/api.py assess)
            "duplicate_policy": "last_row", "snapshot_complete": True}


def test_billing_export_routes_to_saas_retention_and_reconciles_on_ending_mrr(tmp_path: Path) -> None:
    src = _export(tmp_path)
    api = Api()
    info = api.inspect(str(src))
    assert info["ok"] and info["template"]["name"] == "saas_retention", info
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    assert roles == {"id": "Account ID", "customer": "Company", "segment": "Plan", "date": "Billing Month",
                     "amount": "Monthly Recurring Revenue"}
    assert "latest month" in info["control_hint"]

    out = tmp_path / "out"
    ok = api.build(str(src), roles, _form(out, 2_571_700))
    assert ok["ok"], ok
    assert ok["reconciliation"]["status"] == "verified"
    assert ok["validation"]["ok"] and twb_validate.validate(build_dir(out) / "saas_retention.twb", csv_dir=build_dir(out))["ok"]
    kpis = {k["label"]: (k["value"], k["delta"]) for k in ok["kpis"]}
    assert kpis == {"Ending MRR": ("$2.57M", "▲ +2.0% vs last month · favorable"),
                    "Net new MRR": ("+$50.4K", "▼ -$37.9K vs last month · unfavorable"),
                    "Net revenue retention": ("104.1%", ""), "Logo churn": ("0.6%", "")}
    copy = list(csv.DictReader((build_dir(out) / "mrr_by_customer.csv").open(encoding="utf-8")))
    assert copy[0]["month"].endswith("-01") and "," not in copy[0]["mrr"]  # ISO months, plain numbers
    assert {r["row_type"] for r in copy} == {"source", "churn"}

    assert api.build(str(src), roles, _form(tmp_path / "o2", None))["reconciliation"]["status"] == "not_reconciled"
    assert api.build(str(src), roles, _form(tmp_path / "o3", 2_571_710))["reconciliation"]["status"] == "failed"


def test_export_without_name_and_plan_builds_with_one_segment(tmp_path: Path) -> None:
    rows = [{k: v for k, v in r.items() if k in ("customer_id", "month", "mrr")}
            for r in csv.DictReader(SAMPLE.open(encoding="utf-8"))]
    src = _export(tmp_path, rows, "ids_only.csv")
    api = Api()
    info = api.inspect(str(src))
    assert info["template"]["name"] == "saas_retention"
    ok = api.build(str(src), {r["role"]: r["column"] for r in info["roles"] if r["column"]}, _form(tmp_path / "o", None))
    assert ok["ok"] and ok["validation"]["ok"], ok
    copy = list(csv.DictReader((build_dir(tmp_path / "o") / "mrr_by_customer.csv").open(encoding="utf-8")))
    assert {r["segment"] for r in copy} == {"All customers"}
    assert all(r["customer_name"] == r["customer_id"] for r in copy)  # no name: the ID labels the customer


def test_a_cash_export_missing_one_role_is_not_built_as_saas(tmp_path: Path) -> None:
    """Role names like id, date and amount are shared; the build stays with the template that knows every role."""
    src = ROOT / "examples" / "cash_close_review" / "input" / "cash_items.csv"
    info = Api().inspect(str(src))
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"] and r["role"] != "tier"}
    res = Api().build(str(src), roles, _form(tmp_path / "o", None))
    assert res["ok"] is False and "Match tier" in res["error"], res


@pytest.mark.parametrize("example", sorted(EXAMPLES))
def test_every_example_routes_to_its_own_template_in_the_cli_and_the_app(example: str) -> None:
    csv_name, template = EXAMPLES[example]
    src = ROOT / "examples" / example / "input" / csv_name
    assert TL.match(src).name == template
    info = Api().inspect(str(src))
    assert info["ok"] and info["template"]["name"] == template


@pytest.mark.parametrize("example", sorted(set(EXAMPLES) - {"saas_retention"}))
def test_mrr_headers_next_to_an_older_example_do_not_change_its_routing(example: str, tmp_path: Path) -> None:
    """Every MRR-like header added as an empty column to an older example: it still goes to its own template."""
    csv_name, template = EXAMPLES[example]
    src = ROOT / "examples" / example / "input" / csv_name
    rows = list(csv.reader(src.open(encoding="utf-8-sig")))
    extra = [h for h in SAAS_HEADERS if h not in rows[0]]
    dest = tmp_path / csv_name
    with dest.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([rows[0] + extra, *(r + [""] * len(extra) for r in rows[1:])])
    info = Api().inspect(str(dest))
    assert info["ok"] and info["template"]["name"] == template, info.get("template")


def test_saas_synonyms_leave_every_older_template_mapping_unchanged() -> None:
    """All MRR-like headers at once next to each older template's own columns (dropped one at a time): the proposed
    mapping equals the baseline frozen before the subscriptions synonyms existed."""
    saas_synonyms = {s for syns in A.KIND_SYNONYMS["subscriptions"].values() for s in syns}
    assert saas_synonyms <= set(SAAS_HEADERS), sorted(saas_synonyms - set(SAAS_HEADERS))
    baseline: dict[str, dict[str, str]] = json.loads((FIXTURES / "synonym_baseline.json").read_text())
    seen = set()
    for name in OLDER:
        contract = A._contract(name)
        new_roles = {"sla_met"}  # optional roles added after the baseline was frozen
        cols = [c for r, c in contract["roles"].items() if r not in new_roles]
        for drop in [None, *cols]:
            header = [c for c in cols if c != drop] + SAAS_HEADERS
            got = {r["role"]: r["column"] for r in A._propose(header, contract, A._required_columns(name))
                   if r["column"] and r["role"] not in new_roles}
            key = f"{name}|{drop or ''}"
            seen.add(key)
            assert got == baseline[key], key
    assert seen == set(baseline) and {k.split("|")[0] for k in seen} == set(OLDER)


def test_no_mrr_header_alone_fills_an_older_template_role_it_did_not_fill_before() -> None:
    """One MRR-like header at a time in place of one dropped column: which headers the dropped role takes must equal
    the probe frozen before the subscriptions synonyms existed."""
    probes: dict[str, dict[str, str]] = json.loads((FIXTURES / "synonym_probes.json").read_text())
    got: dict[str, dict[str, str]] = {}
    for name in OLDER:
        contract = A._contract(name)
        cols, req = list(contract["roles"].values()), A._required_columns(name)
        for role, drop in contract["roles"].items():
            for extra in SAAS_HEADERS:
                header = [c for c in cols if c != drop] + [extra]
                hit = next(r["column"] for r in A._propose(header, contract, req) if r["role"] == role)
                if hit:
                    got.setdefault(f"{name}|{drop}", {})[extra] = hit
    assert got == probes


@pytest.mark.parametrize("example", sorted(EXAMPLES))
def test_every_example_builds_into_its_own_template_with_any_one_role_left_out(example: str, tmp_path: Path) -> None:
    """Api.build ranks templates by roles they do not know, then by required roles missing: the proposed mapping
    builds into the example's own template, and with any one role left out the build either still lands there or
    names that template's own missing column."""
    csv_name, template = EXAMPLES[example]
    src = ROOT / "examples" / example / "input" / csv_name
    info = Api().inspect(str(src))
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    res = Api().build(str(src), roles, _form(tmp_path / "all", None))
    assert res["ok"] and res["template"] == template, res.get("error")
    own = A._contract(template)["roles"]
    for role in roles:
        res = Api().build(str(src), {r: c for r, c in roles.items() if r != role}, _form(tmp_path / role, None))
        if res["ok"]:
            assert res["template"] == template, (role, res["template"])
        else:
            assert f"({own[role]})" in res["error"], (role, res["error"])
