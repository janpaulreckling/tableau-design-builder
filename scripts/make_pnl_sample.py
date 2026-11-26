"""Generate the synthetic monthly P&L sample: examples/pnl_margin/input/pnl_lines.csv (seeded, reproducible).

A signed P&L export (revenue positive, returns and every cost negative) for five segments and 13 lines over the
24 months Nov 2024 - Oct 2026, scenario Actual, plus a Budget block for Jul - Dec 2026 that the template must
exclude. Gross margin is about 42.5% in the prior year. In the current year three segments improve by 2-3 points
and two (Consumer, Online) lose 2.5 points, and three months (Feb, Jun, Sep 2026) dip 3.5 points across the board,
so the accent marks exactly two segments and three months.

    .venv/bin/python scripts/make_pnl_sample.py
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

SEED = 20261126
OUT = Path(__file__).resolve().parent.parent / "examples" / "pnl_margin" / "input" / "pnl_lines.csv"
FIRST, MONTHS = (2024, 11), 24
BUDGET_MONTHS = ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"]
SHOCK_MONTHS, SHOCK = {"2026-02", "2026-06", "2026-09"}, -0.035
SEASON = [0.92, 0.94, 1.0, 1.0, 1.02, 1.0, 0.96, 0.98, 1.03, 1.05, 1.06, 1.08]  # Jan..Dec
# segment -> (net revenue per month in the prior year, growth in the current year, prior-year gross margin,
#             margin shift in the current year, product share of revenue, materials share of COGS, returns rate,
#             marketing share of revenue)
SEGMENTS = {
    "Industrial": (1_100_000, 0.06, 0.38, 0.030, 0.85, 0.65, 0.010, 0.040),
    "Consumer":   (900_000, 0.02, 0.44, -0.025, 0.85, 0.65, 0.030, 0.060),
    "Healthcare": (750_000, 0.09, 0.48, 0.030, 0.85, 0.65, 0.010, 0.040),
    "Services":   (550_000, 0.05, 0.40, 0.020, 0.30, 0.20, 0.005, 0.030),
    "Online":     (400_000, 0.15, 0.46, -0.025, 0.85, 0.65, 0.040, 0.090),
}
HEADER = ["period", "segment", "line_item", "category", "scenario", "amount_usd"]


def months() -> list[str]:
    y, m = FIRST
    out = []
    for _ in range(MONTHS):
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def lines(rng: random.Random, seg: str, ym: str, current: bool, budget: bool = False) -> list[tuple[str, str, float]]:
    """(line item, category, signed amount) for one segment and month."""
    base, growth, gm, shift, product, materials, returns, marketing = SEGMENTS[seg]
    noise = 1.0 if budget else rng.uniform(0.97, 1.03)
    net = base * SEASON[int(ym[5:7]) - 1] * (1 + growth if current else 1) * noise
    margin = gm + (shift if current else 0.0) + (SHOCK if ym in SHOCK_MONTHS and not budget else 0.0)
    margin += 0.0 if budget else rng.uniform(-0.0025, 0.0025)
    gross = net / (1 - returns)
    cogs = net * (1 - margin)
    opex = {"Salaries & wages": 0.14 * net, "Marketing": marketing * net, "Rent & facilities": 0.035 * base,
            "Software & IT": 0.02 * net, "Travel": 0.01 * net * (1.0 if budget else rng.uniform(0.8, 1.2))}
    dep = 0.025 * base
    interest = 0.006 * base
    ebit = net - cogs - sum(opex.values()) - dep
    tax = max(0.0, 0.24 * (ebit - interest))
    out = [("Product revenue", "Revenue", gross * product), ("Service revenue", "Revenue", gross * (1 - product)),
           ("Sales returns", "Revenue", -gross * returns),
           ("Materials", "Cost of sales", -cogs * materials), ("Direct labor", "Cost of sales", -cogs * (1 - materials))]
    out += [(name, "Operating expense", -v) for name, v in opex.items()]
    out += [("Depreciation", "Depreciation", -dep), ("Interest expense", "Interest", -interest),
            ("Income tax", "Tax", -tax)]
    return out


def main() -> None:
    rng = random.Random(SEED)
    rows = []
    span = months()
    for i, ym in enumerate(span):
        for seg in SEGMENTS:
            for item, cat, amt in lines(rng, seg, ym, current=i >= 12):
                rows.append([f"{ym}-01", seg, item, cat, "Actual", f"{amt:.2f}"])
    for ym in BUDGET_MONTHS:
        for seg in SEGMENTS:
            for item, cat, amt in lines(rng, seg, ym, current=True, budget=True):
                rows.append([f"{ym}-01", seg, item, cat, "Budget", f"{amt * 1.04 if cat == 'Revenue' else amt:.2f}"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(HEADER)
        w.writerows(rows)
    print(f"wrote {OUT} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
