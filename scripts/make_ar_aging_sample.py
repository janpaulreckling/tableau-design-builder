"""Generate the synthetic open-invoice sample: examples/ar_aging/input/open_invoices.csv (seeded, reproducible).

An AR ledger export as of 2026-11-30: about 400 paid invoices (status Paid, open amount 0, a paid date) and
about 220 open ones. The open invoices spread over the aging buckets (roughly 50% Current, 23% 1-30, 11% 31-60,
8% 61-90, 8% 90+); most of the money over 60 days sits with five customers, so the accent on the 61+ buckets
and on the top 3 overdue customers carries information. About 3% are credit notes (negative open amount) and
some open invoices are partly paid (open amount below the invoice amount).

    .venv/bin/python scripts/make_ar_aging_sample.py
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 20261126
OUT = Path(__file__).resolve().parent.parent / "examples" / "ar_aging" / "input" / "open_invoices.csv"
AS_OF = date(2026, 11, 30)
START = date(2026, 5, 1)
N_PAID, N_OPEN, N_CREDIT = 400, 214, 7
TERMS = {"Net 15": 15, "Net 30": 30, "Net 45": 45, "Net 60": 60}
TERM_WEIGHTS = [0.15, 0.50, 0.20, 0.15]
# bucket -> (share of open invoices, days past due range)
BUCKETS = {"Current": (0.50, (-58, 0)), "1-30": (0.23, (1, 30)), "31-60": (0.11, (31, 60)),
           "61-90": (0.08, (61, 90)), "90+": (0.08, (91, 150))}
PREFIX = ["Alder", "Birchwood", "Cedar", "Delta", "Ember", "Fjordline", "Granite", "Harborview", "Iris", "Juniper",
          "Kestrel", "Lumen", "Maplecrest", "Nimbus", "Orchid", "Pioneer", "Quarry", "Ridgeway", "Summit", "Tidal",
          "Upland", "Vantage", "Willow", "Yarrow", "Zephyr", "Aspen", "Beacon", "Coral", "Driftwood", "Evergreen",
          "Foxglove", "Glacier", "Heron", "Ironwood", "Jasper", "Kingfisher", "Larkspur", "Meridian", "Northgate", "Oakridge"]
SUFFIX = ["Logistics", "Foods", "Health", "Systems", "Retail"]
COLLECTORS = ["Ana Torres", "Ben Okafor", "Chloe Martin", "Dev Patel"]
HEADER = ["invoice_id", "customer", "invoice_date", "due_date", "open_amount", "invoice_amount", "payment_terms",
          "collector", "invoice_status", "paid_date", "as_of_date"]


def _customers(rng: random.Random) -> list[str]:
    return sorted(f"{p} {rng.choice(SUFFIX)}" for p in PREFIX)  # 40 customers, one per name


def _amount(rng: random.Random) -> float:
    return round(min(180_000.0, rng.lognormvariate(9.25, 0.85)), 2)  # median about $10K


def main() -> None:
    rng = random.Random(SEED)
    customers = _customers(rng)
    risky = rng.sample(customers, 5)  # where most of the 61+ money sits
    owner = {c: COLLECTORS[i % len(COLLECTORS)] for i, c in enumerate(customers)}
    rows: list[dict[str, str]] = []

    for _ in range(N_PAID):
        terms = rng.choices(list(TERMS), TERM_WEIGHTS)[0]
        inv = START + timedelta(days=rng.randrange((AS_OF - START).days - 5))
        due = inv + timedelta(days=TERMS[terms])
        paid = due + timedelta(days=rng.randint(-12, 28))
        if paid > AS_OF:  # not paid yet by the as-of date: written as open below instead
            continue
        cust = rng.choice(customers)
        amt = _amount(rng)
        rows.append({"customer": cust, "invoice_date": inv.isoformat(), "due_date": due.isoformat(),
                     "open_amount": "0.00", "invoice_amount": f"{amt:.2f}", "payment_terms": terms,
                     "collector": owner[cust], "invoice_status": "Paid", "paid_date": paid.isoformat()})

    names, weights = list(BUCKETS), [BUCKETS[b][0] for b in BUCKETS]
    for _ in range(N_OPEN):
        bucket = rng.choices(names, weights)[0]
        lo, hi = BUCKETS[bucket][1]
        dpd = rng.randint(lo, hi)
        terms = rng.choices(list(TERMS), TERM_WEIGHTS)[0]
        due = AS_OF - timedelta(days=dpd)
        inv = due - timedelta(days=TERMS[terms])
        if inv > AS_OF:  # a 'Current' invoice cannot be dated after the as-of date
            inv, due = AS_OF - timedelta(days=rng.randint(0, 10)), AS_OF + timedelta(days=rng.randint(5, 40))
        old = bucket in ("61-90", "90+")
        cust = rng.choice(risky) if old and rng.random() < 0.75 else rng.choice(customers)
        amt = _amount(rng) * (1.8 if old and cust in risky else 1.0)
        part = rng.random() < 0.15
        open_amt = round(amt * rng.uniform(0.3, 0.8), 2) if part else round(amt, 2)
        rows.append({"customer": cust, "invoice_date": inv.isoformat(), "due_date": due.isoformat(),
                     "open_amount": f"{open_amt:.2f}", "invoice_amount": f"{amt:.2f}", "payment_terms": terms,
                     "collector": owner[cust], "invoice_status": "Partially paid" if part else "Open",
                     "paid_date": ""})

    for _ in range(N_CREDIT):
        cust = rng.choice(customers)
        inv = AS_OF - timedelta(days=rng.randint(5, 120))
        amt = -round(rng.uniform(300, 6_000), 2)
        rows.append({"customer": cust, "invoice_date": inv.isoformat(), "due_date": inv.isoformat(),
                     "open_amount": f"{amt:.2f}", "invoice_amount": f"{amt:.2f}", "payment_terms": "Net 30",
                     "collector": owner[cust], "invoice_status": "Open", "paid_date": ""})

    rows.sort(key=lambda r: (r["invoice_date"], r["customer"], r["invoice_amount"]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADER, lineterminator="\n")
        w.writeheader()
        for n, r in enumerate(rows, start=1):
            prefix = "CN" if r["open_amount"].startswith("-") else "INV"
            w.writerow({"invoice_id": f"{prefix}-{26000 + n}", **r, "as_of_date": AS_OF.isoformat()})
    print(f"wrote {OUT} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
