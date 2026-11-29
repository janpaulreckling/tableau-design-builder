"""SLA rules for support tickets (stdlib only): timestamps, as-of time, per-ticket status, the four metrics.

One implementation shared by `derive.py` (columns written into the workbook's CSV copy) and `data.py`
(the app's KPI cards), so the numbers in the app and in the workbook cannot drift apart.

Rules (see datasets/support_tickets.yaml):
- target hours: the ticket's own sla_hours, else the by-priority table (lower-cased), else the default.
- Met: resolved within target. Breached: resolved after target, or still open and older than target as of
  the as-of time (latest timestamp in the file). Open: still open and within target (not counted yet).
- SLA breach rate = Breached / (Met + Breached); omitted when that denominator is 0.
- A precomputed SLA result (`sla_met` role, e.g. ServiceNow's made_sla: true/false, yes/no, 1/0, met/breached)
  replaces the hours rule for every ticket that has one: true = Met (Open while unresolved), false = Breached.
  The source system knows pauses, calendars and targets this file does not carry. A blank flag falls back to hours.
- A priority that is not in sla_hours_by_priority (and has no own sla_hours) uses default_sla_hours; the
  assumptions name those priorities and how many tickets they cover.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

MET, BREACHED, OPEN = "Met", "Breached", "Open"
_FORMATS = ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M",
            "%m/%d/%Y", "%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S")


def parse_ts(raw: str | None) -> datetime | None:
    """'2026-03-31', '2026-03-31 14:05[:00]', '2026-03-31T14:05:00', '3/31/2026[ 14:05]' -> datetime.

    Blank or unrecognised text gives None (a blank resolved_at means the ticket is open)."""
    v = (raw or "").strip()
    if not v:
        return None
    for fmt in _FORMATS:
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            continue
    return None


def as_of_time(created: Iterable[str | None], resolved: Iterable[str | None]) -> datetime | None:
    """Latest created/resolved timestamp in the file: 'now' for the purpose of overdue open tickets."""
    stamps = [t for t in (parse_ts(x) for x in (*created, *resolved)) if t is not None]
    return max(stamps) if stamps else None


def target_hours(own: str | None, priority: str | None, by_priority: Mapping[str, float], default: float) -> float:
    """Own sla_hours (if a positive number), else by lower-cased priority, else the default."""
    try:
        v = float((own or "").strip().replace(",", ""))
        if v > 0:
            return v
    except ValueError:
        pass
    table = {str(k).strip().lower(): float(x) for k, x in by_priority.items()}
    return table.get((priority or "").strip().lower(), float(default))


class TimestampError(ValueError):
    """A created_at / resolved_at value that is not one of the accepted formats (never silently misclassified)."""


@dataclass(frozen=True)
class Ticket:
    created: datetime | None
    resolution_hours: float | None  # None while open
    target: float
    status: str  # Met | Breached | Open
    is_open: bool


_TRUE, _FALSE = {"true", "yes", "y", "1", "met", "t"}, {"false", "no", "n", "0", "breached", "missed", "f"}


def met_flag(raw: str | None) -> bool | None:
    """'true'/'yes'/'1'/'met' -> True, 'false'/'no'/'0'/'breached' -> False, blank -> None; anything else raises."""
    v = (raw or "").strip().lower()
    if not v:
        return None
    if v in _TRUE:
        return True
    if v in _FALSE:
        return False
    raise TimestampError(f"SLA met flag '{(raw or '').strip()}' is not true/false, yes/no, 1/0 or met/breached")


def classify(created_raw: str | None, resolved_raw: str | None, own_sla: str | None, priority: str | None,
             cfg: Mapping[str, Any], as_of: datetime | None, met_raw: str | None = None) -> Ticket:
    """Per-ticket target, resolution hours and SLA status. `cfg` is the dataset contract."""
    created, resolved = parse_ts(created_raw), parse_ts(resolved_raw)
    if created is None:
        raise TimestampError(f"created_at '{(created_raw or '').strip()}' is not a date or timestamp "
                             "such as 2026-03-31 14:05")
    resolved_text = (resolved_raw or "").strip()
    if resolved_text and resolved is None:
        raise TimestampError(f"resolved_at '{resolved_text}' is not a date or timestamp "
                             "such as 2026-03-31 14:05 (leave it blank for an open ticket)")
    target = target_hours(own_sla, priority, cfg.get("sla_hours_by_priority") or {},
                          float(cfg.get("default_sla_hours", 24)))
    flag = met_flag(met_raw)
    if resolved is not None:
        hours = round(max((resolved - created).total_seconds(), 0.0) / 3600, 2)
        if flag is not None:
            return Ticket(created, hours, target, MET if flag else BREACHED, False)
        return Ticket(created, hours, target, MET if hours <= target else BREACHED, False)
    if flag is not None:
        return Ticket(created, None, target, OPEN if flag else BREACHED, True)
    overdue = as_of is not None and (as_of - created).total_seconds() / 3600 > target
    return Ticket(created, None, target, BREACHED if overdue else OPEN, True)


def classify_rows(rows: Iterable[Mapping[str, str]], roles: Mapping[str, str], cfg: Mapping[str, Any]) -> list[Ticket]:
    """Classify every row; the as-of time comes from the whole file. Missing optional roles read as blank."""
    rows = list(rows)
    c_col, r_col = roles["date"], roles["resolved"]
    as_of = as_of_time((r.get(c_col) for r in rows), (r.get(r_col) for r in rows))
    p_col, s_col, m_col = roles.get("priority", ""), roles.get("sla_hours", ""), roles.get("sla_met", "")
    out = []
    for n, r in enumerate(rows, start=2):
        try:
            out.append(classify(r.get(c_col), r.get(r_col), r.get(s_col) if s_col else None,
                                r.get(p_col) if p_col else None, cfg, as_of, r.get(m_col) if m_col else None))
        except TimestampError as exc:
            raise TimestampError(f"row {n}: {exc}") from exc
    return out


def assumptions(rows: Iterable[Mapping[str, str]], roles: Mapping[str, str], cfg: Mapping[str, Any]) -> list[str]:
    """The material SLA rules this file relies on, in business language (shown before a build and in the handoff)."""
    rows = list(rows)
    table = {str(k).strip().lower() for k in (cfg.get("sla_hours_by_priority") or {})}
    p_col, s_col, m_col = roles.get("priority", ""), roles.get("sla_hours", ""), roles.get("sla_met", "")
    flagged = sum(met_flag(r.get(m_col)) is not None for r in rows) if m_col else 0
    unknown: dict[str, int] = {}
    for r in rows:
        if m_col and met_flag(r.get(m_col)) is not None:
            continue  # the source's own result decides; the target does not matter
        try:
            if float((r.get(s_col) or "").strip().replace(",", "")) > 0 if s_col else False:
                continue
        except ValueError:
            pass
        p = (r.get(p_col) or "").strip() if p_col else ""
        if p.lower() not in table:
            unknown[p or "(blank)"] = unknown.get(p or "(blank)", 0) + 1
    out = []
    if m_col:
        out.append(f"SLA met / breached comes from column '{m_col}' for {flagged:,} of {len(rows):,} tickets "
                   "(the source system's own result)" + ("; the rest use resolution hours vs target." if
                                                         flagged < len(rows) else "."))
    if unknown:
        default = float(cfg.get("default_sla_hours", 24))
        names = ", ".join(f"'{k}' ({v:,})" for k, v in sorted(unknown.items(), key=lambda t: -t[1])[:5])
        out.append(f"{sum(unknown.values()):,} tickets have a priority with no SLA target in the contract ({names}); "
                   f"they are measured against the default of {default:g} hours. If that is not your target, "
                   "map a precomputed SLA result or an SLA-hours column.")
    out.append("Open tickets are judged as of the latest timestamp in the file (inferred), not today.")
    return out


def compute_metrics(rows: Iterable[Mapping[str, str]], roles: Mapping[str, str],
                    cfg: Mapping[str, Any]) -> dict[str, float | None]:
    """tickets, median_hours, open_backlog, sla_breach_pct (None when not computable)."""
    tickets = classify_rows(rows, roles, cfg)
    hours = [t.resolution_hours for t in tickets if t.resolution_hours is not None]
    met = sum(t.status == MET for t in tickets)
    breached = sum(t.status == BREACHED for t in tickets)
    return {
        "tickets": float(len(tickets)),
        "median_hours": round(statistics.median(hours), 2) if hours else None,
        "open_backlog": float(sum(t.is_open for t in tickets)),
        "sla_breach_pct": round(breached / (met + breached), 4) if met + breached else None,
    }
