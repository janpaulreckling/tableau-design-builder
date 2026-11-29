"""Generate the synthetic CRM sample: examples/sales_pipeline/input/pipeline_opps.csv (seeded, reproducible).

One row per opportunity as a CRM export on 2026-11-27: deals created since Jan 2025 in three segments, worked by
eight reps through the usual funnel (Prospecting -> Negotiation -> Closed Won / Closed Lost). Win rates sit near
35% until a competitor enters the Mid-Market (and SMB) in September 2026, which drags the win rate and bookings of
the last 90 days below the 90 days before, although Enterprise wins more often. Large Enterprise deals slip: about a
third of those due since August are still open after their expected close date, so Past due is the third-largest
close-month column and one of the ten largest deals has slipped. Most rows carry the CRM's probability; some
leave it blank (the stage default applies), and one deal ID is exported twice (the later row wins).

    .venv/bin/python scripts/make_pipeline_sample.py
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 20261129
OUT = Path(__file__).resolve().parent.parent / "examples" / "sales_pipeline" / "input" / "pipeline_opps.csv"
AS_OF = date(2026, 11, 27)
START = date(2025, 1, 6)
HEADER = ["opportunity_id", "opportunity_name", "account_name", "owner", "segment", "stage", "amount",
          "probability", "close_date", "created_date"]
# segment -> (deals per week, amount range, base win rate, sales cycle days range)
SEGMENTS = {
    "Enterprise": (1.2, (60_000, 420_000), 0.30, (70, 160)),
    "Mid-Market": (3.0, (15_000, 80_000), 0.38, (40, 100)),
    "SMB":        (4.5, (2_000, 14_000), 0.34, (14, 50)),
}
OWNERS = {"Enterprise": ["Dana Whitfield", "Marcus Lee"],
          "Mid-Market": ["Priya Raman", "Tom Becker", "Sofia Alvarez"],
          "SMB": ["Kevin O'Neill", "Aisha Grant", "Lena Brooks"]}
OPEN_STAGES = [("Prospecting", 10), ("Qualification", 20), ("Needs Analysis", 30), ("Proposal", 60),
               ("Negotiation", 80)]
WORDS_A = ["Blue", "North", "Bright", "Iron", "Clear", "Summit", "Harbor", "Cedar", "Atlas", "Silver", "Pioneer",
           "Granite", "Maple", "Vertex", "Copper", "Lumen", "Orbit", "Prairie", "Quarry", "Signal", "Beacon", "Falcon"]
WORDS_B = ["Labs", "Systems", "Health", "Logistics", "Foods", "Partners", "Analytics", "Works", "Retail", "Energy",
           "Studios", "Robotics", "Capital", "Clinic", "Freight", "Media", "Supply", "Bank", "Group", "Mobility"]
DEALS = ["Platform rollout", "Expansion", "New logo", "Renewal upsell", "Analytics add-on", "Multi-year deal",
         "Pilot", "Seat expansion"]
COMPETITOR_FROM = date(2026, 9, 1)   # Mid-Market win rate drops for deals closing after this


def main() -> None:
    rnd = random.Random(SEED)
    accounts = sorted({f"{rnd.choice(WORDS_A)} {rnd.choice(WORDS_B)}" for _ in range(400)})
    rows: list[list[str]] = []
    n = 0
    day = START
    while day <= AS_OF:
        for seg, (per_week, (lo, hi), win, (c_lo, c_hi)) in SEGMENTS.items():
            for _ in range(int(per_week) + (rnd.random() < per_week % 1)):
                n += 1
                created = min(day + timedelta(days=rnd.randint(0, 6)), AS_OF)
                if created > AS_OF:
                    continue
                amount = round(rnd.uniform(lo, hi) / 500) * 500 if seg != "SMB" else round(rnd.uniform(lo, hi) / 50) * 50
                if seg == "Enterprise" and rnd.random() < 0.08:
                    amount = round(amount * 2.2 / 1000) * 1000
                close = created + timedelta(days=rnd.randint(c_lo, c_hi))
                acct = rnd.choice(accounts)
                name = f"{acct} - {rnd.choice(DEALS)}"
                owner = rnd.choice(OWNERS[seg])
                p_win = win
                if seg == "Mid-Market" and close >= COMPETITOR_FROM:
                    p_win = 0.12
                if seg == "SMB" and close >= COMPETITOR_FROM:
                    p_win = 0.28
                if seg == "Enterprise" and close >= COMPETITOR_FROM:
                    p_win = 0.55
                if close < AS_OF:
                    slip = 0.35 if seg == "Enterprise" else 0.07
                    if rnd.random() < slip and close > AS_OF - timedelta(days=110):  # slipped: still open
                        stage, prob = rnd.choice(OPEN_STAGES[2:])
                        close_s = close.isoformat()
                    else:
                        won = rnd.random() < p_win
                        stage, prob = ("Closed Won", 100) if won else ("Closed Lost", 0)
                        close_s = close.isoformat()
                else:
                    progress = (AS_OF - created).days / max((close - created).days, 1)
                    idx = min(int(progress * len(OPEN_STAGES) + rnd.random()), len(OPEN_STAGES) - 1)
                    stage, prob = OPEN_STAGES[idx]
                    close_s = close.isoformat()
                prob_s = "" if rnd.random() < 0.1 else str(prob)
                rows.append([f"OPP-{n:05d}", name, acct, owner, seg, stage, f"{amount:.2f}", prob_s, close_s,
                             created.isoformat()])
        day += timedelta(days=7)
    # one deal exported twice: the first copy an older snapshot (still Proposal), the later row the current one
    dup = next(r for r in rows if r[5] == "Negotiation" and r[4] == "Enterprise")
    old = dup.copy()
    old[5], old[7] = "Proposal", "60"
    rows.insert(rows.index(dup), old)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(HEADER)
        w.writerows(rows)
    print(f"wrote {OUT} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
