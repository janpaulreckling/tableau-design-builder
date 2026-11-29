"""Build the real-data ops_sla example from the UCI incident event log (CC BY 4.0).

    .venv/bin/python scripts/make_incident_sample.py <path/to/incident_event_log.csv>

Source: UCI Machine Learning Repository #498, "Incident management process enriched event log" (Amako et al.),
https://archive.ics.uci.edu/dataset/498, licence CC BY 4.0. The raw file is not committed; this script reduces it.

Rules (deterministic):
- The log has one row per event; an incident keeps its LAST event (highest sys_mod_count, then the latest
  sys_updated_at), which carries the final state, resolved_at and made_sla.
- Dates in the source are day-first (29/2/2016 01:16). They are converted here, explicitly, to ISO
  timestamps; the app itself never guesses day-first dates.
- '?' means missing in the source and becomes blank. priority '3 - Moderate' becomes 'moderate'.
- The extract keeps every incident opened in the first week of March 2016 (Mar 1-7), a complete slice rather than a
  random sample. made_sla is the incident's final flag: about 6.5% of EVENT rows are false, but 36.6% of incidents end
  with made_sla = false (the first event of almost every incident still says true), so compare at incident level.
"""

from __future__ import annotations

import csv
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "examples" / "ops_sla_uci" / "input" / "support_tickets.csv"  # the file name the ops_sla workbook reads
FIRST, LAST = "2016-03-01", "2016-03-07"
COLUMNS = ["ticket_id", "created_at", "resolved_at", "priority", "category", "agent", "made_sla"]


def _ts(raw: str) -> str:
    raw = raw.strip()
    if not raw or raw == "?":
        return ""
    return datetime.strptime(raw, "%d/%m/%Y %H:%M").strftime("%Y-%m-%d %H:%M")


def _clean(raw: str) -> str:
    return "" if raw.strip() == "?" else raw.strip()


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    last: dict[str, tuple[tuple[int, str], dict[str, str]]] = {}
    with Path(argv[0]).open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            key = (int(r["sys_mod_count"] or 0), _ts(r["sys_updated_at"]))
            if r["number"] not in last or key >= last[r["number"]][0]:
                last[r["number"]] = (key, r)
    rows = []
    for number in sorted(last):
        r = last[number][1]
        created = _ts(r["opened_at"])
        if not FIRST <= created[:10] <= LAST:
            continue
        rows.append([number, created, _ts(r["resolved_at"]),
                     _clean(r["priority"]).split(" - ")[-1].lower(), _clean(r["category"]),
                     _clean(r["assignment_group"]), r["made_sla"].strip().lower()])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(COLUMNS)
        w.writerows(rows)
    print(f"{len(rows)} incidents opened {FIRST}..{LAST} -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
