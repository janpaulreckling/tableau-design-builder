"""Generate the synthetic budget-vs-actual sample: examples/finance_variance/input/budget_actuals.csv.

Deterministic (fixed seed): the same file every run. FY 2026, 12 months, 6 departments with 4-6 accounts each
(about 340 rows). Most rows are operating expenses; two small income accounts (revenue) sit in Sales so the favorable/unfavorable
sign logic has both directions. Marketing, IT and Operations run clearly over budget; HR and G&A run under.
A monthly timing effect puts about five months under budget in total, so the monthly chart's accent
(over budget) separates months.
Run: .venv/bin/python scripts/make_variance_sample.py
"""

from __future__ import annotations

import csv
import random
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "examples" / "finance_variance" / "input" / "budget_actuals.csv"
SEED = 20261126
YEAR = 2026
# company-wide timing effect per month on expense accounts (additive to the drift): spend lands early or late
# against plan, so about five months close under budget even though the year runs over
MONTH_SHOCK = {1: -0.075, 2: -0.03, 3: 0.0, 4: 0.02, 5: -0.05, 6: 0.03, 7: -0.055, 8: 0.01, 9: 0.04,
               10: -0.05, 11: 0.03, 12: 0.05}

# department -> (mean overspend vs budget, [(account, account_type, monthly budget USD)])
DEPARTMENTS: dict[str, tuple[float, list[tuple[str, str, int]]]] = {
    "Marketing": (0.14, [("Paid media", "expense", 96000), ("Events and sponsorships", "expense", 41000),
                         ("Agency fees", "expense", 28000), ("Content production", "expense", 19000),
                         ("Marketing software", "expense", 12000)]),
    "Sales": (-0.02, [("Partner rebates", "revenue", 26000), ("Cost recoveries", "revenue", 14000),
                      ("Salaries and commissions", "expense", 210000), ("Travel and entertainment", "expense", 36000),
                      ("Sales tools", "expense", 14000)]),
    "Operations": (0.06, [("Logistics and freight", "expense", 118000), ("Warehouse leases", "expense", 64000),
                          ("Contract labor", "expense", 47000), ("Equipment maintenance", "expense", 22000),
                          ("Supplies", "expense", 15000)]),
    "IT": (0.09, [("Cloud hosting", "expense", 88000), ("Software licenses", "expense", 52000),
                  ("Contractors", "expense", 39000), ("Hardware", "expense", 17000)]),
    "HR": (-0.05, [("Salaries and benefits", "expense", 155000), ("Recruiting", "expense", 31000),
                   ("Training", "expense", 14000), ("Employee programs", "expense", 9000)]),
    "G&A": (-0.03, [("Salaries and benefits", "expense", 132000), ("Professional fees", "expense", 46000),
                    ("Insurance", "expense", 24000), ("Office and facilities", "expense", 38000),
                    ("Bank and card fees", "expense", 8000)]),
}


def main() -> None:
    rng = random.Random(SEED)
    rows: list[tuple[str, str, str, str, float, float, float]] = []
    for month in range(1, 13):
        period = date(YEAR, month, 1).isoformat()
        season = 1.0 + 0.05 * (1 if month in (3, 6, 9, 12) else 0)  # quarter-end bump in planned spend
        for dept, (bias, accounts) in DEPARTMENTS.items():
            for account, kind, base in accounts:
                budget = round(base * season * (1 + 0.004 * month), 2)
                if kind == "revenue":
                    drift = -0.045 if account == "Partner rebates" else 0.03  # partner rebates miss plan
                else:
                    drift = bias * (0.6 + 0.8 * month / 12) + MONTH_SHOCK[month]  # overspend builds up over the year
                actual = round(budget * (1 + drift + rng.uniform(-0.05, 0.05)), 2)
                prior = round(budget * rng.uniform(0.9, 1.04), 2)
                rows.append((period, dept, account, kind, actual, budget, prior))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["period", "department", "account", "account_type", "actual_usd", "budget_usd",
                    "prior_year_usd"])
        for r in rows:
            w.writerow([*r[:4], f"{r[4]:.2f}", f"{r[5]:.2f}", f"{r[6]:.2f}"])
    print(f"wrote {len(rows)} rows to {OUT}; actual ${sum(r[4] for r in rows):,.2f}")


if __name__ == "__main__":
    main()
