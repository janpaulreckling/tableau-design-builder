"""Phase 1 regressions: probabilities keep their meaning ('1%' is 1%, not 100%), one unit per column, blank is not
zero, ambiguous or malformed input is an actionable error, and the CLI job and the desktop app produce the same
probabilities and weighted amounts in the workbook's CSV copy."""

from __future__ import annotations

import contextlib
import csv
import math
from pathlib import Path
from typing import Any

import pytest
import yaml

from tdb import jobs, numparse, paths
from tdb import pipeline as P
from tdb.app.api import Api

ROLES = {"id": "id", "stage": "stage", "amount": "amount", "probability": "p", "date": "close"}


def _one(p: str, unit: str | None = None) -> P.Opp:
    rows = [{"id": "A", "stage": "Proposal", "amount": "10000", "p": p, "close": "2026-12-31"}]
    return P.classify(rows, ROLES, {"probability_unit": unit}).opps[0]


@pytest.mark.parametrize(("raw", "prob", "weighted"), [
    ("0%", 0.0, 0.0), ("0.5%", 0.005, 50.0), ("1%", 0.01, 100.0), ("50%", 0.5, 5000.0), ("100%", 1.0, 10000.0)])
@pytest.mark.parametrize("unit", [None, "fraction", "percent"])
def test_explicit_percent_keeps_its_meaning_in_any_column_unit(raw: str, prob: float, weighted: float,
                                                               unit: str | None) -> None:
    o = _one(raw, unit)
    assert (o.prob, o.weighted, o.prob_source) == (prob, weighted, "file")


@pytest.mark.parametrize(("unit", "raw", "prob", "weighted"), [
    ("fraction", "0.25", 0.25, 2500.0), ("fraction", "1", 1.0, 10000.0), ("fraction", "0.005", 0.005, 50.0),
    ("percent", "25", 0.25, 2500.0), ("percent", "0.5", 0.005, 50.0), ("percent", "1", 0.01, 100.0),
    (None, "60", 0.6, 6000.0)])  # auto: a value above 1 makes the column percentage points
def test_bare_numbers_follow_the_column_unit(unit: str | None, raw: str, prob: float, weighted: float) -> None:
    o = _one(raw, unit)
    assert (o.prob, o.weighted) == (prob, weighted)


def test_unit_is_decided_per_column_not_per_row() -> None:
    rows = [{"id": "A", "stage": "Proposal", "amount": "10000", "p": "80", "close": "2026-12-31"},
            {"id": "B", "stage": "Proposal", "amount": "10000", "p": "0.5", "close": "2026-12-31"}]
    b = P.classify(rows, ROLES, {"probability_unit": "percent"})
    assert {o.opp_id: o.weighted for o in b.opps} == {"A": 8000.0, "B": 50.0}  # 0.5 is 0.5% in a 0-100 column
    assert any("percentage points" in a for a in b.assumptions)


def test_blank_is_missing_and_zero_is_zero() -> None:
    blank, zero = _one(""), _one("0")
    assert (blank.prob, blank.weighted, blank.prob_source) == (0.6, 6000.0, "stage default")
    assert (zero.prob, zero.weighted, zero.prob_source) == (0.0, 0.0, "file")


def test_stage_defaults_are_listed_as_assumptions() -> None:
    rows = [{"id": "A", "stage": "Proposal", "amount": "1", "p": "", "close": "2026-12-31"},
            {"id": "B", "stage": "Pilot", "amount": "1", "p": "", "close": "2026-12-31"}]
    a = " ".join(P.classify(rows, ROLES, {}).assumptions)
    assert "Proposal 60% (1)" in a and "'Pilot'" in a and "50%" in a


@pytest.mark.parametrize(("values", "message"), [
    (["0.2", "0.5"], "could mean fractions"),                  # ambiguous: every number between 0 and 1
    (["80", "0.5"], "could be a fraction written into a percent column"),  # ambiguous: mixed scales under auto
    (["25%", "0.3"], "mixes percentages"),                     # inconsistent within the column
    (["abc"], "not a probability"), (["nan"], "not a probability"), (["inf"], "not a probability"),
    (["-5"], "negative"), (["150%"], "above 100%"), (["250"], "above 100"), (["1,5"], "not a probability")])
def test_ambiguous_inconsistent_and_invalid_input_names_row_and_column(values: list[str], message: str) -> None:
    rows = [{"id": str(i), "stage": "Proposal", "amount": "1", "p": v, "close": "2026-12-31"}
            for i, v in enumerate(values)]
    with pytest.raises(numparse.InputValueError, match=message) as err:
        P.classify(rows, ROLES, {})
    assert "'p'" in str(err.value)


def test_fraction_column_rejects_values_above_one() -> None:
    with pytest.raises(numparse.InputValueError, match="above 1"):
        _one("60", "fraction")


@pytest.mark.parametrize("raw", ["1.234,56", "12,34", "nan", "inf", "-inf", "1e999", "12abc", "--3", "(-5)", "(+5)"])
def test_amounts_reject_locale_and_non_finite_values(raw: str) -> None:
    with pytest.raises(numparse.InputValueError):
        numparse.parse_amount(raw)


@pytest.mark.parametrize(("raw", "value"), [("$1,234.56", 1234.56), ("(1,234.56)", -1234.56), ("-$5", -5.0),
                                            ("1,234,567", 1234567.0), (".5", 0.5), ("1.5e3", 1500.0)])
def test_supported_amount_formats(raw: str, value: float) -> None:
    v = numparse.parse_amount(raw)
    assert v is not None and math.isclose(v, value)


# ---- the same file through the CLI job and the desktop app --------------------------------------------------------
OPPS = [("O1", "Proposal", "10,000", "1%"), ("O2", "Negotiation", "$20,000.00", "0.5%"), ("O3", "Proposal", "4000", ""),
        ("O4", "Qualification", "5000", "0%"), ("O5", "Closed Won", "7000", "100%"), ("O6", "Commit", "8000", "50%")]


def _write(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["opportunity_id", "stage", "amount", "probability", "close_date"])
        w.writerows([(i, s, a, p, "2026-12-15") for i, s, a, p in OPPS])
    return path


def _copy_values(path: Path) -> dict[str, tuple[str, str]]:
    return {r["opportunity_id"]: (r["prob"], r["weighted_amt"]) for r in csv.DictReader(path.open(encoding="utf-8"))}


EXPECTED = {"O1": ("0.01", "100"), "O2": ("0.005", "100"), "O3": ("0.6", "2400"), "O4": ("0", "0"),
            "O5": ("1", "0"), "O6": ("0.5", "4000")}


def test_cli_and_desktop_app_write_identical_probabilities_and_weighted_amounts(tmp_path: Path) -> None:
    src = _write(tmp_path / "in" / "pipeline_opps.csv")
    cfg: dict[str, Any] = yaml.safe_load((paths.ROOT / "datasets" / "pipeline_opps.yaml").read_text())
    cfg.update({"primary_source": str(src.parent), "fallback_source": str(src.parent), "as_of": "2026-11-30",
                "probability_unit": None, "duplicate_policy": None,
                "roles": {k: v for k, v in cfg["roles"].items() if k in ("id", "stage", "amount", "probability", "date")}})
    dataset = tmp_path / "pipeline.yaml"
    dataset.write_text(yaml.safe_dump(cfg))
    job = jobs.job_dir(jobs.submit(paths.ROOT / "examples" / "sales_pipeline" / "input" / "brief.yaml", dataset,
                                   mode="auto", foreground=True, template="sales_pipeline"))
    assert jobs.read_status(job)["state"] == "handoff_ready", jobs.read_status(job)
    cli = _copy_values(job / "workbook_data" / "pipeline_opps.csv")

    api = Api()
    info = api.inspect(str(src))
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    res = api.build(str(src), roles, {"audience": "CRO", "decision": "Pipeline", "out_dir": str(tmp_path / "out"),
                                      "as_of": "2026-11-30"})
    assert res["ok"], res
    app = _copy_values(Path(res["out_dir"]) / "pipeline_opps.csv")
    assert cli == app == EXPECTED
    kpis = {k["label"]: k["value"] for k in res["kpis"]}
    assert kpis["Weighted pipeline"] == "$6.6K"  # 100 + 100 + 2,400 + 0 + 4,000
    assert res["reporting"] == {"date": "2026-11-30", "source": "set explicitly", "overridable": True}


def test_desktop_app_asks_for_the_unit_of_an_all_fraction_column(tmp_path: Path) -> None:
    src = tmp_path / "opps.csv"
    src.write_text("opportunity_id,stage,amount,probability,close_date\n"
                   "A,Proposal,10000,0.25,2026-12-01\nB,Proposal,10000,0.5,2026-12-01\n")
    api = Api()
    info = api.inspect(str(src))
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    form = {"audience": "CRO", "decision": "Pipeline", "out_dir": str(tmp_path / "out")}
    check = api.assess(str(src), roles, form)
    assert check["ok"] and [c["key"] for c in check["choices"]] == ["probability_unit"]
    assert api.build(str(src), roles, form)["ok"] is False
    res = api.build(str(src), roles, form | {"probability_unit": "fraction"})
    assert res["ok"], res
    assert _copy_values(Path(res["out_dir"]) / "opps.csv" if (Path(res["out_dir"]) / "opps.csv").exists()
                        else Path(res["out_dir"]) / "pipeline_opps.csv") == {"A": ("0.25", "2500"),
                                                                            "B": ("0.5", "5000")}


@pytest.mark.parametrize("rows, expect_choice, expect_open", [
    # open deals in fractions, closed deals 100 / 0: only the open deals decide, so the app asks like the CLI
    ([("A", "Proposal", "0.4"), ("B", "Closed Won", "100"), ("C", "Closed Lost", "0")], True, None),
    # open deals in bare percent, closed deals with '%': the closed values never decide, so no mix error
    ([("A", "Proposal", "40"), ("B", "Closed Won", "100%"), ("C", "Closed Lost", "0%")], False, ("0.4", "4000")),
])
def test_app_decides_the_unit_from_the_same_rows_as_the_pipeline(tmp_path: Path, rows: list[tuple[str, str, str]],
                                                                 expect_choice: bool,
                                                                 expect_open: tuple[str, str] | None) -> None:
    src = tmp_path / "opps.csv"
    src.write_text("opportunity_id,stage,amount,probability,close_date\n"
                   + "".join(f"{i},{s},10000,{p},2026-12-01\n" for i, s, p in rows))
    api = Api()
    info = api.inspect(str(src))
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    form = {"audience": "CRO", "decision": "Pipeline", "out_dir": str(tmp_path / "out"), "as_of": "2026-11-30"}
    check = api.assess(str(src), roles, form)
    assert check["ok"], check
    assert ([c["key"] for c in check["choices"]] == ["probability_unit"]) is expect_choice
    with pytest.raises(numparse.InputValueError) if expect_choice else contextlib.nullcontext():
        P.classify(list(csv.DictReader(src.open())), {"id": "opportunity_id", "stage": "stage", "amount": "amount",
                                                       "probability": "probability", "date": "close_date"}, {})
    if expect_open:
        res = api.build(str(src), roles, form)
        assert res["ok"], res
        out = Path(res["out_dir"])
        copy = next(p for p in out.glob("*.csv"))
        assert _copy_values(copy)["A"] == expect_open
        assert not any("set explicitly" in a for a in res["assumptions"] if "probab" in a.lower())


def test_last_modified_column_resolves_repeated_ids_without_a_question(tmp_path: Path) -> None:
    src = tmp_path / "opps.csv"
    src.write_text("Opportunity ID,Stage,Amount,Probability (%),Close Date,Last Modified Date\n"
                   "A,Proposal,10000,40,2026-12-01,2026-11-20 10:00\n"
                   "A,Proposal,30000,40,2026-12-01,2026-11-02 09:00\n"  # older row listed last: not the winner
                   "B,Closed Won,5000,100,2026-11-01,2026-11-01 08:00\n")
    api = Api()
    info = api.inspect(str(src))
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    assert roles.get("updated") == "Last Modified Date"
    form = {"audience": "CRO", "decision": "Pipeline", "out_dir": str(tmp_path / "out"), "as_of": "2026-11-30"}
    check = api.assess(str(src), roles, form)
    assert check["ok"] and check["choices"] == [], check
    res = api.build(str(src), roles, form)
    assert res["ok"], res
    assert {k["label"]: k["value"] for k in res["kpis"]}["Open pipeline"] == "$10K"


def test_typed_as_of_date_wins_over_an_as_of_column(tmp_path: Path) -> None:
    src = next((paths.ROOT / "examples" / "ar_aging" / "input").glob("*.csv"))
    api = Api()
    info = api.inspect(str(src))
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    form = {"audience": "CFO", "decision": "Collections", "out_dir": str(tmp_path / "out")}
    assert "column" in api.assess(str(src), roles, form)["reporting"]["source"]
    rep = api.assess(str(src), roles, form | {"as_of": "2026-10-15"})["reporting"]
    assert (rep["date"], rep["source"]) == ("2026-10-15", "set explicitly")
