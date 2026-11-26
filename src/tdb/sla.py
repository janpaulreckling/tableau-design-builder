"""SLA rules for support tickets (stdlib only): timestamps, as-of time, per-ticket status, the four metrics.

One implementation shared by `derive.py` (columns written into the workbook's CSV copy) and `data.py`
(the app's KPI cards), so the numbers in the app and in the workbook cannot drift apart.

Rules (see datasets/support_tickets.yaml):
- target hours: the ticket's own sla_hours, else the by-priority table (lower-cased), else the default.
- Met: resolved within target. Breached: resolved after target, or still open and older than target as of
  the as-of time (latest timestamp in the file). Open: still open and within target (not counted yet).
- SLA breach rate = Breached / (Met + Breached); omitted when that denominator is 0.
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


def classify(created_raw: str | None, resolved_raw: str | None, own_sla: str | None, priority: str | None,
             cfg: Mapping[str, Any], as_of: datetime | None) -> Ticket:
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
    if resolved is not None:
        hours = round(max((resolved - created).total_seconds(), 0.0) / 3600, 2)
        return Ticket(created, hours, target, MET if hours <= target else BREACHED, False)
    overdue = as_of is not None and (as_of - created).total_seconds() / 3600 > target
    return Ticket(created, None, target, BREACHED if overdue else OPEN, True)


def classify_rows(rows: Iterable[Mapping[str, str]], roles: Mapping[str, str], cfg: Mapping[str, Any]) -> list[Ticket]:
    """Classify every row; the as-of time comes from the whole file. Missing optional roles read as blank."""
    rows = list(rows)
    c_col, r_col = roles["date"], roles["resolved"]
    as_of = as_of_time((r.get(c_col) for r in rows), (r.get(r_col) for r in rows))
    p_col, s_col = roles.get("priority", ""), roles.get("sla_hours", "")
    return [classify(r.get(c_col), r.get(r_col), r.get(s_col) if s_col else None,
                     r.get(p_col) if p_col else None, cfg, as_of) for r in rows]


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
