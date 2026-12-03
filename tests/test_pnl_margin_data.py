"""pnl_margin data side: category mapping, sign detection both ways, scenarios (Budget excluded, Prior-year rows
preferred over history), like-for-like windows, ratio-of-sums margins, the CSV interface and the app's deltas."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pytest
import yaml

from tdb import data as D
from tdb import derive, paths, pnl
from tdb import fmt as F

ROOT = paths.ROOT
CONTRACT = ROOT / "datasets" / "pnl_lines.yaml"
CFG: dict[str, Any] = yaml.safe_load(CONTRACT.read_text())
ROLES = CFG["roles"]
SAMPLE = ROOT / "examples" / "pnl_margin" / "input" / "pnl_lines.csv"
COST_CATS = {"Cost of sales", "Operating expense", "Depreciation", "Interest", "Tax"}


def _rows() -> list[dict[str, str]]:
    return list(csv.DictReader(SAMPLE.open(encoding="utf-8")))


def _row(period: str, segment: str, cat: str, amount: float, scenario: str = "Actual", line: str = "x") -> dict[str, str]:
    return {"period": period, "segment": segment, "line_item": line, "category": cat, "scenario": scenario,
            "amount_usd": f"{amount:.2f}"}


def _metrics(rows: list[dict[str, str]]) -> dict[str, Any]:
    return pnl.compute_metrics(rows, ROLES, CFG)


def test_sample_story_two_segments_and_three_months_below_prior_year() -> None:
    m = _metrics(_rows())
    p = m["pnl"]
    assert p.months[0] == "2025-11" and p.months[-1] == "2026-10" and len(p.months) == 12
    assert p.window_label == "Nov 25 - Oct 26" and p.py_ok and p.py_note == "vs PY"
    assert (p.revenue_factor, p.cost_factor) == (1, -1)  # a signed export: costs stored as negatives
    assert p.below_py("month_key") == ["2026-02", "2026-06", "2026-09"]
    assert p.below_py("segment") == ["Consumer", "Online"]
    assert 0.42 < m["gm_pct"] < 0.44 and m["gm_pct"] > m["gm_pct_py"]  # flat headline hides two weak segments
    assert m["op_income"] == pytest.approx(m["revenue"] * m["op_pct"])
    assert p.warnings == ["Scenario rows other than Actual and Prior year were excluded from every number: "
                          "'Budget' (390 rows)."]


@pytest.mark.parametrize("flip", ["costs", "everything"])
def test_sign_convention_is_detected_so_margins_do_not_depend_on_it(flip: str) -> None:
    """Costs stored as positives, or a trial balance (revenue negative, costs positive): same numbers."""
    rows = _rows()
    flipped = []
    for r in rows:
        r = dict(r)
        if r["category"] in COST_CATS or flip == "everything":
            r["amount_usd"] = f"{-float(r['amount_usd']):.2f}"
        flipped.append(r)
    a, b = _metrics(rows), _metrics(flipped)
    for k in ("revenue", "gm_pct", "op_pct", "op_income", "revenue_py", "gm_pct_py"):
        assert b[k] == pytest.approx(a[k]), k
    assert b["pnl"].cost_factor == 1 and b["pnl"].revenue_factor == (-1 if flip == "everything" else 1)


def test_returns_keep_their_sign_inside_revenue_and_explicit_sign_settings_override_auto() -> None:
    rows = [_row("2026-01-01", "A", "Revenue", 1000), _row("2026-01-01", "A", "Revenue", -50, line="Returns"),
            _row("2026-01-01", "A", "COGS", -570)]
    m = _metrics(rows)
    assert m["revenue"] == 950 and m["gm_pct"] == pytest.approx(380 / 950)
    wrong = _metrics_with(rows, cost_sign="positive")  # told costs are positive: COGS becomes a negative cost
    assert wrong["gm_pct"] == pytest.approx((950 + 570) / 950)


def _metrics_with(rows: list[dict[str, str]], **over: Any) -> dict[str, Any]:
    return pnl.compute_metrics(rows, ROLES, {**CFG, **over})


def test_unmapped_categories_become_other_with_a_warning_and_stay_out_of_every_margin() -> None:
    rows = [_row("2026-01-01", "A", "Sales", 1000), _row("2026-01-01", "A", "cost of goods sold", -600),
            _row("2026-01-01", "A", "Other income", 400), _row("2026-01-01", "A", "SG&A", -100)]
    m = _metrics(rows)
    assert [ln.category for ln in m["pnl"].lines] == ["Revenue", "COGS", "Other", "OpEx"]
    assert m["revenue"] == 1000 and m["gm_pct"] == pytest.approx(0.4) and m["op_income"] == 300
    assert "'Other income' (1 rows)" in m["pnl"].warnings[0]


def test_prior_year_scenario_rows_are_preferred_over_history_and_never_summed_with_it() -> None:
    rows = [_row("2025-01-01", "A", "Revenue", 999), _row("2025-01-01", "A", "COGS", -1),   # history, unused
            _row("2026-01-01", "A", "Revenue", 1000), _row("2026-01-01", "A", "COGS", -600),
            _row("2026-01-01", "A", "Revenue", 800, "Prior year"), _row("2026-01-01", "A", "COGS", -400, "PY"),
            _row("2026-01-01", "A", "Revenue", 5000, "Budget"), _row("2026-01-01", "A", "Revenue", 7, "Forecast")]
    m = _metrics(rows)
    assert m["revenue"] == 1000 and m["revenue_py"] == 800 and m["gm_pct_py"] == pytest.approx(0.5)
    assert [ln.comp for ln in m["pnl"].lines] == ["", "", "Current", "Current", "Prior", "Prior", "", ""]
    assert "'Budget' (1 rows), 'Forecast' (1 rows)" in m["pnl"].warnings[0]


def test_history_is_aligned_twelve_months_forward_and_a_partial_year_is_never_compared() -> None:
    rows = [_row(f"2025-{mo:02d}-01", "A", "Revenue", 100) for mo in range(1, 13)]
    rows += [_row(f"2026-{mo:02d}-01", "A", "Revenue", 110) for mo in range(1, 13)]
    p = _metrics(rows)["pnl"]
    assert p.py_ok and {ln.month_key for ln in p.lines if ln.comp == "Prior"} == set(p.months)
    assert next(ln for ln in p.lines if ln.month == "2025-03").month_key == "2026-03"
    # 18 months of actuals: the latest 12 have prior data for 6 only -> no comparison anywhere
    m = _metrics(rows[6:])
    assert not m["pnl"].py_ok and m["pnl"].py_note == "PY has 6 of 12 months"
    assert m["revenue_py"] is None and {ln.comp for ln in m["pnl"].lines} == {"Current", ""}
    assert "No like-for-like prior year (py has 6 of 12 months)" in m["pnl"].warnings[-1]
    only = _metrics(rows[12:])
    assert only["pnl"].py_note == "No prior year in the file" and only["gm_pct_py"] is None


def test_margins_are_ratios_of_sums_not_averages_of_row_percentages() -> None:
    rows = [_row("2026-01-01", "Big", "Revenue", 9000), _row("2026-01-01", "Big", "COGS", -8100),     # 10%
            _row("2026-01-01", "Small", "Revenue", 1000), _row("2026-01-01", "Small", "COGS", -100)]  # 90%
    m = _metrics(rows)
    assert m["gm_pct"] == pytest.approx(0.18)  # (10000 - 8200) / 10000, not (10% + 90%) / 2
    assert m["op_pct"] == pytest.approx(0.18)


def test_operating_income_is_ebit_before_interest_and_tax() -> None:
    rows = [_row("2026-01-01", "A", "Revenue", 1000), _row("2026-01-01", "A", "COGS", -500),
            _row("2026-01-01", "A", "OpEx", -200), _row("2026-01-01", "A", "Depreciation", -50),
            _row("2026-01-01", "A", "Interest", -30), _row("2026-01-01", "A", "Tax", -60)]
    assert _metrics(rows)["op_income"] == 250


def test_enrich_writes_the_interface_columns_with_prior_rows_on_their_current_month(tmp_path: Path) -> None:
    out = tmp_path / "pnl_lines.csv"
    assert derive.enrich(SAMPLE, out, "pnl", CFG) == derive.PNL_DERIVED
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    src = _rows()
    assert list(rows[0]) == [ROLES[r] for r in derive.PNL_RAW_ROLES] + derive.PNL_DERIVED
    assert [r["amount_usd"] for r in rows] == [r["amount_usd"] for r in src]  # source values untouched
    first = rows[0]
    assert (first["period"], first["comp_period"], first["month_key"], first["month_label"], first["month_order"]) == (
        "2024-11-01", "Prior", "2025-11", "Nov 25", "1")
    budget = [r for r in rows if r["scenario"] == "Budget"]
    assert budget and {(r["comp_period"], r["month_label"], r["month_order"]) for r in budget} == {("", "", "")}
    cost = next(r for r in rows if r["category"] == "Cost of sales" and r["comp_period"] == "Current")
    assert float(cost["amount_norm"]) > 0 and cost["cogs_amt"] == cost["amount_norm"] == cost["cost_amt"]
    assert float(cost["opinc_amt"]) == -float(cost["amount_norm"]) and cost["is_cost"] == "1"
    assert {r["segment_tier"] for r in rows} == {"Top 10"} and {r["py_ok"] for r in rows} == {"1"}
    assert {r["window_label"] for r in rows} == {"Nov 25 - Oct 26"}
    cur = [r for r in rows if r["comp_period"] == "Current"]
    m = _metrics(src)
    assert round(sum(float(r["revenue_amt"]) for r in cur), 2) == pytest.approx(m["revenue"])
    assert sorted({int(r["month_order"]) for r in cur}) == list(range(1, 13))


def test_contract_load_gives_kpis_with_deltas_vs_prior_year_and_reconciles_on_the_raw_sum() -> None:
    vd = D.load(CONTRACT)
    assert list(vd.metrics) == ["revenue", "gross_margin", "op_margin", "op_income"]
    rev, gm = vd.metrics["revenue"], vd.metrics["gross_margin"]
    assert D.fmt(rev) == "$47.54M" and D.fmt_delta(rev) == "▲ +6.6% vs PY · favorable"
    assert D.fmt(gm) == "42.8%" and D.fmt_delta(gm) == "▲ +15 bps vs PY · favorable"
    assert D.fmt_delta(vd.metrics["op_income"]) == "▲ +$657.9K vs PY · favorable"
    assert vd.periods == 12 and vd.warnings and "Budget" in vd.warnings[0]
    assert vd.reconciliation["status"] == "not_reconciled"
    raw = round(sum(float(r["amount_usd"]) for r in _rows()), 2)
    vd.control_total = raw
    assert D._reconcile(vd)["status"] == "verified"
    vd.control_total = raw + 1
    assert D._reconcile(vd)["status"] == "failed"


def test_delta_styles_vs_a_prior_value() -> None:
    assert F.delta(1.084, "usd", "vs PY", 1.0, "growth") == "▲ +8.4% vs PY"
    assert F.delta(0.4012, "pct", "vs PY", 0.4132, "bps") == "▼ -120 bps vs PY"
    assert F.delta(0.40, "pct", "vs PY", 0.40004, "bps") == "0 bps vs PY"  # rounds to zero: no arrow
    assert F.delta(-300_000, "usd", "vs PY", 100_000, "change") == "▼ -$400K vs PY"
    assert F.delta(5.0, "usd", "vs PY", None, "growth") == ""  # no prior year, no delta
    assert F.delta(5.0, "usd", "vs PY", 0.0, "growth") == ""   # growth from zero is undefined
    assert F.delta(0.132, "pct", "vs 10% ceiling", 0.10) == "▲ +3.2 pp vs 10% ceiling"  # unchanged SLA path
    with pytest.raises(ValueError):
        F.delta(1.0, "usd", "vs PY", 1.0, "ratio")
    expr = F.tableau_vs_prior("[a]", "[b]", "bps", "vs PY")
    assert "* 10000" in expr and '" vs PY"' in expr and "▲" in expr and "▼" in expr
    assert "favorable" not in expr  # no direction, no verdict word
    fav = F.tableau_vs_prior("[a]", "[b]", "bps", "vs PY", "higher")
    assert '" · favorable"' in fav and '" · unfavorable"' in fav
