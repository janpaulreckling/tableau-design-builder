"""Derived columns the generated workbooks read instead of Tableau table calculations.

Ranking and top-N are computed here, in Python, and written into the CSV copy a job hands to Tableau.
Tableau only filters and colours by a plain text column, so the result does not depend on how a table
calculation is addressed, partitioned or re-evaluated after a dashboard filter.

sales    -> product_rank (1 = most revenue), product_tier ("Top 3" | "Other top 10" | "Other")
variance -> account_rank (1 = largest unfavorable variance), account_tier ("Top 10" | "Other")
ops      -> created_date, resolution_hours, sla_target_hours, sla_status, is_open, is_met, is_breached (src/tdb/sla.py)
receivables -> as_of, days_past_due, aging_bucket, ..., customer_rank, customer_tier, kpi4_* (src/tdb/receivables.py)
pnl      -> category_norm, amount_norm, comp_period, month_key/label/order, revenue/cogs/cost/opinc amounts,
            segment_rank, segment_tier, py_ok, py_note, window_label (src/tdb/pnl.py)
subscriptions -> a customer-month table (not a row-for-row copy): movement, the movement amounts, net_new_mrr,
            nrr_base/nrr_end/grr_end, logo_start/logo_churned, lost_mrr, lost_rank, lost_tier (src/tdb/saas.py)
pipeline -> as_of, stage_norm/order, status, probability, open/weighted/won amounts, past due, close-month bucket,
            90-day window, sparkline month, deal_label/rank/tier (src/tdb/pipeline.py)
Ties break on the name, so the output is deterministic. The ranking covers the whole file (it does not
re-rank when a dashboard filter is applied). The source CSV is never modified.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Any

import yaml

from . import paths, pipeline, pnl, receivables, saas, sla
from .data import adverse_variance, kind_of, parse_number

TOP_N = 10
TOP_ACCENT = 3
OPS_RAW_ROLES = ["id", "date", "resolved", "priority", "category", "agent", "sla_hours"]
OPS_DERIVED = ["created_date", "resolution_hours", "sla_target_hours", "sla_status", "is_open", "is_met",
               "is_breached"]
# no raw as_of: the source's as_of_date only feeds the resolved `as_of` column below (one as-of date in the copy)
AR_RAW_ROLES = ["id", "customer", "date", "due", "amount", "invoiced", "terms", "owner", "status", "paid_date"]
AR_DERIVED = ["as_of", "days_past_due", "aging_bucket", "bucket_order", "is_open", "open_positive", "overdue_amount",
              "risk_amount", "risk_flag", "not_due_amount", "due_window", "due_window_order", "customer_overdue", "customer_rank",
              "customer_tier", "kpi4_label", "kpi4_context", "kpi4_days"]

PNL_RAW_ROLES = ["date", "segment", "line", "category", "scenario", "amount"]
PNL_DERIVED = ["category_norm", "amount_norm", "comp_period", "month_key", "month_label", "month_order", "revenue_amt",
               "cogs_amt", "cost_amt", "opinc_amt", "is_cost", "segment_rank", "segment_tier", "py_ok", "py_note",
               "window_label"]

SAAS_RAW_ROLES = ["id", "customer", "segment", "date", "amount"]
SAAS_DERIVED = ["month_label", "month_order", "months_back", "prev_mrr", "movement", "movement_order", "new_mrr",
                "reactivation_mrr", "expansion_mrr", "contraction_mrr", "churn_mrr", "net_new_mrr", "in_window",
                "is_latest", "nrr_base", "nrr_end", "grr_end", "logo_start", "logo_churned", "lost_mrr", "lost_rank",
                "lost_tier", "lost_kind", "window_label", "nrr_note", "row_type"]

PIPE_RAW_ROLES = ["id", "deal", "customer", "owner", "segment", "stage", "amount", "probability", "date", "created"]
PIPE_DERIVED = ["as_of", "stage_norm", "stage_order", "status", "is_open", "is_won", "is_lost", "is_closed", "prob",
                "open_amt", "weighted_amt", "won_amt", "is_past_due", "past_due_amt", "close_label", "close_order",
                "closed_back", "spark_month", "in_spark", "owner_norm", "segment_norm", "deal_label", "deal_rank",
                "deal_tier", "window_label"]


# columns each kind adds to the workbook's CSV copy; one entry per kind in data.KINDS (a test checks this)
DERIVED: dict[str, list[str]] = {"cash": [], "sales": ["product_rank", "product_tier"],
                                 "variance": ["account_rank", "account_tier"], "ops": OPS_DERIVED,
                                 "receivables": AR_DERIVED, "pnl": PNL_DERIVED,
                                 "subscriptions": SAAS_DERIVED, "pipeline": PIPE_DERIVED}


def _raw_cols(roles: dict[str, str], raw_roles: list[str], kind: str) -> list[str]:
    """Column names of the raw part of the copy: the contract's own, else the template's column for that role (from
    the shipped contract of the kind), so a contract that leaves an optional role out still gives the workbook the
    column it reads (blank) instead of a column named after the role."""
    canon: dict[str, str] = {}
    for f in sorted((paths.ROOT / "datasets").glob("*.yaml")):
        spec = yaml.safe_load(f.read_text()) or {}
        if spec.get("kind") == kind:
            canon = spec.get("roles") or {}
            break
    return [roles.get(r) or canon.get(r, r) for r in raw_roles]


def derived_columns(kind: str | None) -> list[str]:
    return DERIVED[kind_of({"kind": kind}).name]


def rank_names(totals: dict[str, float]) -> dict[str, int]:
    """1-based rank, largest total first; equal totals are ordered by name. Blank names are not ranked."""
    ordered = sorted((n for n in totals if n), key=lambda n: (-totals[n], n))
    return {n: i + 1 for i, n in enumerate(ordered)}


def sales_tier(rank: int | None) -> str:
    if rank is None:
        return "Other"
    return "Top 3" if rank <= TOP_ACCENT else "Other top 10" if rank <= TOP_N else "Other"


def variance_tier(rank: int | None) -> str:
    return "Top 10" if rank is not None and rank <= TOP_N else "Other"


def enrich(src: Path, dest: Path, kind: str | None, cfg: dict[str, Any]) -> list[str]:
    """Copy `src` to `dest` with the derived columns for `kind` appended; returns their names.

    `dest` is a plain copy when the contract kind has none; for subscriptions it is the customer-month table
    instead of a row-for-row copy. Reads columns by the contract's roles."""
    extra = derived_columns(kind)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with src.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        header = list(reader.fieldnames or [])
        rows = list(reader)
    roles = cfg["roles"]
    if kind == "ops":
        _write_ops(rows, dest, cfg)
        return extra
    if kind == "receivables":
        _write_receivables(rows, dest, cfg)
        return extra
    if kind == "pnl":
        _write_pnl(rows, dest, cfg)
        return extra
    if kind == "subscriptions":
        _write_subscriptions(rows, dest, cfg)
        return extra
    if kind == "pipeline":
        _write_pipeline(rows, dest, cfg)
        return extra
    totals: dict[str, float] = defaultdict(float)
    key_col = roles["product"] if kind == "sales" else roles.get("account", "")
    for r in rows:
        name = (r.get(key_col) or "").strip()
        if not extra or not name:
            continue
        if kind == "sales":
            totals[name] += parse_number(r.get(roles["amount"]))
        else:
            good_high = list(cfg.get("higher_is_better") or [])
            totals[name] += adverse_variance(parse_number(r.get(roles["amount"])),
                                             parse_number(r.get(roles["budget"])),
                                             r.get(roles.get("account_type", "")) or "", good_high)
    ranks = rank_names(totals) if extra else {}
    tier = sales_tier if kind == "sales" else variance_tier
    out_header = header + [c for c in extra if c not in header]
    with dest.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(out_header)
        for r in rows:
            row = [r.get(h, "") for h in header]
            if extra:
                rank = ranks.get((r.get(key_col) or "").strip())
                row += ["" if rank is None else str(rank), tier(rank)]
            w.writerow(row)
    return extra


def _fmt_num(x: float, places: int = 2) -> str:
    """Plain decimal, at most `places` places, no exponent: 12345.67, 1234567, 4. Currency keeps 2; a probability
    keeps 6 (0.005 must not become 0.01)."""
    text = f"{round(x, places):.{places}f}"
    return text.rstrip("0").rstrip(".")


def _write_ops(rows: list[dict[str, str]], dest: Path, cfg: dict[str, Any]) -> None:
    """Support tickets: the seven contract columns (blank when the source lacks an optional one), then the
    derived columns in the order the workbook expects."""
    roles = cfg["roles"]
    raw_cols = _raw_cols(roles, OPS_RAW_ROLES, "ops")
    tickets = sla.classify_rows(rows, roles, cfg)
    with dest.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(raw_cols + OPS_DERIVED)
        for r, t in zip(rows, tickets, strict=True):
            w.writerow([(r.get(c) or "").strip() for c in raw_cols] + [
                t.created.date().isoformat() if t.created else "",
                "" if t.resolution_hours is None else _fmt_num(t.resolution_hours),
                _fmt_num(t.target), t.status, int(t.is_open), int(t.status == sla.MET),
                int(t.status == sla.BREACHED)])


def _write_receivables(rows: list[dict[str, str]], dest: Path, cfg: dict[str, Any]) -> None:
    """Open invoices: ten contract columns (blank when the source lacks an optional one), then the
    derived aging columns in the order the workbook expects (src/tdb/receivables.py holds the rules)."""
    roles = cfg["roles"]
    raw_cols = _raw_cols(roles, AR_RAW_ROLES, "receivables")
    as_of, invoices = receivables.classify_rows(rows, roles, cfg)
    ranks = rank_names(receivables.customer_overdue(invoices))
    cust_total = receivables.customer_overdue(invoices)
    k4 = receivables.kpi4(invoices, as_of, receivables.has_invoice_amounts(rows, roles))
    risk_from = receivables.risk_from(cfg)
    order = {b: i + 1 for i, b in enumerate([*receivables.BUCKETS, receivables.CREDIT, receivables.NO_DUE,
                                             receivables.PAID])}
    with dest.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(raw_cols + AR_DERIVED)
        for r, i in zip(rows, invoices, strict=True):
            window = receivables.due_window(i)
            rank = ranks.get(i.customer)
            w.writerow([(r.get(c) or "").strip() for c in raw_cols] + [
                as_of.isoformat() if as_of else "",
                "" if i.days_past_due is None else str(i.days_past_due),
                i.bucket, order[i.bucket], int(i.open_positive > 0), _fmt_num(i.open_positive),
                _fmt_num(i.overdue), _fmt_num(i.risk(risk_from)), int(i.risk(risk_from) > 0),
                _fmt_num(i.not_yet_due), window,
                receivables.DUE_WINDOWS.index(window) + 1 if window else "",
                _fmt_num(cust_total.get(i.customer, 0.0)), "" if rank is None else str(rank), sales_tier(rank),
                k4.label, k4.context, k4.days])


def _write_pnl(rows: list[dict[str, str]], dest: Path, cfg: dict[str, Any]) -> None:
    """P&L lines: the six contract columns (blank when the source lacks the optional scenario), then the derived
    columns in the order the workbook expects (src/tdb/pnl.py holds the rules). Prior rows carry the label and
    order of the Current month they compare to, so a month filter keeps both sides of the comparison."""
    roles = cfg["roles"]
    raw_cols = _raw_cols(roles, PNL_RAW_ROLES, "pnl")
    p = pnl.classify(rows, roles, cfg)
    order = {m: i + 1 for i, m in enumerate(p.months)}
    ranks = p.segment_ranks()
    with dest.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(raw_cols + PNL_DERIVED)
        for r, ln in zip(rows, p.lines, strict=True):
            rank = ranks.get(ln.segment)
            w.writerow([(r.get(c) or "").strip() for c in raw_cols] + [
                ln.category, _fmt_num(ln.amount), ln.comp, ln.month_key,
                pnl.label(ln.month_key) if ln.month_key else "", order.get(ln.month_key, ""),
                _fmt_num(ln.revenue), _fmt_num(ln.cogs), _fmt_num(ln.cost), _fmt_num(ln.op_income),
                int(ln.category in pnl.COSTS), "" if rank is None else str(rank),
                "Top 10" if rank is not None and rank <= pnl.TOP_N else "Other",
                int(p.py_ok), p.py_note, p.window_label])


def _write_subscriptions(rows: list[dict[str, str]], dest: Path, cfg: dict[str, Any]) -> None:
    """MRR: one row per customer and month with MRR, plus one zero-MRR row per churn month (src/tdb/saas.py), so
    every movement sits on a row of the month it happened in. The five contract columns hold the customer ID, their
    latest name and segment, the month (first day, ISO) and the summed MRR; the derived columns follow."""
    roles = cfg["roles"]
    raw_cols = _raw_cols(roles, SAAS_RAW_ROLES, "subscriptions")
    b = saas.classify(rows, roles, cfg)
    order = {m: i + 1 for i, m in enumerate(b.months)}
    window = set(b.window)
    base_mrr = {r.customer_id: r.mrr for r in b.rows if r.month == b.base and r.mrr > 0}
    lost, ranks, churned = b.lost(), b.lost_ranks(), b.churned_now()
    with dest.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(raw_cols + SAAS_DERIVED)
        for r in b.rows:
            latest = r.month == b.latest
            cohort = latest and r.customer_id in base_mrr
            rank = ranks.get(r.customer_id)
            raw: list[object] = [r.customer_id, r.name, r.segment, f"{r.month}-01", _fmt_num(r.mrr)]
            w.writerow(raw + [
                pnl.label(r.month), order[r.month], len(b.months) - order[r.month], _fmt_num(r.prev_mrr), r.movement,
                saas.MOVEMENTS.index(r.movement) + 1 if r.movement in saas.MOVEMENTS else "",
                *[_fmt_num(r.amount(m)) for m in saas.MOVEMENTS], _fmt_num(r.net_new),
                int(r.month in window), int(latest),
                _fmt_num(r.mrr) if r.month == b.base and r.mrr > 0 else "0",
                _fmt_num(r.mrr) if cohort else "0",
                _fmt_num(min(r.mrr, base_mrr[r.customer_id])) if cohort else "0",
                int(latest and r.prev_mrr > 0), int(latest and r.movement == saas.CHURN),
                _fmt_num(lost.get(r.customer_id, 0.0)), "" if rank is None else str(rank),
                "Top 10" if rank is not None and rank <= saas.TOP_N else "Other",
                ("Churned" if r.customer_id in churned else "Contracted") if rank is not None else "",
                b.window_label, b.nrr_note, r.row_type])


def _write_pipeline(rows: list[dict[str, str]], dest: Path, cfg: dict[str, Any]) -> None:
    """CRM opportunities: one row per opportunity (repeated IDs resolved by src/tdb/pipeline.py), the ten
    contract columns (blank when the source lacks an optional one), then the derived columns in workbook order."""
    roles = cfg["roles"]
    raw_cols = _raw_cols(roles, PIPE_RAW_ROLES, "pipeline")
    b = pipeline.classify(rows, roles, cfg)
    ranks, names = b.deal_ranks(), b.deal_labels()
    spark = set(b.spark_months())
    as_of = b.as_of.isoformat() if b.as_of else ""
    with dest.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(raw_cols + PIPE_DERIVED)
        for o in b.opps:
            src = b.source_rows[o.opp_id]
            raw = [src.get(roles[r], "") if roles.get(r) else "" for r in PIPE_RAW_ROLES]
            raw[PIPE_RAW_ROLES.index("date")] = o.close.isoformat() if o.close else ""
            if roles.get("created"):
                raw[PIPE_RAW_ROLES.index("created")] = o.created.isoformat() if o.created else ""
            order, close_label = b.close_bucket(o)
            back = b.closed_back(o)
            month = o.close.strftime("%Y-%m") if o.close and o.status != pipeline.OPEN else ""
            rank = ranks.get(o.opp_id)
            past_due = b.past_due(o)
            w.writerow(raw + [
                as_of, o.stage, b.stage_order[o.stage], o.status, int(o.status == pipeline.OPEN),
                int(o.status == pipeline.WON), int(o.status == pipeline.LOST), int(o.status != pipeline.OPEN),
                _fmt_num(o.prob, 6), _fmt_num(o.open_amt), _fmt_num(o.weighted),
                _fmt_num(o.amount if o.status == pipeline.WON else 0.0), int(past_due),
                _fmt_num(o.amount if past_due else 0.0), close_label, "" if order < 0 else order,
                "" if back is None else back, f"{month}-01" if month in spark else "", int(month in spark),
                o.owner, o.segment, names[o.opp_id], "" if rank is None else rank,
                f"Top {pipeline.TOP_N}" if rank is not None and rank <= pipeline.TOP_N else "Other",
                b.window_label()])
