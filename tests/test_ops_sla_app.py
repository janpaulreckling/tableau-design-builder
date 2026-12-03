"""ops_sla end to end through the desktop app's API (headless): a ticket export with its own headers and US
timestamps is matched, mapped, reconciled on the ticket count and written as a validated workbook."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from helpers import build_dir
from tdb import twb_validate
from tdb.app.api import Api

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "ops_sla" / "input" / "support_tickets.csv"
RENAME = {"ticket_id": "Case ID", "created_at": "Opened", "resolved_at": "Closed", "priority": "Priority",
          "category": "Queue", "agent": "Owner", "sla_hours": "SLA Hours"}


def _us(ts: str) -> str:
    if not ts:
        return ts
    y, m, d = ts[:10].split("-")
    return f"{int(m)}/{int(d)}/{y}{ts[10:]}"


def _export(tmp: Path) -> Path:
    """The sample as a helpdesk would export it: other headers, US dates."""
    rows = list(csv.DictReader(SAMPLE.open(encoding="utf-8")))
    dest = tmp / "in" / "cases.csv"
    dest.parent.mkdir()
    with dest.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([RENAME[c] for c in rows[0]])
        for r in rows:
            w.writerow([_us(v) if c in ("created_at", "resolved_at") else v for c, v in r.items()])
    return dest


def _form(out: Path, control: float | None) -> dict[str, Any]:
    return {"audience": "Support lead", "decision": "Where are we breaching SLA?", "control_total": control,
            "out_dir": str(out), "template": None}


def test_helpdesk_export_routes_to_ops_sla_and_reconciles_on_ticket_count(tmp_path: Path) -> None:
    src = _export(tmp_path)
    api = Api()
    info = api.inspect(str(src))
    assert info["ok"] and info["template"]["name"] == "ops_sla" and info["rows"] == 750
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    assert roles == {"id": "Case ID", "date": "Opened", "resolved": "Closed", "priority": "Priority",
                     "category": "Queue", "agent": "Owner", "sla_hours": "SLA Hours"}

    out = tmp_path / "out"
    ok = api.build(str(src), roles, _form(out, 750))
    assert ok["ok"], ok
    assert ok["reconciliation"]["status"] == "verified"
    assert ok["validation"]["ok"] and twb_validate.validate(build_dir(out) / "ops_sla.twb", csv_dir=build_dir(out))["ok"]
    kpis = {k["label"]: k for k in ok["kpis"]}
    assert kpis["Tickets"]["value"] == "750" and kpis["SLA breach rate"]["value"] == "13.2%"
    assert kpis["SLA breach rate"]["delta"] == "▲ +3.2 pp vs 10% ceiling · unfavorable"
    copy = list(csv.DictReader((build_dir(out) / "support_tickets.csv").open(encoding="utf-8")))
    assert copy[0]["created_at"] == "2026-01-01 07:25"  # US input, ISO in the workbook's copy

    assert api.build(str(src), roles, _form(tmp_path / "o2", None))["reconciliation"]["status"] == "not_reconciled"
    assert api.build(str(src), roles, _form(tmp_path / "o3", 749))["reconciliation"]["status"] == "failed"
