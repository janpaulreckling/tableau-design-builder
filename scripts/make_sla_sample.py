"""Generate the synthetic support-ticket sample: examples/ops_sla/input/support_tickets.csv (seeded, reproducible).

~750 tickets created 2026-01..2026-12. SLA breach rate varies on purpose: Integration and Bug Report sit above the
10% ceiling, March / August / November are bad months, the rest are below it, so the dashboard's accent carries
information. ~8% of tickets are still open at the end (stuck tickets from the last months plus the latest days).

    .venv/bin/python scripts/make_sla_sample.py
"""

from __future__ import annotations

import csv
import math
import random
from datetime import datetime, timedelta
from pathlib import Path
from statistics import NormalDist

SEED = 20261126
OUT = Path(__file__).resolve().parent.parent / "examples" / "ops_sla" / "input" / "support_tickets.csv"
SLA_BY_PRIORITY = {"urgent": 4, "high": 8, "normal": 24, "low": 72}
PRIORITY_WEIGHTS = {"urgent": 0.08, "high": 0.22, "normal": 0.50, "low": 0.20}
# category -> (weight, base probability of meeting the SLA)
CATEGORIES = {"Billing": (0.20, 0.999), "Login & Access": (0.22, 0.998), "Shipping": (0.17, 0.995),
              "Feature Request": (0.11, 0.999), "Integration": (0.15, 0.80), "Bug Report": (0.15, 0.84)}
PROBLEM_CATEGORIES = {"Integration", "Bug Report"}
MONTH_FACTOR = {3: 0.88, 8: 0.85, 11: 0.90}  # bad months; every other month is 1.0
AGENTS = ["Ana Torres", "Ben Okafor", "Chloe Martin", "Dev Patel", "Elena Rossi", "Farid Haddad", "Grace Kim"]
END = datetime(2026, 12, 31, 23, 59)
N = 750
SIGMA = 0.55
STALE_OPEN = 0.01  # share of tickets, any month, that are still open (stuck, overdue)
STALE_BAD = 0.14 # same, for the problem categories (stuck tickets pile up there)
STALE_RECENT = 0.35 # same, for tickets created from STALE_FROM on
STALE_FROM = datetime(2026, 11, 15)
OWN_SLA = (2, 12, 48)


def _created(rng: random.Random) -> datetime:
    while True:
        day = datetime(2026, 1, 1) + timedelta(days=rng.randrange(365))
        if day.weekday() >= 5 and rng.random() < 0.8:
            continue  # few weekend tickets
        return day.replace(hour=rng.randrange(7, 20), minute=rng.randrange(60))


def make(seed: int = SEED) -> list[dict[str, str]]:
    rng = random.Random(seed)
    nd = NormalDist()
    rows = []
    for _ in range(N):
        created = _created(rng)
        priority = rng.choices(list(PRIORITY_WEIGHTS), list(PRIORITY_WEIGHTS.values()))[0]
        cat_name = rng.choices(list(CATEGORIES), [w for w, _ in CATEGORIES.values()])[0]
        p_met = min(0.999, CATEGORIES[cat_name][1] * MONTH_FACTOR.get(created.month, 1.0))
        own = rng.choice(OWN_SLA) if rng.random() < 0.06 else None
        target = own or SLA_BY_PRIORITY[priority]
        mu = -SIGMA * nd.inv_cdf(p_met)
        hours = target * math.exp(mu + SIGMA * rng.gauss(0, 1))
        resolved: datetime | None = created + timedelta(minutes=round(hours * 60))
        stale = STALE_BAD if cat_name in PROBLEM_CATEGORIES else STALE_OPEN
        if rng.random() < (max(stale, STALE_RECENT) if created >= STALE_FROM else stale) or (resolved and resolved > END):
            resolved = None
        rows.append({"ticket_id": "", "created_at": created.strftime("%Y-%m-%d %H:%M"),
                     "resolved_at": resolved.strftime("%Y-%m-%d %H:%M") if resolved else "",
                     "priority": priority, "category": cat_name, "agent": rng.choice(AGENTS),
                     "sla_hours": str(own) if own else ""})
    rows.sort(key=lambda r: r["created_at"])
    for i, r in enumerate(rows, start=1):
        r["ticket_id"] = f"T-{10000 + i}"
    return rows


def main() -> None:
    rows = make()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    open_n = sum(1 for r in rows if not r["resolved_at"])
    print(f"wrote {len(rows)} tickets to {OUT} ({open_n} open, {open_n / len(rows):.1%})")


if __name__ == "__main__":
    main()
