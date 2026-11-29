"""ar_aging through the desktop app's API (headless): an ERP export with its own headers and US dates is matched,
mapped, reconciled on the unpaid open amounts and written as a validated workbook; the new synonyms leave every
older template's mapping unchanged."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from helpers import build_dir
from tdb import paths, twb_validate
from tdb import receivables as R
from tdb.app import api as A
from tdb.app.api import Api

ROOT = paths.ROOT
SAMPLE = ROOT / "examples" / "ar_aging" / "input" / "open_invoices.csv"
RENAME = {"invoice_id": "Invoice No", "customer": "Customer", "invoice_date": "Invoice Date", "due_date": "Due Date",
          "open_amount": "Balance", "invoice_amount": "Amount", "payment_terms": "Terms", "collector": "Owner",
          "invoice_status": "Status", "paid_date": "Paid On", "as_of_date": "Report Date"}
DATE_COLS = ("invoice_date", "due_date", "paid_date", "as_of_date")


def _us(d: str) -> str:
    if not d:
        return d
    y, m, day = d.split("-")
    return f"{int(m)}/{int(day)}/{y}"


def _export(tmp: Path) -> Path:
    rows = list(csv.DictReader(SAMPLE.open(encoding="utf-8")))
    dest = tmp / "in" / "ar_ledger.csv"
    dest.parent.mkdir()
    with dest.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([RENAME[c] for c in rows[0]])
        for r in rows:
            w.writerow([_us(v) if c in DATE_COLS else (f"${float(v):,.2f}" if c == "open_amount" else v)
                        for c, v in r.items()])
    return dest


def _form(out: Path, control: float | None) -> dict[str, Any]:
    return {"audience": "Controller", "decision": "Who do we call first?", "control_total": control,
            "out_dir": str(out), "template": None}


def test_erp_export_routes_to_ar_aging_and_reconciles_on_unpaid_open_amounts(tmp_path: Path) -> None:
    src = _export(tmp_path)
    api = Api()
    info = api.inspect(str(src))
    assert info["ok"] and info["template"]["name"] == "ar_aging", info
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    assert roles == {"id": "Invoice No", "customer": "Customer", "date": "Invoice Date", "due": "Due Date",
                     "amount": "Balance", "invoiced": "Amount", "terms": "Terms", "owner": "Owner",
                     "status": "Status", "paid_date": "Paid On", "as_of": "Report Date"}
    assert "unpaid" in info["control_hint"]

    rows = list(csv.DictReader(SAMPLE.open(encoding="utf-8")))
    control = round(sum(float(r["open_amount"]) for r in rows if r["invoice_status"] != "Paid"), 2)
    out = tmp_path / "out"
    ok = api.build(str(src), roles, _form(out, control))
    assert ok["ok"], ok
    assert ok["reconciliation"]["status"] == "verified"
    assert ok["validation"]["ok"] and twb_validate.validate(build_dir(out) / "ar_aging.twb", csv_dir=build_dir(out))["ok"]
    kpis = {k["label"]: k["value"] for k in ok["kpis"]}
    assert set(kpis) == {"Open AR", "Overdue share", "Over 60 days past due", "DSO"}
    assert kpis["DSO"].endswith(" days") and all(k["delta"] == "" for k in ok["kpis"])  # a snapshot: no arrows
    copy = list(csv.DictReader((build_dir(out) / "open_invoices.csv").open(encoding="utf-8")))
    assert copy[0]["invoice_date"] == rows[0]["invoice_date"]  # US input, ISO in the workbook's copy
    assert {r["aging_bucket"] for r in copy} == {*R.BUCKETS, R.CREDIT, R.PAID}

    assert api.build(str(src), roles, _form(tmp_path / "o2", None))["reconciliation"]["status"] == "not_reconciled"
    assert api.build(str(src), roles, _form(tmp_path / "o3", control + 10))["reconciliation"]["status"] == "failed"


def test_open_only_export_shows_average_days_past_due_with_the_reason(tmp_path: Path) -> None:
    rows = [r for r in csv.DictReader(SAMPLE.open(encoding="utf-8")) if r["invoice_status"] != "Paid"]
    src = tmp_path / "open_only.csv"
    with src.open("w", newline="", encoding="utf-8") as f:
        keep = ["invoice_id", "customer", "invoice_date", "due_date", "open_amount"]
        w = csv.DictWriter(f, fieldnames=keep, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    api = Api()
    info = api.inspect(str(src))
    assert info["template"]["name"] == "ar_aging"
    ok = api.build(str(src), {r["role"]: r["column"] for r in info["roles"] if r["column"]}, _form(tmp_path / "o", None))
    assert ok["ok"], ok
    assert "Avg days past due" in {k["label"] for k in ok["kpis"]}
    copy = list(csv.DictReader((build_dir(tmp_path / "o") / "open_invoices.csv").open(encoding="utf-8")))
    assert {r["kpi4_label"] for r in copy} == {"Avg days past due"}
    assert {r["kpi4_context"] for r in copy} == {"DSO needs paid invoices in the file"}


def test_ar_synonyms_leave_every_older_template_mapping_unchanged() -> None:
    """Status/paid/balance-like headers sit next to each older template's own columns (dropped one at a time).
    The proposed mapping must equal the baseline frozen from the synonym table before ar_aging existed."""
    baseline: dict[str, dict[str, str]] = json.loads(
        (ROOT / "tests" / "fixtures" / "ar_aging" / "synonym_baseline.json").read_text())
    extras = ["status", "paid", "balance", "amount", "due", "terms", "invoice", "owner", "as_of", "debtor",
              "payment_date", "outstanding", "report_date"]
    seen = set()
    for name in sorted({k.split("|")[0] for k in baseline}):
        contract = A._contract(name)
        new_roles = {"sla_met"}  # optional roles added after the baseline was frozen
        cols = [c for r, c in contract["roles"].items() if r not in new_roles]
        for drop in [None, *cols]:
            header = [c for c in cols if c != drop] + extras
            got = {r["role"]: r["column"] for r in A._propose(header, contract, A._required_columns(name))
                   if r["column"] and r["role"] not in new_roles}
            key = f"{name}|{drop or ''}"
            seen.add(key)
            assert got == baseline[key], key
    assert seen == set(baseline) and {k.split("|")[0] for k in seen} >= {"ops_sla", "finance_close"}
