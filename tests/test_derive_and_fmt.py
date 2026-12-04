"""Rank/top-N in the CSV copy (not table calculations), and the shared K/M, sign and arrow formatting rules."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from tdb import data as D
from tdb import derive, fmt, paths

ROOT = paths.ROOT
SALES_CFG = D.load_config(ROOT / "datasets" / "sales_orders.yaml")
VAR_CFG = D.load_config(ROOT / "datasets" / "budget_actuals.yaml")
SALES = ROOT / "examples" / "sales_growth" / "input" / "sales_orders.csv"
VAR = ROOT / "examples" / "finance_variance" / "input" / "budget_actuals.csv"


def _rows(p: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(p.open(encoding="utf-8")))


def test_sales_rank_and_tier_are_deterministic_and_match_a_recount(tmp_path: Path) -> None:
    out1, out2 = tmp_path / "a.csv", tmp_path / "b.csv"
    assert derive.enrich(SALES, out1, "sales", SALES_CFG) == ["product_rank", "product_tier"]
    derive.enrich(SALES, out2, "sales", SALES_CFG)
    assert out1.read_bytes() == out2.read_bytes()
    rows = _rows(out1)
    totals: dict[str, float] = {}
    for r in rows:
        totals[r["product"]] = totals.get(r["product"], 0.0) + float(r["revenue_usd"])
    order = sorted(totals, key=lambda n: (-totals[n], n))
    rank = {r["product"]: int(r["product_rank"]) for r in rows}
    assert rank == {n: i + 1 for i, n in enumerate(order)}
    tiers = {r["product"]: r["product_tier"] for r in rows}
    assert [n for n in order if tiers[n] == "Top 3"] == order[:3]
    assert [n for n in order if tiers[n] == "Other top 10"] == order[3:10]
    assert all(tiers[n] == "Other" for n in order[10:])
    assert len(_rows(SALES)) == len(rows) and "product_rank" not in _rows(SALES)[0]  # source untouched


def test_variance_rank_is_by_unfavorable_variance_and_ties_break_on_name(tmp_path: Path) -> None:
    out = tmp_path / "v.csv"
    derive.enrich(VAR, out, "variance", VAR_CFG)
    rows = _rows(out)
    adv: dict[str, float] = {}
    for r in rows:
        adv[r["account"]] = adv.get(r["account"], 0.0) + D.adverse_variance(
            float(r["actual_usd"]), float(r["budget_usd"]), r["account_type"], ["revenue"])
    order = sorted(adv, key=lambda n: (-adv[n], n))
    tiers = {r["account"]: r["account_tier"] for r in rows}
    assert {n for n in order if tiers[n] == "Top 10"} == set(order[:10])
    assert sum(1 for t in tiers.values() if t == "Top 10") == 10
    assert derive.rank_names({"b": 5.0, "a": 5.0, "c": 9.0, "": 99.0}) == {"c": 1, "a": 2, "b": 3}


def test_money_scales_to_k_and_m_and_signs() -> None:
    assert fmt.money(850) == "$850" and fmt.money(525_200) == "$525.2K" and fmt.money(98_000) == "$98K"
    assert fmt.money(999_949) == "$999.9K" and fmt.money(1_000_000) == "$1M" and fmt.money(1_234_567) == "$1.23M"
    assert fmt.money(525_200, signed=True) == "+$525.2K" and fmt.money(-85_000, signed=True) == "-$85K"
    assert fmt.money(-1_500_000) == "-$1.5M" and fmt.money(0, signed=True) == "$0"
    assert fmt.money(30.5) == "$31"  # half away from zero, like Tableau's ROUND


def test_pct_signs() -> None:
    assert fmt.pct(0.03, signed=True) == "+3.0%" and fmt.pct(-0.0746, signed=True) == "-7.5%"
    assert fmt.pct(0.0) == "0.0%" and fmt.pct(0.126) == "12.6%"


def test_arrow_only_with_a_named_comparison_period() -> None:
    assert fmt.delta(12_400, "usd", "vs prior month") == "▲ +$12.4K vs prior month"
    assert fmt.delta(-0.021, "pct", "vs budget") == "▼ -2.1% vs budget"
    assert fmt.delta(12_400, "usd", None) == "" and fmt.delta(12_400, "usd", "  ") == ""


def test_tableau_expressions_are_balanced() -> None:
    for f in (fmt.tableau_money("[x]"), fmt.tableau_smoney("[x]"), fmt.tableau_pct("[x]", signed=True)):
        assert f.count("(") == f.count(")") and len(re.findall(r"\bIF\b", f)) == len(re.findall(r"\bEND\b", f))


@pytest.mark.parametrize("name", ["sales_growth", "finance_variance"])
def test_every_worksheet_field_reference_is_declared_in_its_dependencies(name: str) -> None:
    """A field a sheet uses (rows, cols, encodings, filters, sorts, slices, style rules, tooltips) that its
    <datasource-dependencies> does not declare makes Tableau Desktop render an empty sheet."""
    root = ET.parse(ROOT / "templates" / f"{name}.twb").getroot()
    for ws in root.iter("worksheet"):
        view = ws.find("table/view")
        assert view is not None
        declared: set[str] = set()
        for dep in view.findall("datasource-dependencies"):
            declared |= {c.get("name", "").strip("[]") for c in dep.findall("column")}
            declared |= {c.get("name", "").strip("[]") for c in dep.findall("column-instance")}
        body = ET.tostring(ws, encoding="unicode")
        body = re.sub(r"<datasource-dependencies.*?</datasource-dependencies>", "", body, flags=re.S)
        used = set(re.findall(r"\[federated\.[^\]]+\]\.\[([^\]]+)\]", body))
        used = {u for u in used if not u.startswith(":")}
        assert used <= declared, f"{ws.get('name')}: undeclared {sorted(used - declared)}"


def test_sales_top_products_sheet_colours_by_a_calc_not_the_filter_field() -> None:
    ws = next(w for w in ET.parse(ROOT / "templates" / "sales_growth.twb").getroot().iter("worksheet")
              if w.get("name") == "Top 10 products")
    color = ws.find("table/panes/pane/encodings/color")
    assert color is not None and "Calc_top_flag" in (color.get("column") or "")
    flt = ws.find("table/view/filter")
    assert flt is not None
    assert "product_tier" in ET.tostring(flt, encoding="unicode")  # filter by the CSV tier


def test_sales_top_flag_is_declared_like_the_working_aggregate_colour_flag() -> None:
    """Colour flag on the Top 10 sheet must use the finance_variance idiom (aggregate measure calc, usr: instance),
    not a row-level dimension over a filter-only base column, which Tableau Desktop renders as an empty sheet."""
    fv = ET.parse(ROOT / "templates" / "finance_variance.twb").getroot()
    sg = ET.parse(ROOT / "templates" / "sales_growth.twb").getroot()

    def decl(root: ET.Element, sheet: str, calc: str) -> tuple[str | None, str | None, str | None, str | None]:
        ws = next(w for w in root.iter("worksheet") if w.get("name") == sheet)
        col = next(c for c in ws.iter("column") if c.get("name") == f"[{calc}]")
        inst = next(i for i in ws.iter("column-instance") if i.get("column") == f"[{calc}]")
        color = ws.find("table/panes/pane/encodings/color")
        assert color is not None and color.get("column", "").endswith(f".{inst.get('name')}")
        return col.get("role"), col.get("type"), inst.get("derivation"), inst.get("name", "").strip("[]").split(":")[0]

    assert decl(sg, "Top 10 products", "Calc_top_flag") == decl(fv, "Top 10 accounts", "Calc_flag_unfav")
    assert decl(sg, "Top 10 products", "Calc_top_flag") == ("measure", "nominal", "User", "usr")


def test_whole_numbers_never_use_scientific_notation() -> None:
    from tdb.app.api import _plain_number
    assert fmt._g(1_000_000.0) == "1000000" and fmt._g(98.0) == "98" and fmt._g(525.2) == "525.2"
    assert _plain_number("1,000,000", "whole number") == "1000000" and _plain_number("12", "whole number") == "12"


def test_rate_against_a_ceiling_shows_the_gap_in_percentage_points() -> None:
    assert fmt.delta(0.132, "pct", "vs 10% ceiling", 0.10) == "▲ +3.2 pp vs 10% ceiling"
    assert fmt.delta(0.081, "pct", "vs 10% ceiling", 0.10) == "▼ -1.9 pp vs 10% ceiling"
    assert fmt.delta(0.10, "pct", "vs 10% ceiling", 0.10) == "0.0 pp vs 10% ceiling"
    assert fmt.delta(0.132, "pct", None, 0.10) == ""


def test_breach_card_label_names_the_contract_ceiling() -> None:
    """The '10%' in the period text and max_breach_pct must not drift apart."""
    cfg = D.load_config(ROOT / "datasets" / "support_tickets.yaml")
    spec = cfg["metrics"]["sla_breach_pct"]
    assert spec["baseline"] == "max_breach_pct"
    assert f"vs {cfg['max_breach_pct'] * 100:g}% ceiling" == spec["period"]


def test_direction_adds_a_word_to_the_delta_and_none_for_zero() -> None:
    # higher is better: a rise is favorable, a fall unfavorable; lower is better: the reverse
    assert fmt.delta(-300_000, "usd", "vs PY", 100_000, "change", "higher") == "▼ -$400K vs PY · unfavorable"
    assert fmt.delta(1.084, "usd", "vs PY", 1.0, "growth", "higher") == "▲ +8.4% vs PY · favorable"
    assert fmt.delta(0.132, "pct", "vs 10% ceiling", 0.10, "", "lower") == "▲ +3.2 pp vs 10% ceiling · unfavorable"
    assert fmt.delta(0.081, "pct", "vs 10% ceiling", 0.10, "", "lower") == "▼ -1.9 pp vs 10% ceiling · favorable"
    # a figure that rounds to zero carries neither arrow nor word
    assert fmt.delta(0.10, "pct", "vs 10% ceiling", 0.10, "", "lower") == "0.0 pp vs 10% ceiling"
    assert fmt.delta(0.40, "pct", "vs PY", 0.40004, "bps", "higher") == "0 bps vs PY"
    # no direction keeps the old text
    assert fmt.delta(1.084, "usd", "vs PY", 1.0, "growth") == "▲ +8.4% vs PY"
    with pytest.raises(ValueError):
        fmt.delta(1.0, "usd", "vs PY", 1.0, "growth", "sideways")
    with pytest.raises(ValueError):
        fmt.tableau_vs_prior("[a]", "[b]", "bps", "vs PY", "sideways")



def test_rounded_zero_has_no_verdict_and_tableau_verdict_matches_python() -> None:
    # $0.30 displays as $0, so it carries no word; $600 over budget is unfavorable for a cost (lower is better)
    assert fmt.delta(0.30, "usd", "vs budget", direction="lower") == "▲ +$0 vs budget"
    assert fmt.delta(600, "usd", "vs budget", direction="lower") == "▲ +$600 vs budget · unfavorable"
    expr = fmt.tableau_verdict("ROUND([x], 0)", "lower")
    assert expr == 'IF ROUND([x], 0) > 0 THEN " · unfavorable" ELSEIF ROUND([x], 0) < 0 THEN " · favorable" ELSE "" END'
