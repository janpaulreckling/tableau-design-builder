"""Load a dataset contract, read the data in place, derive and reconcile metrics.

Numbers shown in any preview come only from `VerifiedData.metrics`; nothing is invented.
"""

from __future__ import annotations

import csv
import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .paths import resolve

Row = dict[str, str]


@dataclass
class Metric:
    key: str
    label: str
    unit: str  # usd | count | pct
    value: float
    provenance: str  # "derived+reconciled" | "derived" | "source-reported"
    note: str = ""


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
    config: dict[str, Any] = field(default_factory=dict)
    fingerprint: str = ""

    def amount(self, row: Row) -> float:
        return float(row[self.roles["amount"]] or 0)

    def is_review(self, row: Row) -> bool:
        return row[self.roles["status"]] in self.config["review_statuses"]

    def review_rows(self) -> list[Row]:
        return [r for r in self.items if self.is_review(r)]


class DataContractError(ValueError):
    """The CSV lacks a column the dataset contract maps to a role."""


def load_config(path: Path) -> dict[str, Any]:
    cfg: dict[str, Any] = yaml.safe_load(path.read_text())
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
    summaries = _read_csv(src / tables["summary"])
    summary = summaries[-1]
    roles: dict[str, str] = cfg["roles"]
    columns = set(items[0].keys()) if items else set()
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
        periods=len(summaries),
        config=cfg,
        fingerprint=digest.hexdigest()[:16],
    )
    orders = {"severity": cfg.get("severity_order"), "aging": cfg.get("aging_order")}
    for role in ("status", "tier", "exception", "severity", "aging", "source", "customer"):
        if role in available:
            vd.dimensions[role] = _order([r[roles[role]] for r in items], orders.get(role))
    _derive_metrics(vd, cfg)
    return vd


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
            col = spec.get("reconcile_with")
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
        else:
            col = spec["source_reported"]
            vd.metrics[key] = Metric(
                key, spec["label"], spec["unit"], float(vd.summary[col]), "source-reported",
                f"taken verbatim from summary.{col}; not re-derivable from items",
            )


def fmt(metric: Metric) -> str:
    return fmt_value(metric.value, metric.unit)


def fmt_value(value: float, unit: str) -> str:
    if unit == "usd":
        return f"${value:,.2f}"
    if unit == "pct":
        return f"{value * 100:.1f}%"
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
