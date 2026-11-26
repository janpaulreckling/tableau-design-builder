"""Derived columns the generated workbooks read instead of Tableau table calculations.

Ranking and top-N are computed here, in Python, and written into the CSV copy a job hands to Tableau.
Tableau only filters and colours by a plain text column, so the result does not depend on how a table
calculation is addressed, partitioned or re-evaluated after a dashboard filter.

sales    -> product_rank (1 = most revenue), product_tier ("Top 3" | "Other top 10" | "Other")
variance -> account_rank (1 = largest unfavorable variance), account_tier ("Top 10" | "Other")
ops      -> created_date, resolution_hours, sla_target_hours, sla_status, is_open, is_met, is_breached (src/tdb/sla.py)
Ties break on the name, so the output is deterministic. The ranking covers the whole file (it does not
re-rank when a dashboard filter is applied). The source CSV is never modified.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Any

from . import sla
from .data import adverse_variance, kind_of, parse_number

TOP_N = 10
TOP_ACCENT = 3
OPS_RAW_ROLES = ["id", "date", "resolved", "priority", "category", "agent", "sla_hours"]
OPS_DERIVED = ["created_date", "resolution_hours", "sla_target_hours", "sla_status", "is_open", "is_met",
               "is_breached"]


# columns each kind adds to the workbook's CSV copy; one entry per kind in data.KINDS (a test checks this)
DERIVED: dict[str, list[str]] = {"cash": [], "sales": ["product_rank", "product_tier"],
                                 "variance": ["account_rank", "account_tier"], "ops": OPS_DERIVED}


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

    `dest` is a plain copy when the contract kind has none. Reads columns by the contract's roles."""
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


def _fmt_num(x: float) -> str:
    """Plain decimal, at most two places, no exponent: 12345.67, 1234567, 4."""
    text = f"{round(x, 2):.2f}"
    return text.rstrip("0").rstrip(".")


def _write_ops(rows: list[dict[str, str]], dest: Path, cfg: dict[str, Any]) -> None:
    """Support tickets: the seven contract columns (blank when the source lacks an optional one), then the
    derived columns in the order the workbook expects."""
    roles = cfg["roles"]
    raw_cols = [roles.get(r, r) for r in OPS_RAW_ROLES]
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
