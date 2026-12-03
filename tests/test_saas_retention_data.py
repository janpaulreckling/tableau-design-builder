"""saas_retention data side: MRR movements (New, Reactivation, Expansion, Contraction, Churn), the added churn rows,
NRR/GRR as ratios of sums, logo churn, short files, the customer-month CSV interface and the app's KPI cards."""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest
import yaml

from tdb import data as D
from tdb import derive, paths, pnl, saas

ROOT = paths.ROOT
CONTRACT = ROOT / "datasets" / "mrr_by_customer.yaml"
CFG: dict[str, Any] = yaml.safe_load(CONTRACT.read_text())
ROLES = CFG["roles"]
SAMPLE = ROOT / "examples" / "saas_retention" / "input" / "mrr_by_customer.csv"


def _rows() -> list[dict[str, str]]:
    return list(csv.DictReader(SAMPLE.open(encoding="utf-8")))


def _r(cid: str, month: str, mrr: float | str, seg: str = "SMB", name: str = "") -> dict[str, str]:
    return {"customer_id": cid, "customer_name": name or f"Name {cid}", "segment": seg, "month": f"{month}-15",
            "mrr": mrr if isinstance(mrr, str) else f"{mrr:.2f}"}


def _moves(book: saas.Book, cid: str) -> list[tuple[str, float, str]]:
    return [(r.month, r.mrr, r.movement) for r in book.rows if r.customer_id == cid]


def test_sample_story_two_negative_months_and_two_segments_below_full_retention() -> None:
    m = saas.compute_metrics(_rows(), ROLES, CFG)
    b = m["book"]
    assert b.months[0] == "2024-11" and b.latest == "2026-10" and len(b.months) == 24
    assert b.base == "2025-10" and b.full_window and b.window_label == "Nov 25 - Oct 26"
    assert [mo for mo in b.window if b.net_new(mo) < 0] == ["2026-03", "2026-07"]
    below = [s for s in sorted({r.segment for r in b.rows}) if (b.retention(s)[0] or 0) < 1]
    assert below == ["Education", "SMB"]
    assert 1.0 < m["nrr"] < 1.1 and 0.8 < m["grr"] < m["nrr"]
    assert m["ending_mrr"] == 2_571_700 and m["ending_mrr_prior"] == 2_521_280
    assert m["net_new_mrr"] == pytest.approx(m["ending_mrr"] - m["ending_mrr_prior"])
    moves = b.movement_totals()
    assert all(moves[k] > 0 for k in (saas.NEW, saas.REACTIVATION, saas.EXPANSION))
    assert moves[saas.CONTRACTION] < 0 and moves[saas.CHURN] < 0
    assert round(sum(moves.values()), 2) == pytest.approx(b.mrr(b.latest) - b.mrr(b.base))
    assert b.warnings == []


def test_movements_churn_rows_reactivation_duplicates_and_gaps() -> None:
    rows = [
        _r("A", "2026-01", 100), _r("A", "2026-02", 150), _r("A", "2026-03", 120),        # start, expand, contract
        _r("B", "2026-01", 200), _r("B", "2026-03", 200),                                   # churn, then reactivation
        _r("C", "2026-02", 60), _r("C", "2026-02", 40), _r("C", "2026-03", 100),           # new; two lines summed; flat
    ]
    b = saas.classify(rows, ROLES, CFG)
    assert b.months == ["2026-01", "2026-02", "2026-03"]
    assert _moves(b, "A") == [("2026-01", 100, "Start"), ("2026-02", 150, "Expansion"), ("2026-03", 120, "Contraction")]
    assert _moves(b, "B") == [("2026-01", 200, "Start"), ("2026-02", 0, "Churn"), ("2026-03", 200, "Reactivation")]
    assert _moves(b, "C") == [("2026-02", 100, "New"), ("2026-03", 100, "Flat")]
    churn_row = next(r for r in b.rows if r.customer_id == "B" and r.month == "2026-02")
    assert churn_row.row_type == saas.CHURN_ROW and churn_row.net_new == -200
    assert b.net_new("2026-02") == pytest.approx(b.mrr("2026-02") - b.mrr("2026-01")) == -50
    assert b.movement_totals() == {"New": 100, "Reactivation": 200, "Expansion": 50, "Contraction": -30, "Churn": -200}


def test_nrr_grr_short_file_and_segment_from_the_latest_row() -> None:
    rows = [_r("A", "2026-01", 100, "SMB"), _r("A", "2026-02", 100, "SMB"),
            _r("A", "2026-03", 180, "Mid-Market"),                                  # moved up a segment, expanded
            _r("B", "2026-01", 100, "SMB"), _r("B", "2026-02", 100, "SMB"), _r("B", "2026-03", 60, "SMB"),
            _r("C", "2026-01", 50, "SMB"),                                          # churned in Feb
            _r("D", "2026-03", 500, "SMB")]                                         # new: not in the cohort
    b = saas.classify(rows, ROLES, CFG)
    assert b.base == "2026-01" and b.window == ["2026-02", "2026-03"] and not b.full_window
    assert b.nrr_note == "2 months only, Jan 26 cohort"
    assert b.warnings == ["The file covers 3 months, so retention is measured over 2 months (from Jan 26), not 12."]
    nrr, grr = b.retention()
    assert nrr == pytest.approx((180 + 60) / 250) and grr == pytest.approx((100 + 60) / 250)
    assert {r.segment for r in b.rows if r.customer_id == "A"} == {"Mid-Market"}
    smb_nrr, smb_grr = b.retention("SMB")
    assert smb_nrr == pytest.approx(60 / 150) and smb_grr == pytest.approx(60 / 150)
    assert b.lost() == {"B": 40, "C": 50} and b.lost_ranks() == {"C": 1, "B": 2}
    assert b.churned_now() == {"C"}


def test_twelve_month_window_and_logo_churn() -> None:
    months = [pnl.shift("2025-01", i) for i in range(15)]  # Jan 25 - Mar 26
    rows = [_r(f"K{i}", mo, 100) for i in range(10) for mo in months]
    rows = [r for r in rows if not (r["customer_id"] in {"K0", "K1"} and r["month"] >= "2026-03")]  # two churn in Mar 26
    m = saas.compute_metrics(rows, ROLES, CFG)
    b = m["book"]
    assert b.base == "2025-03" and b.full_window and b.window_label == "Apr 25 - Mar 26"
    assert (m["logo_churn"], m["churned"], m["paying_before"]) == (pytest.approx(0.2), 2, 10)
    assert m["nrr"] == pytest.approx(0.8) and m["grr"] == pytest.approx(0.8)


def test_bad_rows_are_left_out_and_named_and_one_month_has_no_movement_metrics() -> None:
    rows = [_r("A", "2026-01", 100), _r("", "2026-01", 50), {**_r("B", "2026-01", 70), "month": "n/a"},
            _r("C", "2026-01", -20)]
    m = saas.compute_metrics(rows, ROLES, CFG)
    assert m["ending_mrr"] == 100 and m["net_new_mrr"] is None and m["nrr"] is None and m["logo_churn"] is None
    assert m["book"].warnings == ["1 rows have no customer ID and were left out.",
                                  "1 rows have no readable month and were left out.",
                                  "1 rows have a negative MRR and were counted as 0 (credits are not MRR)."]


def test_enrich_writes_the_customer_month_table_the_workbook_aggregates(tmp_path: Path) -> None:
    out = tmp_path / "mrr_by_customer.csv"
    assert derive.enrich(SAMPLE, out, "subscriptions", CFG) == derive.SAAS_DERIVED
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert list(rows[0]) == [ROLES[r] for r in derive.SAAS_RAW_ROLES] + derive.SAAS_DERIVED
    m = saas.compute_metrics(_rows(), ROLES, CFG)
    b = m["book"]
    by_month: dict[str, float] = defaultdict(float)
    net: dict[str, float] = defaultdict(float)
    for r in rows:
        assert r["month"].endswith("-01")
        by_month[r["month"][:7]] += float(r["mrr"])
        net[r["month"][:7]] += float(r["net_new_mrr"])
        parts = sum(float(r[c]) for c in ("new_mrr", "reactivation_mrr", "expansion_mrr", "contraction_mrr",
                                          "churn_mrr"))
        assert parts == pytest.approx(float(r["net_new_mrr"])) or r["movement"] in ("Start", "Flat")
    assert round(by_month["2026-10"], 2) == m["ending_mrr"]
    assert [mo for mo in b.window if net[mo] < 0] == ["2026-03", "2026-07"]

    def s(col: str) -> float:
        return sum(float(r[col]) for r in rows)

    assert s("nrr_end") / s("nrr_base") == pytest.approx(m["nrr"])
    assert s("grr_end") / s("nrr_base") == pytest.approx(m["grr"])
    assert s("logo_churned") / s("logo_start") == pytest.approx(m["logo_churn"])
    churn_rows = [r for r in rows if r["row_type"] == "churn"]
    assert churn_rows and all(float(r["mrr"]) == 0 and r["movement"] == "Churn" for r in churn_rows)
    assert all(float(r["mrr"]) > 0 for r in rows if r["row_type"] == "source")
    top = {r["customer_id"]: r["lost_kind"] for r in rows if r["lost_tier"] == "Top 10"}
    assert len(top) == 10 and set(top.values()) <= {"Churned", "Contracted"}
    assert {r["window_label"] for r in rows} == {"Nov 25 - Oct 26"}
    assert {r["month"][:7] for r in rows if r["months_back"] == "0"} == {"2026-10"}
    assert {r["month"][:7] for r in rows if r["months_back"] == "1"} == {"2026-09"}
    assert len({(r["customer_id"], r["month"]) for r in rows}) == len(rows)  # one row per customer-month
    header = list(rows[0])
    assert len(header) == len(set(header))


def test_contract_load_gives_kpis_with_deltas_vs_last_month_and_reconciles_on_ending_mrr() -> None:
    vd = D.load(CONTRACT)
    assert list(vd.metrics) == ["ending_mrr", "net_new_mrr", "nrr", "logo_churn"]
    end, new = vd.metrics["ending_mrr"], vd.metrics["net_new_mrr"]
    assert D.fmt(end) == "$2.57M" and D.fmt_delta(end) == "▲ +2.0% vs last month · favorable"
    assert D.fmt(new) == "+$50.4K" and D.fmt_delta(new) == "▼ -$37.9K vs last month · unfavorable"
    assert D.fmt(vd.metrics["nrr"]) == "104.1%"
    assert vd.metrics["nrr"].note == "12 months, Oct 25 cohort; GRR 86.9%"
    assert vd.metrics["logo_churn"].note == "3 of 512 customers in Oct 26"
    assert vd.periods == 24 and vd.warnings == []
    assert vd.dimensions["segment"] == ["Education", "Enterprise", "Mid-Market", "SMB"]
    assert vd.reconciliation["status"] == "not_reconciled"
    vd.control_total = 2_571_700
    assert D._reconcile(vd)["status"] == "verified"
    vd.control_total = 2_571_701
    assert D._reconcile(vd)["status"] == "failed"


def test_a_calendar_month_without_any_row_is_warned_about_not_read_as_mass_churn_silently() -> None:
    rows = [_r("A", "2026-01", 100), _r("B", "2026-01", 50), _r("A", "2026-03", 100), _r("B", "2026-03", 50)]
    b = saas.classify(rows, ROLES, CFG)
    assert [w for w in b.warnings if "No rows at all for" in w and "Feb 26" in w]
    full = saas.classify([_r("A", "2026-01", 100), _r("A", "2026-02", 100)], ROLES, CFG)
    assert not [w for w in full.warnings if "No rows at all" in w]
