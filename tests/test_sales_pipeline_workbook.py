"""sales_pipeline: the recipe reproduces the committed template, which validates against the derived CSV; the pipeline
rules (status, probability, past due, close-month buckets, 90-day windows) hold on small hand-made files; flags are
aggregate measures in slate plus one accent; KPI cards never filter."""

from __future__ import annotations

import importlib.util
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import yaml

from tdb import derive, paths, twb_validate
from tdb import pipeline as P

ROOT = paths.ROOT
TWB = ROOT / "templates" / "sales_pipeline.twb"
SAMPLE = ROOT / "examples" / "sales_pipeline" / "input" / "pipeline_opps.csv"
CFG = yaml.safe_load((ROOT / "datasets" / "pipeline_opps.yaml").read_text(encoding="utf-8"))
ROLES = CFG["roles"]
KPIS = ["KPI open pipeline", "KPI weighted pipeline", "KPI win rate", "KPI bookings"]
CHARTS = ["Open pipeline by expected close", "Open pipeline by stage", "Largest open deals"]


def _recipe() -> Any:
    spec = importlib.util.spec_from_file_location("sales_pipeline_recipe", ROOT / "recipes" / "sales_pipeline.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _ws(root: ET.Element, name: str) -> ET.Element:
    return next(w for w in root.iter("worksheet") if w.get("name") == name)


def _formula(root: ET.Element, name: str) -> str:
    ds = root.find("datasources")
    assert ds is not None
    col = next(c for c in ds.iter("column") if c.get("name") == f"[{name}]")
    calc = col.find("calculation")
    assert calc is not None
    return str(calc.get("formula"))


def _row(oid: str, stage: str, amount: str, close: str, prob: str = "", created: str = "") -> dict[str, str]:
    return {"opportunity_id": oid, "opportunity_name": f"Deal {oid}", "account_name": "", "owner": "", "segment": "",
            "stage": stage, "amount": amount, "probability": prob, "close_date": close, "created_date": created}


def test_recipe_output_is_the_committed_template_and_validates(tmp_path: Path) -> None:
    assert _recipe().build() == TWB.read_text(encoding="utf-8")
    derive.enrich(SAMPLE, tmp_path / SAMPLE.name, "pipeline", CFG)
    result = twb_validate.validate(TWB, csv_dir=tmp_path)
    assert result["ok"], result


def test_status_probability_and_funnel_order() -> None:
    rows = [_row("1", "Closed Won", "100", "2026-11-01"), _row("2", "closed lost", "50", "2026-10-01"),
            _row("3", "Negotiation", "200", "2026-12-15", "85"), _row("4", "Prospecting", "80", "2026-12-20"),
            _row("5", "Pilot", "40", "2027-01-10"), _row("5", "Proposal", "40", "2027-01-10"),
            _row("", "Proposal", "999", "2027-01-10"), _row("6", "Qualification", "-30", "2027-02-01", "25")]
    b = P.classify(rows, ROLES, {"duplicate_policy": "last_row"})
    by = {o.opp_id: o for o in b.opps}
    assert [by[k].status for k in "123456"] == ["Won", "Lost", "Open", "Open", "Open", "Open"]
    assert (by["1"].prob, by["2"].prob, by["3"].prob, by["4"].prob, by["5"].prob, by["6"].prob) == (
        1.0, 0.0, 0.85, 0.10, 0.60, 0.25)  # values above 1: percentage points; blank = stage default
    assert by["5"].stage == "Proposal" and by["6"].amount == 0.0  # last row wins; negative counts 0
    assert [s for s, _ in sorted(b.stage_order.items(), key=lambda kv: kv[1])] == [
        "Prospecting", "Qualification", "Proposal", "Negotiation", "Closed Won", "Closed Lost"]
    assert any("without an opportunity ID" in w for w in b.warnings)
    assert any("more than once" in a and "last row" in a for a in b.assumptions)
    assert any("negative" in w for w in b.warnings)
    assert any("stage default" in a and "Prospecting 10% (1)" in a for a in b.assumptions)
    assert b.as_of == date(2026, 11, 1)  # latest closed date: an open deal's close date never moves it


def test_past_due_buckets_and_windows() -> None:
    rows = [_row("w1", "Closed Won", "100", "2026-11-20"), _row("l1", "Closed Lost", "100", "2026-10-01"),
            _row("w2", "Closed Won", "300", "2026-07-15"), _row("l2", "Closed Lost", "1", "2026-06-10"),
            _row("old", "Closed Won", "999", "2026-01-05"),
            _row("pd", "Proposal", "500", "2026-11-10"), _row("now", "Proposal", "50", "2026-11-30"),
            _row("m5", "Proposal", "60", "2027-04-02"), _row("late", "Proposal", "70", "2027-05-01"),
            _row("nod", "Proposal", "10", "")]
    b = P.classify(rows, ROLES, {"as_of": "2026-11-27"})
    by = {o.opp_id: o for o in b.opps}
    assert [b.close_bucket(by[k]) for k in ("pd", "now", "m5", "late", "nod", "w1")] == [
        (0, "Past due"), (1, "Nov 26"), (6, "Apr 27"), (7, "Later"), (8, "No close date"), (-1, "")]
    assert [b.closed_back(by[k]) for k in ("w1", "l1", "w2", "l2", "old")] == [0, 0, 1, 1, None]
    assert (b.win_rate(0), b.win_rate(1), b.bookings(0), b.bookings(1)) == (0.5, 0.5, 100.0, 300.0)
    assert b.past_due(by["pd"]) and not b.past_due(by["now"])
    assert b.open_pipeline() == 690.0 and b.coverage() == 6.9
    assert b.spark_months()[0] == "2025-11" and b.spark_months()[-1] == "2026-10"  # full months only
    m = P.compute_metrics(rows, ROLES, {"as_of": "2026-11-27"})
    assert (m["past_due_count"], m["past_due_amt"], m["won"], m["lost"]) == (1, 500.0, 1, 1)


def test_kpis_compare_the_90_day_windows_and_are_ratios_of_sums() -> None:
    root = ET.parse(TWB).getroot()
    assert _formula(root, "Calc_win_cur") == "IF [Calc_closed_cur] = 0 THEN NULL ELSE [Calc_won_cur] / [Calc_closed_cur] END"
    assert _formula(root, "Calc_won_cur") == "ZN(SUM(IF [closed_back] = 0 THEN [is_won] END))"
    assert _formula(root, "Calc_book_prev") == "ZN(SUM(IF [closed_back] = 1 THEN [won_amt] END))"
    assert "bps" in _formula(root, "Calc_win_vs") and "vs prior 90 days" in _formula(root, "Calc_book_vs")
    assert _formula(root, "Calc_weighted") == "SUM([weighted_amt])"


def test_flags_are_aggregate_measures_in_slate_and_one_accent() -> None:
    root = ET.parse(TWB).getroot()
    for sheet, flag in zip(CHARTS, ("Calc_flag_due", "Calc_stage_bar", "Calc_flag_slip"), strict=True):
        ws = _ws(root, sheet)
        color = ws.find("table/panes/pane/encodings/color")
        assert color is not None and f"{flag}:" in color.get("column", "")
    for flag in ("Calc_flag_due", "Calc_flag_slip"):
        col = next(c for c in _ws(root, CHARTS[0] if flag == "Calc_flag_due" else CHARTS[2]).iter("column")
                   if c.get("name") == f"[{flag}]")
        assert (col.get("role"), col.get("type")) == ("measure", "nominal")
    assert _formula(root, "Calc_flag_due") == 'IF MIN([close_order]) = 0 THEN "Past due" ELSE "Other" END'
    text = TWB.read_text(encoding="utf-8")
    assert set(re.findall(r"<map to='(#[0-9A-Fa-f]{6})'>", text)) == {"#D9531E", "#94A3B8", "#64748B"}


def test_close_months_run_past_due_first_and_deals_show_the_top_ten() -> None:
    root = ET.parse(TWB).getroot()
    ws = _ws(root, CHARTS[0])
    sort = ws.find("table/view/sort")
    assert sort is not None and "Calc_close_order" in (sort.get("using") or "") and sort.get("direction") == "ASC"
    q = [f for f in ws.iter("filter") if f.get("class") == "quantitative"]
    assert len(q) == 1 and "Calc_open_n" in (q[0].get("column") or "") and q[0].findtext("min") == "1"
    stage_sort = _ws(root, CHARTS[1]).find("table/view/sort")
    assert stage_sort is not None and "Calc_stage_order" in (stage_sort.get("using") or "")
    tier = [f for f in _ws(root, CHARTS[2]).iter("filter") if "deal_tier" in (f.get("column") or "")]
    assert len(tier) == 1 and "Top 10" in ET.tostring(tier[0], encoding="unicode")


def test_filter_actions_start_at_the_charts_and_never_touch_the_kpi_cards() -> None:
    root = ET.parse(TWB).getroot()
    acts = list(root.iter("action"))
    assert [a.get("caption") for a in acts] == [f"Filter from {c}" for c in CHARTS]
    for a in acts:
        exclude = next(p.get("value") for p in a.iter("param") if p.get("name") == "exclude")
        assert all(k in (exclude or "") for k in KPIS) and "KPI bookings trend" in (exclude or "")
    deal = next(p.get("value") for p in acts[2].iter("param") if p.get("name") == "exclude")
    assert CHARTS[1] in (deal or "")  # a one-deal funnel says nothing


def test_deal_labels_fit_a_row_header_and_stay_unique_among_open_deals() -> None:
    long = "Northwind Traders International Holdings"
    rows = [{**_row("a", "Proposal", "10", "2026-12-01"), "account_name": "Solo Inc", "opportunity_name": "Solo - Pilot"},
            {**_row("b", "Proposal", "20", "2026-12-01"), "account_name": long, "opportunity_name": "N - Renewal"},
            {**_row("c", "Proposal", "10", "2026-12-01"), "account_name": long, "opportunity_name": "N - Pilot"},
            {**_row("d", "Closed Won", "10", "2026-11-01"), "account_name": "Solo Inc", "opportunity_name": "Old"},
            {**_row("e", "Proposal", "10", "2026-12-01"), "opportunity_name": "A deal name far too long for a header"}]
    labels = P.classify(rows, ROLES, {}).deal_labels()
    assert labels["a"] == "Solo Inc" and labels["d"] == "Solo Inc"  # one open deal: the account; closed never a bar
    assert (labels["b"], labels["c"]) == ("Northwind Trader… (1)", "Northwind Trader… (2)")  # by deal size
    assert labels["e"] == "A deal name far too…"  # no account: the deal name, cut
    assert all(len(v) <= P.LABEL_MAX for v in labels.values())
