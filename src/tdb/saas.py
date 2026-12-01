"""Subscription (MRR) rules (stdlib only): customer-month MRR, movements, NRR/GRR, logo churn, lost MRR.

One implementation shared by `derive.py` (the customer-month table written as the workbook's CSV copy) and
`data.py` (the app's KPI cards), so the numbers in the app and in the workbook cannot drift apart.

Rules (see datasets/mrr_by_customer.yaml):
- Grain: one MRR figure per customer and calendar month. Several rows for the same customer and month (two
  subscriptions, add-ons) are summed. A blank or negative MRR counts as 0 (negatives are listed in the warnings).
- The months run without gaps from the first to the latest month in the file. A customer without a row in a month
  has 0 MRR that month.
- Movement of a customer in month m against m-1: New (first MRR ever), Reactivation (MRR again after a month at 0),
  Expansion (up), Contraction (down, still paying), Churn (from MRR to 0), Flat. The first month of the file has
  no movement (Start): the history before it is unknown.
- A churned customer has no source row in the churn month, so the copy adds one row with MRR 0 there; it carries
  the lost MRR and the logo churn. Every other row of the copy is one customer-month with MRR > 0.
- Net new MRR = New + Reactivation + Expansion - Contraction - Churn = MRR(m) - MRR(m-1).
- Window: the 12 months ending with the latest month; the base month is the month before it. A file with fewer
  than 13 months uses its first month as the base and the window label says so.
- NRR = MRR in the latest month of the customers paying in the base month / their base-month MRR (expansion counts,
  new customers do not). GRR caps each customer at their base MRR (only losses count). Ratios of sums.
- Logo churn (latest month) = customers that churned in it / customers paying in the month before.
- Lost MRR per customer = what the customer took away over the window, net of what they added back (churn,
  contraction, minus later expansion or reactivation; new business does not offset it). It ranks the customers
  to call; a customer who left and came back at the same MRR has lost nothing.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import numparse
from .pnl import label, ratio, shift
from .sla import parse_ts

START, NEW, REACTIVATION, EXPANSION, CONTRACTION, CHURN, FLAT = (
    "Start", "New", "Reactivation", "Expansion", "Contraction", "Churn", "Flat")
MOVEMENTS = [NEW, REACTIVATION, EXPANSION, CONTRACTION, CHURN]   # the order of the movement breakdown
WINDOW = 12
TOP_N = 10
NO_SEGMENT = "All customers"
SOURCE, CHURN_ROW = "source", "churn"


def _num(raw: str | None) -> float:
    """Blank is 0; the formats and rejections of src/tdb/numparse.py."""
    return numparse.amount_or_zero(raw)


@dataclass(frozen=True)
class CustMonth:
    customer_id: str
    name: str
    segment: str       # the customer's segment in their latest month (one segment per customer)
    month: str         # 'YYYY-MM'
    mrr: float
    prev_mrr: float
    movement: str
    row_type: str      # source | churn (the added zero-MRR row in a churn month)

    @property
    def net_new(self) -> float:
        return 0.0 if self.movement == START else round(self.mrr - self.prev_mrr, 2)

    def amount(self, movement: str) -> float:
        """This row's MRR in one movement; Contraction and Churn as negative dollars."""
        return self.net_new if self.movement == movement else 0.0


@dataclass
class Book:
    rows: list[CustMonth]                    # customer-months, by customer then month
    months: list[str]                        # every month first..latest, no gaps
    base: str                                # month the NRR cohort is taken from ('' with one month only)
    window: list[str]                        # months after base up to latest
    warnings: list[str] = field(default_factory=list)
    absent_churn: int = 0                    # churn events inferred from a missing customer-month row

    @property
    def latest(self) -> str:
        return self.months[-1] if self.months else ""

    @property
    def full_window(self) -> bool:
        return len(self.window) == WINDOW

    @property
    def window_label(self) -> str:
        if not self.window:
            return ""
        return f"{label(self.window[0])} - {label(self.window[-1])}"

    @property
    def nrr_note(self) -> str:
        if not self.base:
            return "Needs two months of data"
        if self.full_window:
            return f"12 months, {label(self.base)} cohort"
        return f"{len(self.window)} months only, {label(self.base)} cohort"

    def mrr(self, month: str) -> float:
        return round(sum(r.mrr for r in self.rows if r.month == month), 2)

    def net_new(self, month: str) -> float:
        return round(sum(r.net_new for r in self.rows if r.month == month), 2)

    def movement_totals(self, months: Sequence[str] | None = None) -> dict[str, float]:
        scope = set(self.window if months is None else months)
        out = {m: 0.0 for m in MOVEMENTS}
        for r in self.rows:
            if r.month in scope and r.movement in out:
                out[r.movement] += r.net_new
        return {k: round(v, 2) for k, v in out.items()}

    def _mrr_by_customer(self, month: str) -> dict[str, float]:
        return {r.customer_id: r.mrr for r in self.rows if r.month == month and r.mrr > 0}

    def retention(self, segment: str | None = None) -> tuple[float | None, float | None]:
        """(NRR, GRR) for the base-month cohort, optionally of one segment. None without a base cohort."""
        if not self.base:
            return None, None
        seg = {r.customer_id: r.segment for r in self.rows}
        base = {c: v for c, v in self._mrr_by_customer(self.base).items() if segment is None or seg[c] == segment}
        end = self._mrr_by_customer(self.latest)
        b = sum(base.values())
        n = sum(end.get(c, 0.0) for c in base)
        g = sum(min(end.get(c, 0.0), v) for c, v in base.items())
        return ratio(n, b), ratio(g, b)

    def logo_churn(self) -> tuple[float | None, int, int]:
        """(rate, churned, paying in the month before) for the latest month."""
        if len(self.months) < 2:
            return None, 0, 0
        start = len(self._mrr_by_customer(self.months[-2]))
        churned = sum(1 for r in self.rows if r.month == self.latest and r.movement == CHURN)
        return ratio(churned, start), churned, start

    def lost(self) -> dict[str, float]:
        """Net MRR lost per customer over the window (churn + contraction - expansion - reactivation), as positive
        dollars; customers with a net loss only."""
        out: dict[str, float] = defaultdict(float)
        scope = set(self.window)
        for r in self.rows:
            if r.month in scope and r.movement in (CONTRACTION, CHURN, EXPANSION, REACTIVATION):
                out[r.customer_id] -= r.net_new
        return {c: round(v, 2) for c, v in out.items() if v > 0.005}

    def lost_ranks(self) -> dict[str, int]:
        lost = self.lost()
        return {c: i + 1 for i, c in enumerate(sorted(lost, key=lambda c: (-lost[c], c)))}

    def churned_now(self) -> set[str]:
        """Customers with 0 MRR in the latest month that paid in the base month or at some point in the window."""
        paying = set(self._mrr_by_customer(self.latest))
        scope = {self.base, *self.window}
        return {r.customer_id for r in self.rows if r.month in scope and r.mrr > 0} - paying


def classify(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str], cfg: Mapping[str, Any]) -> Book:
    id_col, amt_col = roles["id"], roles["amount"]
    name_col, seg_col = roles.get("customer"), roles.get("segment")
    mrr: dict[tuple[str, str], float] = defaultdict(float)
    names: dict[str, tuple[str, str]] = {}      # customer -> (month, name) of their latest row
    segs: dict[str, tuple[str, str]] = {}
    undated = no_id = negative = 0
    present: set[tuple[str, str]] = set()   # (customer, month) pairs that have a row, even with MRR 0
    for r in rows:
        cid = (r.get(id_col) or "").strip()
        if not cid:
            no_id += 1
            continue
        ts = parse_ts(r.get(roles["date"]))
        if ts is None:
            undated += 1
            continue
        month = f"{ts.year}-{ts.month:02d}"
        value = _num(r.get(amt_col))
        if value < 0:
            negative += 1
            value = 0.0
        mrr[(cid, month)] += value
        present.add((cid, month))
        for col, store in ((name_col, names), (seg_col, segs)):
            text = (r.get(col) or "").strip() if col else ""
            if text and (cid not in store or month >= store[cid][0]):
                store[cid] = (month, text)

    seen = sorted({m for _, m in mrr})
    months: list[str] = []
    if seen:
        m = seen[0]
        while m <= seen[-1]:
            months.append(m)
            m = shift(m, 1)
    customers = sorted({c for c, _ in mrr})
    out: list[CustMonth] = []
    absent = 0   # churn inferred only from a missing row (no explicit 0 in the export)
    for c in customers:
        name = names.get(c, ("", c))[1]
        seg = segs.get(c, ("", NO_SEGMENT))[1]
        prev, ever = 0.0, False
        for i, m in enumerate(months):
            cur = round(mrr.get((c, m), 0.0), 2)
            if i == 0:
                move = START
            elif prev <= 0 < cur:
                move = REACTIVATION if ever else NEW
            elif prev > 0 and cur <= 0:
                move = CHURN
            elif prev > 0 and cur > prev:
                move = EXPANSION
            elif prev > 0 and cur < prev:
                move = CONTRACTION
            else:
                move = FLAT
            if cur > 0:
                out.append(CustMonth(c, name, seg, m, cur, prev, move, SOURCE))
            elif move == CHURN:
                out.append(CustMonth(c, name, seg, m, 0.0, prev, CHURN, CHURN_ROW))
                absent += (c, m) not in present
            ever = ever or cur > 0
            prev = cur

    base = ""
    window: list[str] = []
    if len(months) >= 2:
        base = shift(months[-1], -WINDOW) if len(months) > WINDOW else months[0]
        window = [m for m in months if m > base]

    warnings = []
    if no_id:
        warnings.append(f"{no_id} rows have no customer ID and were left out.")
    if undated:
        warnings.append(f"{undated} rows have no readable month and were left out.")
    if negative:
        warnings.append(f"{negative} rows have a negative MRR and were counted as 0 (credits are not MRR).")
    empty = [m for m in months if m not in {mo for _, mo in present}]
    if empty:  # a whole calendar month without any row: every customer would count as churned in it, then reactivated
        warnings.append(f"No rows at all for {', '.join(label(m) for m in empty)}: every paying customer counts as "
                        "churned in the first of these months and as a reactivation after it, which distorts churn "
                        "and NRR. Check the export for a missing month.")
    if base and len(window) < WINDOW:
        warnings.append(f"The file covers {len(months)} months, so retention is measured over {len(window)} months "
                        f"(from {label(base)}), not 12.")
    return Book(out, months, base, window, warnings, absent_churn=absent)


def compute_metrics(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str],
                    cfg: Mapping[str, Any]) -> dict[str, Any]:
    """ending_mrr and net_new_mrr for the latest month, each with the month before under '<key>_prior' (None
    without one), nrr and grr over the window, logo_churn for the latest month (None when not computable), plus
    the book itself."""
    b = classify(rows, roles, cfg)
    nrr, grr = b.retention()
    churn, churned, start = b.logo_churn()
    prev = b.months[-2] if len(b.months) >= 2 else ""
    prev2 = b.months[-3] if len(b.months) >= 3 else ""
    return {"ending_mrr": b.mrr(b.latest) if b.months else None,
            "ending_mrr_prior": b.mrr(prev) if prev else None,
            "net_new_mrr": b.net_new(b.latest) if prev else None,
            "net_new_mrr_prior": b.net_new(prev) if prev2 else None,
            "nrr": nrr, "grr": grr, "logo_churn": churn, "churned": churned, "paying_before": start, "book": b}
