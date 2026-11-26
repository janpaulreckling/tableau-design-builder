"""ops_sla, data side: SLA rules, timestamps, derived CSV columns, app KPIs, reconciliation, column mapping."""

from __future__ import annotations

import csv
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from tdb import data as D
from tdb import derive, paths, sla
from tdb.app import api as A
from tdb.app.api import Api

CONTRACT = paths.ROOT / "datasets" / "support_tickets.yaml"
SAMPLE = paths.ROOT / "examples" / "ops_sla" / "input" / "support_tickets.csv"
CFG: dict[str, Any] = yaml.safe_load(CONTRACT.read_text())
ROLES: dict[str, str] = CFG["roles"]
OPS_COLUMNS = ["ticket_id", "created_at", "resolved_at", "priority", "category", "agent", "sla_hours",
               "created_date", "resolution_hours", "sla_target_hours", "sla_status", "is_open", "is_met",
               "is_breached"]


def _rows() -> list[dict[str, str]]:
    with SAMPLE.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _one(created: str, resolved: str, priority: str = "normal", own: str = "",
         as_of: str = "2026-06-30 12:00") -> sla.Ticket:
    return sla.classify(created, resolved, own, priority, CFG, sla.parse_ts(as_of))


# --- timestamps ---------------------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("2026-03-31", datetime(2026, 3, 31)),
    ("2026-03-31 14:05", datetime(2026, 3, 31, 14, 5)),
    ("2026-03-31 14:05:00", datetime(2026, 3, 31, 14, 5)),
    ("2026-03-31T14:05:00", datetime(2026, 3, 31, 14, 5)),
    ("3/31/2026", datetime(2026, 3, 31)),
    ("3/31/2026 14:05", datetime(2026, 3, 31, 14, 5)),
    ("  2026-03-31 14:05  ", datetime(2026, 3, 31, 14, 5)),
])
def test_every_timestamp_format_of_the_interface_parses(raw: str, expected: datetime) -> None:
    assert sla.parse_ts(raw) == expected


@pytest.mark.parametrize("raw", ["", "  ", None, "soon", "31.03.2026", "2026-13-01"])
def test_blank_or_unreadable_timestamp_is_none(raw: str | None) -> None:
    assert sla.parse_ts(raw) is None


def test_as_of_is_the_latest_timestamp_of_either_column() -> None:
    assert sla.as_of_time(["2026-01-05", "3/9/2026 08:00"], ["2026-01-06", ""]) == datetime(2026, 3, 9, 8)
    assert sla.as_of_time(["", None], [""]) is None


# --- target fallback chain ----------------------------------------------------------------------

def test_target_chain_own_then_priority_then_default() -> None:
    table = CFG["sla_hours_by_priority"]
    assert sla.target_hours("12", "urgent", table, 24) == 12      # own value wins
    assert sla.target_hours("", "Urgent", table, 24) == 4         # priority table, case-insensitive
    assert sla.target_hours(None, " HIGH ", table, 24) == 8
    assert sla.target_hours("", "mystery", table, 24) == 24       # default
    assert sla.target_hours("", "", table, 30) == 30
    assert sla.target_hours("0", "low", table, 24) == 72          # a zero/garbage own value is ignored
    assert sla.target_hours("abc", "low", table, 24) == 72


# --- status rules -------------------------------------------------------------------------------

def test_resolved_within_target_is_met() -> None:
    t = _one("2026-03-01 09:00", "2026-03-01 13:00", "urgent")  # exactly 4 h, target 4
    assert (t.status, t.resolution_hours, t.target, t.is_open) == (sla.MET, 4.0, 4.0, False)


def test_resolved_after_target_is_breached() -> None:
    t = _one("2026-03-01 09:00", "2026-03-01 13:30", "urgent")
    assert (t.status, t.resolution_hours, t.is_open) == (sla.BREACHED, 4.5, False)


def test_open_and_overdue_as_of_is_breached() -> None:
    t = _one("2026-06-29 09:00", "", "high", as_of="2026-06-30 12:00")  # 27 h old, target 8
    assert (t.status, t.resolution_hours, t.is_open) == (sla.BREACHED, None, True)


def test_open_within_target_stays_open_and_uncounted() -> None:
    t = _one("2026-06-30 10:00", "", "high", as_of="2026-06-30 12:00")  # 2 h old, target 8
    assert (t.status, t.is_open) == (sla.OPEN, True)


def test_own_sla_hours_overrides_the_priority_table() -> None:
    assert _one("2026-03-01 09:00", "2026-03-01 19:00", "urgent", own="12").status == sla.MET
    assert _one("2026-03-01 09:00", "2026-03-01 19:00", "urgent").status == sla.BREACHED


def test_resolution_hours_are_rounded_to_two_decimals() -> None:
    assert _one("2026-03-01 09:00:00", "2026-03-01 09:20:00", "normal").resolution_hours == 0.33


def test_unparseable_timestamps_raise_instead_of_misclassifying() -> None:
    with pytest.raises(sla.TimestampError, match="resolved_at 'done'"):
        _one("2026-03-01 09:00", "done")                       # not open, not silently Breached
    with pytest.raises(sla.TimestampError, match="created_at 'yesterday'"):
        _one("yesterday", "2026-03-01 09:00")                  # not silently Open with is_open=0
    with pytest.raises(sla.TimestampError, match="created_at ''"):
        _one("", "")


@pytest.mark.parametrize("raw", ["2026-03-31", "2026-03-31 14:05", "2026-03-31 14:05:00",
                                 "2026-03-31T14:05:00", "3/31/2026", "3/31/2026 14:05"])
def test_all_six_formats_classify_end_to_end(raw: str) -> None:
    open_t = _one(raw, "", "low", as_of="2026-04-30 00:00")
    assert open_t.is_open and open_t.status == sla.BREACHED and open_t.created == sla.parse_ts(raw)
    done = _one(raw, raw, "low")
    assert not done.is_open and done.status == sla.MET and done.resolution_hours == 0.0


def test_enrich_fails_loudly_on_a_bad_timestamp(tmp_path: Path) -> None:
    src = tmp_path / "in.csv"
    src.write_text("ticket_id,created_at,resolved_at\nA,2026-03-01 09:00,soon\n")
    with pytest.raises(sla.TimestampError):
        derive.enrich(src, tmp_path / "out.csv", "ops", CFG)


def test_numbers_in_the_csv_copy_are_plain_decimals(tmp_path: Path) -> None:
    assert derive._fmt_num(4.0) == "4" and derive._fmt_num(12345.678) == "12345.68"
    assert derive._fmt_num(1234567.0) == "1234567" and derive._fmt_num(0.333) == "0.33"
    assert derive._fmt_num(2.5) == "2.5"
    src = tmp_path / "in.csv"
    src.write_text("ticket_id,created_at,resolved_at,sla_hours\nA,2026-01-01,2026-03-01,5000000\n")
    derive.enrich(src, tmp_path / "out.csv", "ops", CFG)
    row = next(csv.DictReader((tmp_path / "out.csv").open(newline="", encoding="utf-8")))
    assert row["sla_target_hours"] == "5000000" and "e" not in row["resolution_hours"]


# --- sample -------------------------------------------------------------------------------------

def test_sample_is_shaped_as_specified() -> None:
    rows = _rows()
    assert 600 <= len(rows) <= 900
    assert list(rows[0]) == OPS_COLUMNS[:7]
    assert {r["created_at"][:7] for r in rows} == {f"2026-{m:02d}" for m in range(1, 13)}
    assert {r["priority"] for r in rows} == {"urgent", "high", "normal", "low"}
    assert 5 <= len({r["category"] for r in rows}) <= 6 and 6 <= len({r["agent"] for r in rows}) <= 8
    open_share = sum(1 for r in rows if not r["resolved_at"]) / len(rows)
    assert 0.05 <= open_share <= 0.11
    own = [r for r in rows if r["sla_hours"]]
    assert 0 < len(own) < len(rows) * 0.2


def test_sample_generator_is_deterministic(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("make_sla_sample", paths.ROOT / "scripts" / "make_sla_sample.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.make() == _rows()


def test_breach_rate_varies_so_the_accent_carries_information() -> None:
    rows = _rows()
    tickets = sla.classify_rows(rows, ROLES, CFG)
    ceiling = CFG["max_breach_pct"]
    by_cat: dict[str, list[str]] = {}
    by_month: dict[str, list[str]] = {}
    for r, t in zip(rows, tickets, strict=True):
        by_cat.setdefault(r["category"], []).append(t.status)
        by_month.setdefault(r["created_at"][:7], []).append(t.status)

    def pct(statuses: list[str]) -> float:
        met, br = statuses.count(sla.MET), statuses.count(sla.BREACHED)
        return br / (met + br)  # breach rate

    cats = {k: pct(v) for k, v in by_cat.items()}
    months = {k: pct(v) for k, v in by_month.items()}
    assert 1 <= sum(v > ceiling + 0.05 for v in cats.values()) <= 2 and any(v <= ceiling for v in cats.values())
    assert any(v > ceiling for v in months.values()) and any(v <= ceiling for v in months.values())


# --- metrics vs a hand recount ------------------------------------------------------------------

def _hand_recount() -> dict[str, float]:
    rows = _rows()
    fmts = ("%Y-%m-%d %H:%M",)
    stamps = [datetime.strptime(r[c], fmts[0]) for r in rows for c in ("created_at", "resolved_at") if r[c]]
    as_of = max(stamps)
    table = CFG["sla_hours_by_priority"]
    met = breached = open_n = 0
    hours: list[float] = []
    for r in rows:
        created = datetime.strptime(r["created_at"], fmts[0])
        target = float(r["sla_hours"]) if r["sla_hours"] else table[r["priority"]]
        if r["resolved_at"]:
            h = (datetime.strptime(r["resolved_at"], fmts[0]) - created).total_seconds() / 3600
            hours.append(round(h, 2))
            met, breached = (met + 1, breached) if h <= target else (met, breached + 1)
        else:
            open_n += 1
            if (as_of - created).total_seconds() / 3600 > target:
                breached += 1
    return {"tickets": len(rows), "median_hours": round(statistics.median(hours), 2),
            "open_backlog": open_n, "sla_breach_pct": round(breached / (met + breached), 4)}


def test_compute_metrics_matches_a_hand_recount_on_the_sample() -> None:
    assert sla.compute_metrics(_rows(), ROLES, CFG) == _hand_recount()


def test_metrics_omit_what_cannot_be_computed() -> None:
    rows = [{"ticket_id": "1", "created_at": "2026-03-01 09:00", "resolved_at": "", "priority": "low",
             "category": "", "agent": "", "sla_hours": ""}]
    m = sla.compute_metrics(rows, ROLES, CFG)
    assert m["median_hours"] is None and m["sla_breach_pct"] is None and m["open_backlog"] == 1.0


def test_app_kpis_come_from_the_contract_and_use_hours_formatting() -> None:
    vd = D.load(CONTRACT)
    want = _hand_recount()
    assert list(vd.metrics) == ["tickets", "median_hours", "open_backlog", "sla_breach_pct"]
    assert {k: m.value for k, m in vd.metrics.items()} == want
    assert vd.metrics["median_hours"].unit == "hours"
    assert D.fmt(vd.metrics["median_hours"]) == f"{want['median_hours']:.1f} h"
    assert D.fmt_value(18.5, "hours") == "18.5 h" and D.fmt_value(4.0, "hours") == "4 h"
    assert D.fmt(vd.metrics["tickets"]) == f"{int(want['tickets']):,}"
    assert vd.metrics["sla_breach_pct"].period == "vs 10% ceiling"
    assert D.fmt_delta(vd.metrics["sla_breach_pct"]).endswith("vs 10% ceiling")
    assert vd.periods == 12
    assert vd.dimensions["priority"] == ["high", "low", "normal", "urgent"]
    assert len(vd.dimensions["category"]) >= 5 and len(vd.dimensions["agent"]) >= 6


# --- enrich -------------------------------------------------------------------------------------

def test_derived_columns_are_exactly_columns_7_to_13() -> None:
    assert derive.derived_columns("ops") == OPS_COLUMNS[7:]


def test_enrich_writes_the_interface_column_order_and_values(tmp_path: Path) -> None:
    dest = tmp_path / "support_tickets.csv"
    assert derive.enrich(SAMPLE, dest, "ops", CFG) == OPS_COLUMNS[7:]
    with dest.open(newline="", encoding="utf-8") as fh:
        out = list(csv.DictReader(fh))
    assert list(out[0]) == OPS_COLUMNS
    src = _rows()
    assert len(out) == len(src)
    for s, o in zip(src, out, strict=True):
        assert [o[c] for c in OPS_COLUMNS[:7]] == [s[c] for c in OPS_COLUMNS[:7]]  # raw columns untouched
        assert o["created_date"] == s["created_at"][:10]
        assert o["is_open"] == ("0" if s["resolved_at"] else "1")
        assert (o["resolution_hours"] == "") == (o["is_open"] == "1")
        assert int(o["is_met"]) == (o["sla_status"] == "Met")
        assert int(o["is_breached"]) == (o["sla_status"] == "Breached")
        assert o["sla_status"] in {"Met", "Breached", "Open"}
    # the workbook's aggregates equal the app's KPIs
    assert sum(int(o["is_open"]) for o in out) == _hand_recount()["open_backlog"]
    met, br = sum(int(o["is_met"]) for o in out), sum(int(o["is_breached"]) for o in out)
    assert round(br / (met + br), 4) == _hand_recount()["sla_breach_pct"]
    hrs = [float(o["resolution_hours"]) for o in out if o["resolution_hours"]]
    assert round(statistics.median(hrs), 2) == _hand_recount()["median_hours"]
    assert {o["sla_target_hours"] for o in out} <= {"4", "8", "24", "72", "2", "12", "48"}


def test_enrich_keeps_blank_optional_columns_blank(tmp_path: Path) -> None:
    src = tmp_path / "in.csv"
    src.write_text("ticket_id,created_at,resolved_at\nA,3/31/2026 10:00,\nB,2026-03-31T10:00:00,2026-03-31T12:00:00\n")
    dest = tmp_path / "out.csv"
    derive.enrich(src, dest, "ops", CFG)
    out = list(csv.DictReader(dest.open(newline="", encoding="utf-8")))
    assert list(out[0]) == OPS_COLUMNS
    assert out[0]["priority"] == "" and out[0]["sla_hours"] == "" and out[0]["sla_target_hours"] == "24"
    assert out[0]["created_date"] == "2026-03-31" and out[0]["sla_status"] == "Open" and out[0]["is_open"] == "1"
    assert out[1]["resolution_hours"] == "2" and out[1]["sla_status"] == "Met"


# --- reconciliation by ticket count -------------------------------------------------------------

def _load_with_control(tmp_path: Path, control: float | None) -> D.VerifiedData:
    cfg = dict(CFG)
    cfg.update({"primary_source": str(SAMPLE.parent), "fallback_source": str(SAMPLE.parent), "control_total": control})
    p = tmp_path / "ds.yaml"
    p.write_text(yaml.safe_dump(cfg))
    return D.load(p)


def test_control_total_ties_to_the_ticket_count(tmp_path: Path) -> None:
    n = len(_rows())
    rec = _load_with_control(tmp_path, float(n)).reconciliation
    assert rec["status"] == "verified"
    assert rec["detail"] == [f"Ticket count ({n:,}) ties to the control total you entered."]


def test_wrong_control_total_fails_and_none_is_not_reconciled(tmp_path: Path) -> None:
    n = len(_rows())
    bad = _load_with_control(tmp_path, float(n + 5)).reconciliation
    assert bad["status"] == "failed" and f"Ticket count is {n:,}" in bad["detail"][0]
    assert "$" not in bad["detail"][0]
    assert _load_with_control(tmp_path, None).reconciliation["status"] == "not_reconciled"


def test_contract_hint_is_about_the_ticket_count() -> None:
    assert "number of tickets" in A._control_hint(CFG)


# --- app column mapping -------------------------------------------------------------------------

def test_timestamps_are_valid_dates_for_the_app_and_blank_resolved_is_allowed() -> None:
    assert {"created_at", "resolved_at"} <= A.DATES and A.NUMERIC["sla_hours"] == "number"
    for raw in ("2026-03-31", "2026-03-31 14:05", "2026-03-31 14:05:00", "2026-03-31T14:05:00",
                "3/31/2026", "3/31/2026 14:05"):
        assert A._iso_date(raw) == "2026-03-31"
    assert A._iso_date("") is None and A._iso_date("n/a") is None


def test_renamed_copy_keeps_time_of_day_in_ticket_timestamps(tmp_path: Path) -> None:
    src = tmp_path / "t.csv"
    src.write_text("Ticket,Opened At,Closed At\n1,3/31/2026 14:05,4/1/2026 09:30\n2,3/31/2026 15:00,\n")
    dest = tmp_path / "o.csv"
    A._write_renamed(src, dest, {"ticket_id": "Ticket", "created_at": "Opened At", "resolved_at": "Closed At"},
                     list(ROLES.values()))
    rows = list(csv.DictReader(dest.open(newline="", encoding="utf-8")))
    assert rows[0]["created_at"] == "3/31/2026 14:05" and rows[0]["resolved_at"] == "4/1/2026 09:30"
    assert rows[1]["resolved_at"] == "" and rows[1]["priority"] == ""


def test_sample_maps_every_role_exactly() -> None:
    header = list(_rows()[0])
    roles = A._propose(header, CFG, {"ticket_id", "created_at", "resolved_at"})
    assert {r["role"]: r["column"] for r in roles} == ROLES
    assert all(r["confidence"] == "exact" for r in roles)
    assert {r["role"] for r in roles if r["required"]} == {"id", "date", "resolved"}


def test_synonyms_map_a_foreign_ticket_export() -> None:
    header = ["Case ID", "Opened At", "Closed At", "Severity", "Queue", "Assignee", "SLA"]
    roles = A._propose(header, CFG, {"ticket_id", "created_at", "resolved_at"})
    assert {r["role"]: r["column"] for r in roles} == {
        "id": "Case ID", "date": "Opened At", "resolved": "Closed At", "priority": "Severity",
        "category": "Queue", "agent": "Assignee", "sla_hours": "SLA"}


def test_every_synonym_of_the_brief_is_registered() -> None:
    want = {"ticket_id": ["id", "ticket", "ticket_number", "case_id", "issue_id", "key"],
            "created_at": ["created", "created_date", "opened_at", "open_date", "submitted_at", "date"],
            "resolved_at": ["resolved", "closed_at", "closed_date", "resolved_date", "completed_at", "closed"],
            "priority": ["severity", "urgency"],
            "category": ["type", "issue_type", "queue", "topic", "complaint_type"],
            "agent": ["assignee", "owner", "assigned_to", "handler"],
            "sla_hours": ["sla", "sla_target", "target_hours"]}
    for col, names in want.items():
        known = set(A.SYNONYMS.get(col, [])) | set(A.KIND_SYNONYMS["ops"].get(col, []))
        assert set(names) <= known


def test_bad_timestamp_is_reported_in_plain_english(tmp_path: Path) -> None:
    f = tmp_path / "t.csv"
    f.write_text("ticket_id,created_at,resolved_at\n1,2026-03-01 10:00,\n2,yesterday,\n")
    with pytest.raises(A._UserError, match="date such as 2026-03-31"):
        A._check_types(f, {"created_at": "created_at", "resolved_at": "resolved_at"}, CFG)


def test_text_in_sla_hours_is_rejected(tmp_path: Path) -> None:
    f = tmp_path / "t.csv"
    f.write_text("ticket_id,created_at,resolved_at,sla_hours\n1,2026-03-01 10:00,,fast\n")
    with pytest.raises(A._UserError, match="needs a number"):
        A._check_types(f, {"sla_hours": "sla_hours", "created_at": "created_at"}, CFG)


@pytest.mark.xfail(reason="manifest entry added at merge", strict=False)
def test_app_routes_the_sample_to_ops_sla() -> None:
    info = Api().inspect(str(SAMPLE))
    assert info["ok"] and info["template"]["name"] == "ops_sla" and info["no_fit_reason"] is None
    assert {r["role"]: r["column"] for r in info["roles"]} == ROLES


# --- the new synonyms must not change how the other templates read their files -------------------

def test_new_synonyms_leave_existing_template_mappings_unchanged() -> None:
    """Headers that look like ticket columns (type, id, date, key, ...) sit next to each template's own
    columns, and the template's own columns are dropped one at a time. The mapping must equal the one the
    synonym table of the previous commit (bbbd10b) gave, for sales, variance and cash."""
    import subprocess

    old_src = subprocess.run(["git", "show", "bbbd10b:src/tdb/app/api.py"], capture_output=True, text=True,
                             cwd=paths.ROOT, check=False).stdout
    if "SYNONYMS: dict" not in old_src:
        pytest.skip("git history not available")
    i = old_src.index("SYNONYMS: dict")
    ns: dict[str, Any] = {}
    exec("from __future__ import annotations\n" + old_src[i:old_src.index("\n}\n", i) + 3], ns)  # noqa: S102
    old_table: dict[str, list[str]] = ns["SYNONYMS"]
    extras = ["type", "id", "date", "key", "queue", "topic", "priority", "owner", "closed", "created"]
    existing = [n for n in A.TL.load_manifest() if n != "ops_sla"]
    assert existing
    saved = A.SYNONYMS
    try:
        for name in existing:
            contract = A._contract(name)
            required = A._required_columns(name)
            cols = list(contract["roles"].values())
            for drop in [None, *cols]:
                header = [c for c in cols if c != drop] + extras
                A.SYNONYMS = saved
                new = {r["role"]: r["column"] for r in A._propose(header, contract, required)}
                A.SYNONYMS = old_table
                old = {r["role"]: r["column"] for r in A._propose(header, contract, required)}
                assert new == old, (name, drop)
    finally:
        A.SYNONYMS = saved
