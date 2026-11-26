"""Generate the synthetic MRR sample: examples/saas_retention/input/mrr_by_customer.csv (seeded, reproducible).

One row per paying customer and month over the 24 months Nov 2024 - Oct 2026, for four segments. Enterprise and
Mid-Market expand faster than they churn (NRR above 100%); SMB churns and Education contracts every summer (NRR
below 100%), so the accent marks exactly those two. Two months lose more than they win: Mar 2026 (an SMB price
change) and Jul 2026 (Education summer downgrades and non-renewals), and new logos slow to 40% of the usual pace across
the company in both months, so net new MRR is negative there. A few
customers come back after a gap (reactivation), and some export the same month twice (an add-on line).

    .venv/bin/python scripts/make_saas_sample.py
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

SEED = 20261126
OUT = Path(__file__).resolve().parent.parent / "examples" / "saas_retention" / "input" / "mrr_by_customer.csv"
FIRST, MONTHS = (2024, 11), 24
# segment -> (customers at start, new per month, MRR range, monthly churn, monthly expansion chance,
#             expansion size, monthly contraction chance)
SEGMENTS = {
    "Enterprise": (28, 0.6, (12_000, 45_000), 0.003, 0.10, (0.08, 0.25), 0.01),
    "Mid-Market": (70, 2.5, (2_000, 9_000), 0.005, 0.12, (0.10, 0.30), 0.01),
    "SMB":        (190, 9.0, (150, 1_200), 0.012, 0.03, (0.10, 0.40), 0.02),
    "Education":  (45, 1.5, (800, 4_000), 0.008, 0.03, (0.05, 0.20), 0.02),
}
SHOCKS = {("SMB", "2026-03"): (0.12, 0.70), ("Education", "2026-07"): (0.12, 0.80)}  # (churn, downgrade) rate;
SHOCK_NEW = 0.4                                                        # share of usual new logos in the whole shock month
EDU_SUMMER = {"06", "07", "08"}                                         # Education contracts in summer
HEADER = ["customer_id", "customer_name", "segment", "month", "mrr"]
WORDS_A = ["Blue", "North", "Bright", "Iron", "Clear", "Summit", "Harbor", "Cedar", "Atlas", "Silver", "Pioneer",
           "Granite", "Maple", "Vertex", "Copper", "Lumen", "Orbit", "Prairie", "Quarry", "Signal"]
WORDS_B = ["Labs", "Systems", "Health", "Logistics", "Foods", "Partners", "Analytics", "Works", "Retail", "Energy",
           "Studios", "Academy", "Robotics", "Capital", "Clinic", "Freight", "Media", "Supply", "Bank", "Group"]


def months() -> list[str]:
    y, m = FIRST
    out = []
    for _ in range(MONTHS):
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def main() -> None:
    rng = random.Random(SEED)
    used: set[str] = set()
    seq = 0

    def new_customer(seg: str, month: str) -> dict[str, object]:
        nonlocal seq
        seq += 1
        while True:
            name = f"{rng.choice(WORDS_A)} {rng.choice(WORDS_B)}"
            name = name if name not in used else f"{name} {rng.choice(['Inc', 'LLC', 'Co', 'Ltd'])}"
            if name not in used:
                used.add(name)
                break
        lo, hi = SEGMENTS[seg][2]
        return {"id": f"C{seq:04d}", "name": name, "seg": seg, "mrr": float(round(rng.uniform(lo, hi), -1)),
                "paused": 0, "gone": False, "joined": month}

    book = [new_customer(seg, months()[0]) for seg, spec in SEGMENTS.items() for _ in range(spec[0])]
    rows: list[list[str]] = []
    for i, month in enumerate(months()):
        for seg, (_, per_month, _, churn, exp_p, exp_size, con_p) in SEGMENTS.items():
            if i == 0:
                continue
            shock = any(m == month for _, m in SHOCKS)
            per_month = per_month * (SHOCK_NEW if shock else 1.0)
            n_new = int(per_month) + (1 if rng.random() < per_month % 1 else 0)
            book.extend(new_customer(seg, month) for _ in range(n_new))
            for c in book:
                if c["seg"] != seg or c["gone"] or c.get("joined") == month:
                    continue
                if c["paused"]:
                    c["paused"] = int(c["paused"]) - 1
                    continue
                p_churn, p_down = SHOCKS.get((seg, month), (churn, 0.0))
                if rng.random() < p_churn:
                    if rng.random() < 0.12:
                        c["paused"] = rng.randint(1, 3)   # comes back after a gap: reactivation
                    else:
                        c["gone"] = True
                    continue
                summer = seg == "Education" and month[5:] in EDU_SUMMER
                if rng.random() < max(p_down, 0.08 if summer else con_p):
                    c["mrr"] = float(round(float(c["mrr"]) * rng.uniform(0.55, 0.85), -1))
                elif rng.random() < exp_p:
                    c["mrr"] = float(round(float(c["mrr"]) * (1 + rng.uniform(*exp_size)), -1))
        for c in book:
            if c["gone"] or c["paused"]:
                continue
            total = float(c["mrr"])
            if rng.random() < 0.04 and total > 1_000:   # an add-on exported as its own line
                addon = float(round(total * 0.15, -1))
                rows.append([str(c["id"]), str(c["name"]), str(c["seg"]), f"{month}-01", f"{addon:.2f}"])
                total -= addon
            rows.append([str(c["id"]), str(c["name"]), str(c["seg"]), f"{month}-01", f"{total:.2f}"])

    OUT.parent.mkdir(parents=True, exist_ok=True)
    rows.sort(key=lambda r: (r[3], r[0]))
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(HEADER)
        w.writerows(rows)
    print(f"wrote {len(rows)} rows to {OUT}")


if __name__ == "__main__":
    main()
