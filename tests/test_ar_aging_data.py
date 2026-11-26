"""ar_aging data side: aging rules, the DSO / average-days-past-due switch, the CSV copy and reconciliation."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

import pytest

from tdb import data as D
from tdb import derive, paths
from tdb import receivables as R

ROOT = paths.ROOT
CONTRACT = ROOT / "datasets" / "open_invoices.yaml"
CFG = D.load_config(CONTRACT)
ROLES: dict[str, str] = CFG["roles"]
SAMPLE = ROOT / "examples" / "ar_aging" / "input" / "open_invoices.csv"
AS_OF = "2026-11-30"


def _row(inv: str = "I1", cust: str = "A", inv_date: str = "2026-10-01", due: str = "2026-10-31",
         open_amt: str = "100", invoiced: str = "100", status: str = "Open", paid: str = "",
         as_of: str = AS_OF) -> dict[str, str]:
    return {"invoice_id": inv, "customer": cust, "invoice_date": inv_date, "due_date": due, "open_amount": open_amt,
            "invoice_amount": invoiced, "payment_terms": "Net 30", "collector": "X", "invoice_status": status,
            "paid_date": paid, "as_of_date": as_of}


@pytest.mark.parametrize(("dpd", "bucket"), [(-5, "Current"), (0, "Current"), (1, "1-30"), (30, "1-30"),
                                             (31, "31-60"), (60, "31-60"), (61, "61-90"), (90, "61-90"),
                                             (91, "90+"), (None, R.NO_DUE)])
def test_bucket_edges(dpd: int | None, bucket: str) -> None:
    assert R.bucket_for(dpd) == bucket


def test_days_past_due_from_the_as_of_date_and_risk_starts_at_61() -> None:
    rows = [_row("a", due="2026-11-30"), _row("b", due="2026-10-31"), _row("c", due="2026-09-30"),
            _row("d", due="2026-10-01")]
    as_of, inv = R.classify_rows(rows, ROLES, CFG)
    assert as_of == date(2026, 11, 30)
    assert [(i.days_past_due, i.bucket) for i in inv] == [(0, "Current"), (30, "1-30"), (61, "61-90"), (60, "31-60")]
    assert [i.risk(R.risk_from(CFG)) for i in inv] == [0, 0, 100, 0]
    assert [i.overdue for i in inv] == [0, 100, 100, 100]


def test_credit_notes_and_paid_rows_stay_out_of_aging_overdue_and_risk() -> None:
    rows = [_row("i", open_amt="500", due="2026-08-01"), _row("cn", open_amt="-120", due="2026-08-01"),
            _row("p", open_amt="0", status="Paid", paid="2026-09-01", due="2026-08-01"),
            _row("p2", open_amt="999", status="Closed", due="2026-08-01")]  # paid status wins over a stale amount
    _, inv = R.classify_rows(rows, ROLES, CFG)
    assert [i.bucket for i in inv] == ["90+", R.CREDIT, R.PAID, R.PAID]
    m = R.compute_metrics(rows, ROLES, CFG)
    assert (m["open_ar"], m["overdue_usd"], m["risk_usd"], m["open_count"]) == (500, 500, 500, 1)
    assert m["control_sum"] == 380 and m["credits"] == -120  # unpaid rows only, credit included


def test_paid_date_marks_a_row_paid_when_status_is_blank() -> None:
    assert R.is_paid(_row(status="", paid="2026-09-01"), ROLES)
    assert not R.is_paid(_row(status="Partially paid", paid="2026-09-01"), ROLES)
    assert not R.is_paid(_row(status="", paid=""), ROLES)


def test_as_of_fallback_order_column_then_contract_then_latest_invoice() -> None:
    rows = [_row(as_of="", inv_date="2026-11-12"), _row(as_of="", inv_date="2026-11-20")]
    assert R.as_of_date(rows, ROLES, CFG) == date(2026, 11, 20)
    assert R.as_of_date(rows, ROLES, {**CFG, "as_of": "2026-12-31"}) == date(2026, 12, 31)
    assert R.as_of_date([_row(as_of="12/15/2026")], ROLES, CFG) == date(2026, 12, 15)


def test_dso_with_paid_rows_and_fallbacks_with_the_reason() -> None:
    open_row = _row("o", inv_date="2026-11-01", due="2026-11-15", open_amt="300", invoiced="300")
    paid_row = _row("p", inv_date="2026-10-01", open_amt="0", invoiced="600", status="Paid", paid="2026-10-20")
    k = R.compute_metrics([open_row, paid_row], ROLES, CFG)["kpi4"]
    assert (k.label, k.days) == (R.DSO_LABEL, 30)  # 300 open / 900 billed in 90 days x 90
    open_only = R.compute_metrics([open_row], ROLES, CFG)["kpi4"]
    assert (open_only.label, open_only.days) == (R.AVG_LABEL, 15)
    assert "DSO needs paid invoices in the file" in open_only.context
    old_paid = _row("p", inv_date="2026-01-05", open_amt="0", invoiced="600", status="Paid", paid="2026-02-01")
    old_open = _row("o", inv_date="2026-02-01", due="2026-03-01", open_amt="300")
    zero = R.compute_metrics([old_open, old_paid], ROLES, CFG)["kpi4"]  # nothing invoiced in the window
    assert zero.label == R.AVG_LABEL and "last 90 days" in zero.context and zero.days == 274
    no_amounts = [{**r, "invoice_amount": ""} for r in (open_row, paid_row)]
    assert "invoice amount" in R.compute_metrics(no_amounts, ROLES, CFG)["kpi4"].context
    nothing_overdue = R.compute_metrics([_row(due="2026-12-31")], ROLES, CFG)["kpi4"]
    assert nothing_overdue.days == 0


def test_csv_copy_has_the_interface_columns_and_ties_out(tmp_path: Path) -> None:
    out = tmp_path / "o.csv"
    assert derive.enrich(SAMPLE, out, "receivables", CFG) == derive.AR_DERIVED
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert list(rows[0]) == [ROLES[r] for r in derive.AR_RAW_ROLES] + derive.AR_DERIVED
    vd = D.load(CONTRACT)
    buckets = sum(float(r["open_positive"]) for r in rows if r["aging_bucket"] in R.BUCKETS)
    assert round(buckets, 2) == vd.metrics["open_ar"].value
    assert {r["kpi4_label"] for r in rows} == {vd.metrics["kpi4_days"].label}
    assert {int(r["kpi4_days"]) for r in rows} == {vd.metrics["kpi4_days"].value}
    order = {r["aging_bucket"]: int(r["bucket_order"]) for r in rows}
    assert sorted((v, k) for k, v in order.items() if k in R.BUCKETS) == [(i + 1, b) for i, b in enumerate(R.BUCKETS)]
    top = sorted({(int(r["customer_rank"]), r["customer"]) for r in rows if r["customer_tier"] == "Top 3"})
    assert [rk for rk, _ in top] == [1, 2, 3]
    windows = {r["due_window"] for r in rows} - {""}
    assert windows <= set(R.DUE_WINDOWS) and all(r["aging_bucket"] == "Current" for r in rows if r["due_window"])


@pytest.mark.parametrize("contract_has_as_of", [True, False])
def test_input_without_an_as_of_column_gets_one_as_of_header(tmp_path: Path, contract_has_as_of: bool) -> None:
    """No as_of_date column in the source, with and without the optional `as_of` role in the contract: the copy
    still has unique headers, and its single as_of falls back to the latest invoice date."""
    src_rows = list(csv.DictReader(SAMPLE.open(encoding="utf-8")))
    src = tmp_path / "no_as_of.csv"
    with src.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, [c for c in src_rows[0] if c != "as_of_date"], extrasaction="ignore")
        w.writeheader()
        w.writerows(src_rows)
    roles = ROLES if contract_has_as_of else {r: c for r, c in ROLES.items() if r != "as_of"}
    out = tmp_path / "o.csv"
    derive.enrich(src, out, "receivables", {**CFG, "roles": roles})
    header = next(csv.reader(out.open(encoding="utf-8")))
    assert len(header) == len(set(header)) == len(derive.AR_RAW_ROLES) + len(derive.AR_DERIVED)
    assert "as_of_date" not in header and header.count("as_of") == 1
    latest = max(date.fromisoformat(r["invoice_date"]) for r in src_rows)
    assert {r["as_of"] for r in csv.DictReader(out.open(encoding="utf-8"))} == {latest.isoformat()}


def test_sample_has_paid_rows_credits_and_an_informative_accent() -> None:
    vd = D.load(CONTRACT)
    statuses = {r["invoice_status"] for r in vd.items}
    assert statuses == {"Paid", "Open", "Partially paid"}
    assert vd.metrics["kpi4_days"].label == "DSO" and 30 <= vd.metrics["kpi4_days"].value <= 120
    assert 0.3 <= vd.metrics["overdue_pct"].value <= 0.6
    risk = vd.metrics["risk_usd"].value / vd.metrics["open_ar"].value
    assert 0.1 <= risk <= 0.35  # the 61+ accent marks a minority of the money
    assert any(float(r["open_amount"]) < 0 for r in vd.items)


def test_reconciliation_sums_open_amount_over_unpaid_rows(tmp_path: Path) -> None:
    vd = D.load(CONTRACT)
    total = R.compute_metrics(vd.items, vd.roles, vd.config)["control_sum"]
    assert vd.reconciliation["status"] == "not_reconciled"
    vd.control_total = total
    assert D._reconcile(vd)["status"] == "verified"
    vd.control_total = total + 1
    assert D._reconcile(vd)["status"] == "failed"
    assert D.fmt(vd.metrics["kpi4_days"]).endswith(" days")


def test_every_fourth_card_context_fits_on_the_card() -> None:
    """Tableau Desktop cut 'Days of sales outstanding, last 90 days of invo..' at 1280x860."""
    texts = [R.DSO_CONTEXT, "DSO needs paid invoices in the file", "DSO needs invoices from the last 90 days",
             "DSO needs the invoice amount column"]
    src = (ROOT / "src" / "tdb" / "receivables.py").read_text(encoding="utf-8")
    assert all(t in src for t in texts) and max(len(t) for t in texts) <= R.CONTEXT_MAX
