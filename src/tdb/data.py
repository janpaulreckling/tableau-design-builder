"""Load a dataset contract, read the data in place, derive and reconcile metrics.

Numbers shown in any preview come only from `VerifiedData.metrics`; nothing is invented.
"""

from __future__ import annotations

import csv
import hashlib
from collections import Counter, defaultdict
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import fmt as F
from . import numparse, pipeline, pnl, receivables, saas, sla
from .paths import resolve

Row = dict[str, str]


def parse_number(raw: str | None) -> float:
    """Read a number the way finance exports write it: '$2,082.08', '(150.00)' (negative), '-3', ''.

    Blank is 0. Anything else raises ValueError (src/tdb/numparse.py: comma decimals, 'nan' and text are rejected),
    so text in a numeric column never passes silently."""
    return numparse.amount_or_zero(raw)


@dataclass
class Metric:
    key: str
    label: str
    unit: str  # usd | count | pct | hours | days
    value: float
    provenance: str  # "derived+reconciled" | "derived" | "source-reported"
    note: str = ""
    signed: bool = False  # show a leading + on positive values (variances)
    scaled: bool = False  # $K / $M scaling instead of full dollars (src/tdb/fmt.py)
    period: str = ""      # named comparison period ("vs budget"); an arrow is only shown when this is set
    baseline: float | None = None  # the delta is the gap to this (an SLA ceiling, a prior year), not the value itself
    delta: str = ""       # vs a prior period: growth | bps | change (src/tdb/fmt.py); no baseline, no delta
    direction: str = ""   # higher | lower is better: adds ' · favorable' / ' · unfavorable' to the delta


@dataclass
class VerifiedData:
    dataset: str
    label: str
    source_dir: Path
    is_fixture: bool
    roles: dict[str, str]
    items: list[Row]
    summary: Row
    metrics: dict[str, Metric]
    dimensions: dict[str, list[str]]  # role -> distinct values (ordered)
    available_roles: set[str]
    missing_roles: list[str]
    periods: int
    issues: list[str] = field(default_factory=list)  # reconciliation failures
    has_summary: bool = True
    control_total: float | None = None  # typed by the user when the contract has no summary table
    reconciliation: dict[str, Any] = field(default_factory=dict)  # {"status": ..., "detail": [...]}
    config: dict[str, Any] = field(default_factory=dict)
    fingerprint: str = ""
    warnings: list[str] = field(default_factory=list)  # what a kind's rules left out or assumed (shown in the app)
    assumptions: list[str] = field(default_factory=list)  # material rules applied, in business language (pre-build)
    reporting: dict[str, Any] = field(default_factory=dict)  # {"date", "source", "overridable"}: the as-of date

    def amount(self, row: Row) -> float:
        return parse_number(row[self.roles["amount"]])

    def is_review(self, row: Row) -> bool:
        return row[self.roles["status"]] in self.config["review_statuses"]

    def review_rows(self) -> list[Row]:
        return [r for r in self.items if self.is_review(r)]


class DataContractError(ValueError):
    """The CSV lacks a column the dataset contract maps to a role."""


def load_config(path: Path) -> dict[str, Any]:
    cfg: dict[str, Any] = yaml.safe_load(path.read_text())
    kind_of(cfg, source=path.name)  # an unknown kind fails here, not later in the cash path
    return cfg


def _read_csv(path: Path) -> list[Row]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def _order(values: list[str], preferred: list[str] | None) -> list[str]:
    distinct = sorted({v for v in values if v})
    if not preferred:
        return distinct
    head = [v for v in preferred if v in distinct]
    return head + [v for v in distinct if v not in head]


def load(dataset_path: Path, force_fixture: bool = False) -> VerifiedData:
    cfg = load_config(dataset_path)
    tables = cfg["tables"]
    primary = resolve(cfg["primary_source"], dataset_path.parent.parent)
    fallback = resolve(cfg["fallback_source"], dataset_path.parent.parent)
    use_fixture = force_fixture or not all((primary / t).exists() for t in tables.values())
    src = fallback if use_fixture else primary

    items = _read_csv(src / tables["items"])
    # The control-total table is optional: without it nothing is reconciled to an outside figure.
    summaries = _read_csv(src / tables["summary"]) if tables.get("summary") else []
    summary: Row = summaries[-1] if summaries else {}
    columns = set(items[0].keys()) if items else set()
    # roles listed under optional_roles may be absent from the file; they are dropped, not an error
    optional = set(cfg.get("optional_roles") or [])
    roles: dict[str, str] = {r: c for r, c in cfg["roles"].items() if c in columns or r not in optional}
    cfg["roles"] = roles
    available = {role for role, col in roles.items() if col in columns}
    # Roles a dashboard brief commonly asks for that this contract cannot supply.
    wanted_elsewhere = ["invoice_id", "owner", "payout_id", "due_date"]
    absent = [c for c in roles.values() if c not in columns]
    if absent:
        raise DataContractError(f"{src / tables['items']} lacks columns the dataset contract "
                                f"{dataset_path.name} maps: {', '.join(absent)}")
    missing = [r for r, c in roles.items() if c not in columns] + [
        r for r in wanted_elsewhere if r not in roles
    ]

    digest = hashlib.sha256()
    for t in tables.values():
        if not t:
            continue
        digest.update((src / t).read_bytes())

    vd = VerifiedData(
        dataset=cfg["name"],
        label=cfg["label"],
        source_dir=src,
        is_fixture=use_fixture,
        roles=roles,
        items=items,
        summary=summary,
        metrics={},
        dimensions={},
        available_roles=available,
        missing_roles=missing,
        periods=len(summaries) if summaries else 1,
        has_summary=bool(summaries),
        control_total=(float(cfg["control_total"]) if cfg.get("control_total") is not None else None),
        config=cfg,
        fingerprint=digest.hexdigest()[:16],
    )
    orders = {"severity": cfg.get("severity_order"), "aging": cfg.get("aging_order")}
    for role in ("status", "tier", "exception", "severity", "aging", "source", "customer",
                 "product", "category", "region", "department", "account"):
        if role in available:
            vd.dimensions[role] = _order([r[roles[role]] for r in items], orders.get(role))
    kind = kind_of(cfg)
    if kind.months_from is not None:
        vd.periods = max(1, len(kind.months_from(vd)))
    for role in kind.extra_dimensions:
        if role in available:
            vd.dimensions[role] = _order([r[roles[role]] for r in items], cfg.get(role + "_order"))
    kind.derive(vd, cfg)
    _latest_month_report(vd)
    for key, spec in cfg.get("metrics", {}).items():  # presentation flags from the contract
        if key in vd.metrics:
            m = vd.metrics[key]
            m.signed, m.scaled, m.period = bool(spec.get("signed")), bool(spec.get("scaled")), spec.get("period", "")
            m.delta = str(spec.get("delta") or "")
            m.direction = str(spec.get("direction") or "")
            base = spec.get("baseline")  # a number, or the name of a contract key such as max_breach_pct
            if base is not None:  # otherwise keep what the kind derived (a prior-year value), if anything
                m.baseline = float(cfg[base] if isinstance(base, str) else base)
    vd.reconciliation = _reconcile(vd)
    return vd


def _report(vd: VerifiedData, value: str | None, source: str, overridable: bool) -> None:
    vd.reporting = {"date": value, "source": source if value else "not found", "overridable": overridable}


def _latest_month_report(vd: VerifiedData) -> None:
    """Sales, variance and P&L: the reporting period is the latest month in the file (no as-of override)."""
    kind = kind_of(vd.config)
    if not vd.reporting and kind.months_from is not None:
        months = sorted(kind.months_from(vd))
        _report(vd, pnl.label(months[-1]) if months else None, "inferred: the latest month in the file", False)


def _reconcile(vd: VerifiedData) -> dict[str, Any]:
    """verified only when a control figure exists and ties; never claimed otherwise."""
    special = kind_of(vd.config).reconcile
    if special is not None:
        return special(vd)
    amount = vd.metrics["cash_usd"].value if "cash_usd" in vd.metrics else round(
        sum(vd.amount(r) for r in vd.items), 2)
    if vd.control_total is not None:
        diff = round(amount - vd.control_total, 2)
        if abs(diff) <= 0.005:
            return {"status": "verified", "detail": [
                f"Sum of {vd.roles['amount']} ({fmt_value(amount, 'usd')}) ties to the control total "
                f"you entered ({fmt_value(vd.control_total, 'usd')}) across {len(vd.items):,} rows."]}
        return {"status": "failed", "detail": [
            f"Sum of {vd.roles['amount']} is {fmt_value(amount, 'usd')} but the control total you entered "
            f"is {fmt_value(vd.control_total, 'usd')} (difference {fmt_value(diff, 'usd')})."]}
    if vd.has_summary:
        if vd.issues:
            return {"status": "failed", "detail": list(vd.issues)}
        return {"status": "verified", "detail": ["Recomputed metrics match the close summary table."]}
    return {"status": "not_reconciled", "detail": [
        "No control total was provided, so the figures were not reconciled to an outside number."]}


def _reconcile_ops(vd: VerifiedData) -> dict[str, Any]:
    """Tickets have no amount: the control total is the expected TICKET COUNT."""
    count = len(vd.items)
    if vd.control_total is None:
        return {"status": "not_reconciled", "detail": [
            "No control total was provided, so the ticket count was not reconciled to an outside number."]}
    if count == round(vd.control_total) and abs(vd.control_total - round(vd.control_total)) <= 0.005:
        return {"status": "verified", "detail": [f"Ticket count ({count:,}) ties to the control total you entered."]}
    return {"status": "failed", "detail": [
        f"Ticket count is {count:,} but the control total you entered is {vd.control_total:,.0f} "
        f"(difference {count - vd.control_total:+,.0f})."]}


def _derive_ops_metrics(vd: VerifiedData, cfg: dict[str, Any]) -> None:
    """Support-ticket metrics via src/tdb/sla.py (the same rules the workbook's CSV columns use).
    median_hours and sla_breach_pct are left out when not computable (no resolved tickets), never shown as 0."""
    derived = sla.compute_metrics(vd.items, vd.roles, cfg)
    vd.assumptions.extend(sla.assumptions(vd.items, vd.roles, cfg))
    stamp = sla.as_of_time((r.get(vd.roles["date"]) for r in vd.items), (r.get(vd.roles["resolved"]) for r in vd.items))
    _report(vd, stamp.strftime("%Y-%m-%d %H:%M") if stamp else None,
            "inferred: the latest created or resolved timestamp in the file", False)
    for key, spec in cfg["metrics"].items():
        value = derived[spec["derive"]]
        if value is None:
            continue
        vd.metrics[key] = Metric(key, spec["label"], spec["unit"], value, "derived")


def _months(vd: VerifiedData) -> dict[str, float]:
    """Revenue per calendar month ('YYYY-MM'), from the date and amount roles. Dates go through the shared
    parser (ISO and US m/d/Y, with or without a time); blank or unreadable dates are skipped."""
    out: dict[str, float] = defaultdict(float)
    dc = vd.roles["date"]
    for r in vd.items:
        ts = sla.parse_ts(r[dc])
        if ts is not None:
            out[f"{ts.year}-{ts.month:02d}"] += vd.amount(r)
    return dict(out)


def _prior_month(ym: str) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def _derive_sales_metrics(vd: VerifiedData, cfg: dict[str, Any]) -> None:
    """Sales metrics, all recomputed from the order rows. growth = latest month vs the calendar month
    before it; it is left out when that month has no revenue, never shown as 0."""
    items = vd.items
    revenue = round(sum(vd.amount(r) for r in items), 2)
    cost_col = vd.roles.get("cost")
    has_cost = bool(cost_col) and any((r.get(cost_col or "") or "").strip() for r in items)
    cost = round(sum(parse_number(r[cost_col]) for r in items), 2) if has_cost and cost_col else 0.0
    id_col = vd.roles.get("id")
    ids = {(r.get(id_col or "") or "").strip() for r in items} - {""}
    months = _months(vd)
    growth: float | None = None
    if months:
        latest = max(months)
        prior = months.get(_prior_month(latest), 0.0)
        growth = round((months[latest] - prior) / prior, 4) if abs(prior) > 0.005 else None
    derived: dict[str, float | None] = {
        "sum_amount": revenue, "orders": float(len(ids) or len(items)),
        "margin": round((revenue - cost) / revenue, 4) if has_cost and abs(revenue) > 0.005 else None,
        "mom_growth": growth,
    }
    for key, spec in cfg["metrics"].items():
        value = derived[spec["derive"]]
        if value is None:
            continue  # not computable from this file (no cost column, one month only)
        vd.metrics[key] = Metric(key, spec["label"], spec["unit"], value, "derived")


def is_unfavorable(actual: float, budget: float, account_type: str, higher_is_better: list[str]) -> bool:
    """Actual on the wrong side of budget. Accounts whose type is listed in `higher_is_better` (revenue)
    are unfavorable when actual is below budget; every other account (expense, or no type) when above."""
    return adverse_variance(actual, budget, account_type, higher_is_better) > 0


def adverse_variance(actual: float, budget: float, account_type: str, higher_is_better: list[str]) -> float:
    """Variance signed so that a positive number is unfavorable (over budget for expenses, under for revenue)."""
    good_high = is_higher_better(account_type, higher_is_better)
    return round(budget - actual if good_high else actual - budget, 2)


def is_higher_better(account_type: str, higher_is_better: list[str]) -> bool:
    return account_type.strip().lower() in {v.strip().lower() for v in higher_is_better}


def _derive_variance_metrics(vd: VerifiedData, cfg: dict[str, Any]) -> None:
    """Budget-vs-actual metrics, recomputed from the rows, on NET COST: revenue rows (account types in
    `higher_is_better`) count as an offset, so actual, budget and variance share one sign logic and the
    variance equals the net unfavorable variance (same formulas as the workbook's Calc_actual / Calc_budget /
    Calc_var). The percentage is left out when the net budget is zero, never shown as 0."""
    items = vd.items
    type_col = vd.roles.get("account_type")
    good_high = list(cfg.get("higher_is_better") or [])
    actual = budget = 0.0
    for r in items:
        sign = -1.0 if is_higher_better((r.get(type_col or "") or ""), good_high) else 1.0
        actual += sign * vd.amount(r)
        budget += sign * parse_number(r[vd.roles["budget"]])
    actual, budget = round(actual, 2), round(budget, 2)
    variance = round(actual - budget, 2)
    derived: dict[str, float | None] = {
        "sum_amount": actual, "sum_budget": budget, "variance": variance,
        "variance_pct": round(variance / budget, 4) if abs(budget) > 0.005 else None,
        "unfavorable": variance,
    }
    for key, spec in cfg["metrics"].items():
        value = derived[spec["derive"]]
        if value is None:
            continue
        vd.metrics[key] = Metric(key, spec["label"], spec["unit"], value, "derived")


def _derive_metrics(vd: VerifiedData, cfg: dict[str, Any]) -> None:
    items = vd.items
    status_col = vd.roles["status"]
    exc_col = vd.roles["exception_code"]
    auto = [r for r in items if r[status_col] == cfg["auto_status"]]
    review = vd.review_rows()
    derived: dict[str, float] = {
        "count": len(items),
        "sum_amount": round(sum(vd.amount(r) for r in items), 2),
        "count_auto": len(auto),
        "auto_rate": round(len(auto) / len(items), 4) if items else 0.0,
        "count_review": len(review),
        "sum_review": round(sum(vd.amount(r) for r in review), 2),
        "count_exceptions": sum(1 for r in items if r[exc_col]),
    }
    for key, spec in cfg["metrics"].items():
        if "derive" in spec:
            value = derived[spec["derive"]]
            col = spec.get("reconcile_with") if vd.summary else None
            prov, note = "derived", ""
            if col:
                reported = float(vd.summary[col])
                tol = 0.005 if spec["unit"] != "pct" else 0.00005
                if abs(reported - value) <= tol:
                    prov = "derived+reconciled"
                    note = f"matches {col} in summary"
                else:
                    prov = "derived (MISMATCH)"
                    note = f"summary {col}={reported} vs derived {value}"
                    vd.issues.append(f"{key}: {note}")
            vd.metrics[key] = Metric(key, spec["label"], spec["unit"], value, prov, note)
        elif not vd.summary:
            # No summary table: the figure cannot be known. Placeholder keeps the pipeline's previews
            # running; its provenance says it is not reported and the app never shows it.
            vd.metrics[key] = Metric(key, spec["label"], spec["unit"], 0.0, "not-reported",
                                     "no summary table in the dataset contract")
        else:
            col = spec["source_reported"]
            vd.metrics[key] = Metric(
                key, spec["label"], spec["unit"], float(vd.summary[col]), "source-reported",
                f"taken verbatim from summary.{col}; not re-derivable from items",
            )


def fmt(metric: Metric) -> str:
    """A KPI card's text. Contracts opt in to signed and $K/$M-scaled figures; the rest keep full precision."""
    if metric.unit == "pct" and metric.signed:
        return F.pct(metric.value, signed=True)
    if metric.unit == "usd" and (metric.scaled or metric.signed):
        return F.money(metric.value, signed=metric.signed) if metric.scaled else (
            "+" + fmt_value(metric.value, "usd") if metric.value > 0 else fmt_value(metric.value, "usd"))
    return fmt_value(metric.value, metric.unit)


def fmt_delta(metric: Metric) -> str:
    """'▲ +$525.2K vs budget' for a metric with a named comparison period; '' otherwise (no period, no arrow)."""
    return (F.delta(metric.value, metric.unit, metric.period, metric.baseline, metric.delta, metric.direction)
            if metric.period else "")


def fmt_value(value: float, unit: str) -> str:
    if unit == "usd":
        return f"-${-value:,.2f}" if value < 0 else f"${value:,.2f}"
    if unit == "pct":
        return f"{value * 100:.1f}%"
    if unit == "hours":
        return f"{value:,.1f}".removesuffix(".0") + " h"
    if unit == "days":
        return f"{int(round(value)):,} days"
    return f"{int(value):,}"


# ---- aggregations used by several designs (single source for every preview) ----

def group_sum(vd: VerifiedData, rows: list[Row], role: str) -> list[tuple[str, int, float]]:
    """(value, count, amount) per value of `role`, in the dimension's canonical order."""
    col = vd.roles[role]
    count: Counter[str] = Counter()
    amt: dict[str, float] = defaultdict(float)
    for r in rows:
        count[r[col]] += 1
        amt[r[col]] += vd.amount(r)
    order = vd.dimensions.get(role, sorted(count))
    return [(v, count[v], round(amt[v], 2)) for v in order if count[v]]


def matrix(vd: VerifiedData, row_role: str, col_role: str) -> dict[tuple[str, str], tuple[int, float]]:
    out: dict[tuple[str, str], tuple[int, float]] = {}
    rc, cc = vd.roles[row_role], vd.roles[col_role]
    for r in vd.items:
        k = (r[rc], r[cc])
        n, a = out.get(k, (0, 0.0))
        out[k] = (n + 1, round(a + vd.amount(r), 2))
    return out


def queue(vd: VerifiedData) -> list[Row]:
    """Review rows ordered by severity, then age (oldest first), then amount."""
    sev = {s: i for i, s in enumerate(vd.config.get("severity_order", []))}
    sc, ac = vd.roles["severity"], vd.roles["age_days"]
    return sorted(
        vd.review_rows(),
        key=lambda r: (sev.get(r[sc], 99), -int(r[ac] or 0), -vd.amount(r)),
    )


def _derive_receivables_metrics(vd: VerifiedData, cfg: dict[str, Any]) -> None:
    """Open-invoice metrics via src/tdb/receivables.py (the same rules the workbook's CSV columns use).
    The fourth card is DSO or, when DSO cannot be computed honestly, average days past due; its label and
    context line come from that decision. Overdue share is left out without open AR, never shown as 0."""
    m = receivables.compute_metrics(vd.items, vd.roles, cfg)
    as_of, src = receivables.as_of_with_source(vd.items, vd.roles, cfg)
    _report(vd, as_of.isoformat() if as_of else None, src, True)
    for key, spec in cfg["metrics"].items():
        if spec["derive"] == "kpi4":
            k4 = m["kpi4"]
            vd.metrics[key] = Metric(key, k4.label, spec["unit"], k4.days, "derived", note=k4.context)
        elif m[spec["derive"]] is not None:
            vd.metrics[key] = Metric(key, spec["label"], spec["unit"], m[spec["derive"]], "derived")


def _reconcile_receivables(vd: VerifiedData) -> dict[str, Any]:
    """The control total is the plain sum of open_amount over the unpaid rows (credit notes included)."""
    total = receivables.compute_metrics(vd.items, vd.roles, vd.config)["control_sum"]
    col = vd.roles["amount"]
    if vd.control_total is None:
        return {"status": "not_reconciled", "detail": [
            "No control total was provided, so the open amounts were not reconciled to an outside number."]}
    diff = round(total - vd.control_total, 2)
    if abs(diff) <= 0.005:
        return {"status": "verified", "detail": [
            f"Sum of {col} over unpaid rows ({fmt_value(total, 'usd')}) ties to the control total you entered."]}
    return {"status": "failed", "detail": [
        f"Sum of {col} over unpaid rows is {fmt_value(total, 'usd')} but the control total you entered is "
        f"{fmt_value(vd.control_total, 'usd')} (difference {fmt_value(diff, 'usd')})."]}


def _derive_pnl_metrics(vd: VerifiedData, cfg: dict[str, Any]) -> None:
    """P&L metrics for the Current window via src/tdb/pnl.py (the same rules the workbook's CSV columns use). Each
    carries its prior-year value as the delta baseline; without a like-for-like prior year there is no delta.
    Margins are left out without revenue, never shown as 0."""
    m = pnl.compute_metrics(vd.items, vd.roles, cfg)
    vd.warnings.extend(m["pnl"].warnings)
    for key, spec in cfg["metrics"].items():
        value = m[spec["derive"]]
        if value is None:
            continue
        vd.metrics[key] = Metric(key, spec["label"], spec["unit"], value, "derived",
                                 note=m["pnl"].py_note, baseline=m[spec["derive"] + "_py"])


def _pnl_months(vd: VerifiedData) -> list[str]:
    return pnl.classify(vd.items, vd.roles, vd.config).months


def _derive_subscriptions_metrics(vd: VerifiedData, cfg: dict[str, Any]) -> None:
    """MRR metrics via src/tdb/saas.py (the same rules as the workbook's customer-month CSV). Ending and net new MRR
    carry the month before as the delta baseline; NRR names its cohort and GRR in the note; logo churn names its
    counts. A figure that is not computable (one month of data, no paying customers) is left out, never shown as 0."""
    m = saas.compute_metrics(vd.items, vd.roles, cfg)
    book = m["book"]
    vd.warnings.extend(book.warnings)
    _report(vd, pnl.label(book.latest) if book.latest else None, "inferred: the latest month in the file", False)
    if book.absent_churn:
        n = book.absent_churn
        if cfg.get("snapshot_complete") is True:
            vd.assumptions.append(f"{n} churn event(s) come from a customer having no row in a later month. They count "
                                  "as churn because the export is confirmed to list every paying customer every month.")
        else:
            vd.assumptions.append(f"{n} churn event(s) come only from a customer having no row in a later month. That is "
                                  "churn only if the export lists every paying customer every month (NOT confirmed); "
                                  "otherwise churn, logo churn and NRR are overstated.")
            vd.warnings.append(f"Churn not confirmed: {n} customer-month(s) are missing rather than 0. Confirm the export "
                               "is a complete monthly snapshot.")
    notes = {"nrr": book.nrr_note + (f"; GRR {fmt_value(m['grr'], 'pct')}" if m["grr"] is not None else ""),
             "logo_churn": f"{m['churned']} of {m['paying_before']} customers in {pnl.label(book.latest)}"
             if book.latest else ""}
    for key, spec in cfg["metrics"].items():
        d = spec["derive"]
        if m[d] is None:
            continue
        vd.metrics[key] = Metric(key, spec["label"], spec["unit"], m[d], "derived", note=notes.get(d, ""),
                                 baseline=m.get(d + "_prior"))


def _reconcile_subscriptions(vd: VerifiedData) -> dict[str, Any]:
    """The control total is the ending MRR of the latest month (what the billing system reports for it)."""
    book = saas.classify(vd.items, vd.roles, vd.config)
    total, month = book.mrr(book.latest), pnl.label(book.latest) if book.latest else "the latest month"
    if vd.control_total is None:
        return {"status": "not_reconciled", "detail": [
            "No control total was provided, so the ending MRR was not reconciled to an outside number."]}
    diff = round(total - vd.control_total, 2)
    if abs(diff) <= 0.005:
        return {"status": "verified", "detail": [
            f"Ending MRR for {month} ({fmt_value(total, 'usd')}) ties to the control total you entered."]}
    return {"status": "failed", "detail": [
        f"Ending MRR for {month} is {fmt_value(total, 'usd')} but the control total you entered is "
        f"{fmt_value(vd.control_total, 'usd')} (difference {fmt_value(diff, 'usd')})."]}


def _saas_months(vd: VerifiedData) -> list[str]:
    return saas.classify(vd.items, vd.roles, vd.config).months


def _derive_pipeline_metrics(vd: VerifiedData, cfg: dict[str, Any]) -> None:
    """Pipeline metrics via src/tdb/pipeline.py (the same rules as the workbook's CSV columns). Win rate and bookings
    carry the 90 days before as the delta baseline; the pipeline figures are a snapshot without one. A figure that is
    not computable (no as-of date, no closed deals) is left out, never shown as 0."""
    m = pipeline.compute_metrics(vd.items, vd.roles, cfg)
    book = m["book"]
    vd.warnings.extend(book.warnings)
    vd.assumptions.extend(book.assumptions)
    _report(vd, book.as_of.isoformat() if book.as_of else None, book.as_of_source, True)
    cov = m["coverage"]
    notes = {"open_pipeline": f"{m['open_count']} open deals"
             + (f"; {cov:.1f}x the bookings of the last {pipeline.WINDOW_DAYS} days" if cov is not None else ""),
             "weighted_pipeline": "open amount x win probability"
             + (f" ({m['weighted_pipeline'] / m['open_pipeline']:.0%} of open)" if m["open_pipeline"] else ""),
             "win_rate": f"{m['won']} won of {m['won'] + m['lost']} closed, {book.window_label()}",
             "bookings": f"{m['won']} deals won, {book.window_label()}"}
    for key, spec in cfg["metrics"].items():
        d = spec["derive"]
        if m[d] is None:
            continue
        vd.metrics[key] = Metric(key, spec["label"], spec["unit"], m[d], "derived", note=notes.get(d, ""),
                                 baseline=m.get(d + "_prior"))


def _reconcile_pipeline(vd: VerifiedData) -> dict[str, Any]:
    """The control total is the open pipeline (what the CRM reports for deals not yet closed)."""
    total = pipeline.classify(vd.items, vd.roles, vd.config).open_pipeline()
    if vd.control_total is None:
        return {"status": "not_reconciled", "detail": [
            "No control total was provided, so the open pipeline was not reconciled to an outside number."]}
    diff = round(total - vd.control_total, 2)
    if abs(diff) <= 0.005:
        return {"status": "verified", "detail": [
            f"Open pipeline ({fmt_value(total, 'usd')}) ties to the control total you entered."]}
    return {"status": "failed", "detail": [
        f"Open pipeline is {fmt_value(total, 'usd')} but the control total you entered is "
        f"{fmt_value(vd.control_total, 'usd')} (difference {fmt_value(diff, 'usd')})."]}


def _pipeline_months(vd: VerifiedData) -> set[str]:
    return {o.close.strftime("%Y-%m") for o in pipeline.classify(vd.items, vd.roles, vd.config).opps if o.close}


def _ops_months(vd: VerifiedData) -> set[str]:
    return {t.created.strftime("%Y-%m") for t in sla.classify_rows(vd.items, vd.roles, vd.config) if t.created}


@dataclass(frozen=True)
class Kind:
    """What a dataset contract's `kind` switches: its metrics, how periods are counted, extra breakdown roles,
    and whether it has one fixed template (no A/B/C design choice). Add a kind here, nowhere else in data/jobs;
    the workbook CSV columns a kind adds live in derive.DERIVED."""
    name: str
    derive: Callable[[VerifiedData, dict[str, Any]], None]
    months_from: Callable[[VerifiedData], Collection[str]] | None = None
    extra_dimensions: tuple[str, ...] = ()
    one_layout: bool = True
    reconcile: Callable[[VerifiedData], dict[str, Any]] | None = None  # None: sum of the amount role


KINDS: dict[str, Kind] = {k.name: k for k in (
    Kind("cash", _derive_metrics, one_layout=False),
    Kind("sales", _derive_sales_metrics, _months),
    Kind("variance", _derive_variance_metrics, _months),
    Kind("ops", _derive_ops_metrics, _ops_months, ("priority", "category", "agent"), reconcile=_reconcile_ops),
    Kind("receivables", _derive_receivables_metrics, reconcile=_reconcile_receivables),
    Kind("pnl", _derive_pnl_metrics, _pnl_months, ("segment", "line")),  # control total: plain sum of the amounts
    Kind("subscriptions", _derive_subscriptions_metrics, _saas_months, ("segment",),
         reconcile=_reconcile_subscriptions),
    Kind("pipeline", _derive_pipeline_metrics, _pipeline_months, ("segment", "owner", "stage"),
         reconcile=_reconcile_pipeline),
)}


def kind_of(cfg: dict[str, Any], source: str = "the dataset contract") -> Kind:
    """The contract's kind (default cash). An unknown kind is a clear error, never a silent cash build."""
    name = cfg.get("kind") or "cash"
    if name not in KINDS:
        raise DataContractError(f"{source}: unknown kind '{name}'. Known kinds: {', '.join(KINDS)}.")
    return KINDS[name]
