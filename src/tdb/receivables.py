"""Accounts receivable rules (stdlib only): as-of date, days past due, aging buckets, the four KPIs and the
DSO / average-days-past-due switch.

One implementation shared by `derive.py` (columns written into the workbook's CSV copy) and `data.py`
(the app's KPI cards), so the numbers in the app and in the workbook cannot drift apart.

Rules (see datasets/open_invoices.yaml):
- A row is PAID when its status says so (paid, closed, cleared, settled) or, without a status column, when it
  has a paid date. Paid rows never count in aging, Open AR or the control total; they only feed DSO.
- As-of date: the latest as_of_date value in the file, else the contract's `as_of`, else the latest invoice date.
- Days past due = as-of date minus due date. Zero or negative is Current; then 1-30, 31-60, 61-90, 90+.
- A negative open amount is a credit note: its own bucket "Credit", never netted inside an aging bucket and
  never part of overdue or risk money. Open AR counts open invoices (positive amounts) only.
- DSO = Open AR / (invoice amount dated in the 90 days up to the as-of date) x 90, shown only when the file has
  paid rows (otherwise the invoices of the period are not all there). Without paid rows, or with nothing
  invoiced in the window, the card shows the amount-weighted average days past due of the overdue invoices
  and its context line says why.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from . import numparse
from .sla import parse_ts

BUCKETS = ["Current", "1-30", "31-60", "61-90", "90+"]  # the aging views show these, in this order
DUE_WINDOWS = ["0-15 days", "16-30 days", "31-45 days", "46-60 days", "Over 60 days"]  # not-yet-due money, by days to due
CREDIT, PAID, NO_DUE = "Credit", "Paid", "No due date"
PAID_WORDS = {"paid", "closed", "cleared", "settled", "fully paid", "yes", "true", "1"}
DSO_WINDOW_DAYS = 90
DSO_LABEL, AVG_LABEL = "DSO", "Avg days past due"
DSO_CONTEXT = "Based on the last 90 days of invoicing"
CONTEXT_MAX = 40  # characters that fit on a KPI card's grey line at 1280x860 (checked in Tableau Desktop)


def _num(raw: str | None) -> float:
    """Blank is 0; the formats and rejections of src/tdb/numparse.py."""
    return numparse.amount_or_zero(raw)


def _day(raw: str | None) -> date | None:
    ts = parse_ts(raw)
    return ts.date() if ts else None


def bucket_for(days_past_due: int | None) -> str:
    if days_past_due is None:
        return NO_DUE
    if days_past_due <= 0:
        return "Current"
    if days_past_due <= 30:
        return "1-30"
    if days_past_due <= 60:
        return "31-60"
    if days_past_due <= 90:
        return "61-90"
    return "90+"


def risk_from(cfg: Mapping[str, Any]) -> int:
    return int(cfg.get("risk_from_days", 61))


@dataclass(frozen=True)
class Invoice:
    customer: str
    invoice_date: date | None
    paid: bool
    open_amount: float       # as written in the file (credit notes negative); 0 for paid rows
    invoiced: float          # invoice amount when the file has one, else 0
    days_past_due: int | None
    bucket: str              # Paid | Credit | No due date | Current | 1-30 | 31-60 | 61-90 | 90+

    @property
    def open_positive(self) -> float:
        return self.open_amount if not self.paid and self.open_amount > 0 else 0.0

    @property
    def overdue(self) -> float:
        return self.open_positive if (self.days_past_due or 0) > 0 else 0.0

    def risk(self, from_days: int) -> float:
        return self.open_positive if (self.days_past_due or 0) >= from_days else 0.0

    @property
    def not_yet_due(self) -> float:
        return self.open_positive if self.days_past_due is not None and self.days_past_due <= 0 else 0.0


def is_paid(row: Mapping[str, str | None], roles: Mapping[str, str]) -> bool:
    """A non-blank status decides; a blank or missing status falls back to the paid date."""
    status = (row.get(roles.get("status") or "") or "").strip().lower()
    if status:
        return status in PAID_WORDS
    return bool((row.get(roles.get("paid_date") or "") or "").strip())


def has_invoice_amounts(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str]) -> bool:
    col = roles.get("invoiced")
    return bool(col) and any((r.get(col or "") or "").strip() for r in rows)


def as_of_date(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str], cfg: Mapping[str, Any]) -> date | None:
    return as_of_with_source(rows, roles, cfg)[0]


def as_of_with_source(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str],
                      cfg: Mapping[str, Any]) -> tuple[date | None, str]:
    """A date set explicitly (the app's override, or the contract) wins over an as-of column."""
    col = roles.get("as_of")
    if cfg.get("as_of"):
        d = _day(str(cfg["as_of"]))
        if d is None:
            raise ValueError(f"The as-of date '{cfg['as_of']}' is not a date such as 2026-03-31.")
        return d, "set explicitly"
    stamps = [d for d in (_day(r.get(col)) for r in rows) if d] if col else []
    if stamps:
        return max(stamps), f"the latest value in column '{col}'"
    dates = [d for d in (_day(r.get(roles["date"])) for r in rows) if d]
    return (max(dates), "inferred: the latest invoice date in the file") if dates else (None, "not found")


def classify_rows(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str],
                  cfg: Mapping[str, Any]) -> tuple[date | None, list[Invoice]]:
    as_of = as_of_date(rows, roles, cfg)
    inv_col = roles.get("invoiced")
    out = []
    for r in rows:
        paid = is_paid(r, roles)
        amount = 0.0 if paid else _num(r.get(roles["amount"]))
        due = _day(r.get(roles["due"]))
        dpd = (as_of - due).days if (as_of and due) else None
        if paid:
            bucket = PAID
        elif amount < 0:
            bucket = CREDIT
        else:
            bucket = bucket_for(dpd)
        out.append(Invoice((r.get(roles["customer"]) or "").strip(), _day(r.get(roles["date"])), paid, amount,
                           _num(r.get(inv_col)) if inv_col else 0.0, None if paid else dpd, bucket))
    return as_of, out


@dataclass(frozen=True)
class Kpi4:
    """The fourth KPI card: DSO when it can be computed honestly, else average days past due."""
    label: str
    context: str
    days: int


def kpi4(invoices: list[Invoice], as_of: date | None, has_invoiced: bool) -> Kpi4:
    open_ar = sum(i.open_positive for i in invoices)
    if any(i.paid for i in invoices) and has_invoiced and as_of is not None:
        start = as_of - timedelta(days=DSO_WINDOW_DAYS)
        billed = sum(i.invoiced for i in invoices if i.invoice_date and start < i.invoice_date <= as_of)
        if billed > 0:
            return Kpi4(DSO_LABEL, DSO_CONTEXT, int(round(open_ar / billed * DSO_WINDOW_DAYS)))
        why = "DSO needs invoices from the last 90 days"
    elif not any(i.paid for i in invoices):
        why = "DSO needs paid invoices in the file"
    else:
        why = "DSO needs the invoice amount column"
    overdue = [i for i in invoices if i.overdue > 0]
    total = sum(i.overdue for i in overdue)
    days = int(round(sum(i.overdue * (i.days_past_due or 0) for i in overdue) / total)) if total else 0
    return Kpi4(AVG_LABEL, why, days)  # the label already says what the number is; the line says why


def due_window(inv: Invoice) -> str:
    """Days until the due date for open money that is not yet due ('' for everything else)."""
    if inv.not_yet_due <= 0 or inv.days_past_due is None:
        return ""
    days = -inv.days_past_due
    for i, upper in enumerate((15, 30, 45, 60)):
        if days <= upper:
            return DUE_WINDOWS[i]
    return DUE_WINDOWS[-1]


def customer_overdue(invoices: list[Invoice]) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for i in invoices:
        if i.customer and i.overdue > 0:
            totals[i.customer] += i.overdue
    return dict(totals)


def compute_metrics(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str],
                    cfg: Mapping[str, Any]) -> dict[str, Any]:
    """open_ar, overdue_usd, overdue_pct (None without open AR), risk_usd, kpi4, as_of, open_count, control_sum."""
    as_of, inv = classify_rows(rows, roles, cfg)
    open_ar = round(sum(i.open_positive for i in inv), 2)
    overdue = round(sum(i.overdue for i in inv), 2)
    return {
        "open_ar": open_ar, "overdue_usd": overdue, "overdue_pct": overdue / open_ar if open_ar else None,
        "risk_usd": round(sum(i.risk(risk_from(cfg)) for i in inv), 2),
        "kpi4": kpi4(inv, as_of, has_invoice_amounts(rows, roles)), "as_of": as_of,
        "open_count": sum(1 for i in inv if i.open_positive > 0),
        "control_sum": round(sum(i.open_amount for i in inv if not i.paid), 2),
        "credits": round(sum(i.open_amount for i in inv if i.bucket == CREDIT), 2),
    }
