"""Generate the synthetic sales sample: examples/sales_growth/input/sales_orders.csv.

Deterministic (fixed seed): the same file every run. ~600 orders over 14 complete months with a
mild upward trend and seasonality, 12 products in 4 categories, 4 regions.
Run: .venv/bin/python scripts/make_sales_sample.py
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "examples" / "sales_growth" / "input" / "sales_orders.csv"
SEED = 20261125
START, END = date(2025, 9, 1), date(2026, 10, 31)  # 14 complete months
N_ORDERS = 600

# product -> (category, list price USD, gross margin, popularity weight)
PRODUCTS = {
    "Summit 45L Backpack": ("Packs", 189.0, 0.46, 9),
    "Trail Day Pack 20L": ("Packs", 89.0, 0.44, 8),
    "Alpine 2P Tent": ("Shelter", 429.0, 0.38, 6),
    "Basecamp 4P Tent": ("Shelter", 649.0, 0.36, 3),
    "Dreamer -5C Sleeping Bag": ("Shelter", 219.0, 0.41, 5),
    "Ridge Shell Jacket": ("Apparel", 259.0, 0.52, 7),
    "Merino Base Layer": ("Apparel", 99.0, 0.55, 8),
    "Trek Fleece Midlayer": ("Apparel", 139.0, 0.5, 5),
    "Peak Trekking Poles": ("Gear", 79.0, 0.48, 6),
    "Lumen Headlamp": ("Gear", 49.0, 0.58, 9),
    "Pocket Stove Kit": ("Gear", 69.0, 0.45, 4),
    "Hydro 1L Bottle": ("Gear", 29.0, 0.6, 10),
}
REGIONS = {"North America": 5, "EMEA": 3, "APAC": 2, "LATAM": 1}


def main() -> None:
    rng = random.Random(SEED)
    days = (END - START).days + 1
    names = list(PRODUCTS)
    weights = [PRODUCTS[p][3] for p in names]
    rows = []
    for _ in range(N_ORDERS):
        # later days are likelier (growth), with a mild winter/holiday bump
        d = START + timedelta(days=int(days * rng.random() ** 0.8))
        if rng.random() < 0.55 and d.month in (10, 11, 12) and d.year == 2025:
            d = d + timedelta(days=rng.randint(0, 20))
        d = min(d, END)
        product = rng.choices(names, weights)[0]
        category, price, margin, _ = PRODUCTS[product]
        units = rng.choices([1, 2, 3, 4, 5], [55, 25, 11, 6, 3])[0]
        revenue = round(units * price * rng.uniform(0.88, 1.0), 2)
        cost = round(revenue * (1 - margin + rng.uniform(-0.04, 0.04)), 2)
        region = rng.choices(list(REGIONS), list(REGIONS.values()))[0]
        rows.append((d, product, category, region, revenue, cost, units))
    rows.sort(key=lambda r: (r[0], r[1]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["order_id", "order_date", "product", "category", "region", "revenue_usd", "cost_usd", "units"])
        for i, (d, product, category, region, revenue, cost, units) in enumerate(rows, start=10001):
            w.writerow([f"SO-{i}", d.isoformat(), product, category, region, f"{revenue:.2f}", f"{cost:.2f}", units])
    print(f"wrote {len(rows)} orders to {OUT}; revenue ${sum(r[4] for r in rows):,.2f}")


if __name__ == "__main__":
    main()
