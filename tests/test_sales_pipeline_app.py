"""sales_pipeline through the desktop app's API (headless): a CRM opportunity export with Salesforce-style headers,
US dates and formatted amounts is matched, mapped, reconciled on the open pipeline and written as a validated
workbook; every example routes to its own template (also with any one role left out); pipeline headers next to an
older example leave its routing and mapping unchanged."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pytest

from helpers import build_dir
from tdb import paths, twb_validate
from tdb import templates as TL
from tdb.app import api as A
from tdb.app.api import Api

ROOT = paths.ROOT
SAMPLE = ROOT / "examples" / "sales_pipeline" / "input" / "pipeline_opps.csv"
RENAME = {"opportunity_id": "Opportunity ID", "opportunity_name": "Opportunity Name", "account_name": "Account Name",
          "owner": "Opportunity Owner", "segment": "Segment", "stage": "Stage", "amount": "Amount",
          "probability": "Probability (%)", "close_date": "Close Date", "created_date": "Created Date"}
EXAMPLES = {"cash_close_review": ("cash_items.csv", "finance_close"), "sales_growth": ("sales_orders.csv", "sales_growth"),
            "finance_variance": ("budget_actuals.csv", "finance_variance"),
            "ops_sla": ("support_tickets.csv", "ops_sla"), "ar_aging": ("open_invoices.csv", "ar_aging"),
            "pnl_margin": ("pnl_lines.csv", "pnl_margin"), "saas_retention": ("mrr_by_customer.csv", "saas_retention"),
            "sales_pipeline": ("pipeline_opps.csv", "sales_pipeline")}
OLDER = ["ar_aging", "finance_close", "finance_variance", "ops_sla", "pnl_margin", "saas_retention", "sales_growth"]
PIPE_HEADERS = sorted({*RENAME} | {s for syns in A.KIND_SYNONYMS["pipeline"].values() for s in syns})


def _us(d: str) -> str:
    y, m, dd = d.split("-")
    return f"{int(m)}/{int(dd)}/{y}"


def _export(tmp: Path, rows: list[dict[str, str]] | None = None, name: str = "crm_opps.csv") -> Path:
    rows = rows if rows is not None else list(csv.DictReader(SAMPLE.open(encoding="utf-8")))
    dest = tmp / "in" / name
    dest.parent.mkdir(exist_ok=True)
    with dest.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([RENAME[c] for c in rows[0]])
        for r in rows:
            w.writerow([_us(v) if c in ("close_date", "created_date") and v else
                        f"${float(v):,.2f}" if c == "amount" else v for c, v in r.items()])
    return dest


def _form(out: Path, control: float | None) -> dict[str, Any]:
    return {"audience": "CRO", "decision": "Which deals need attention this quarter?", "control_total": control,
            "out_dir": str(out), "template": None,
            # the samples answer the pre-build questions explicitly (src/tdb/app/api.py assess)
            "duplicate_policy": "last_row", "snapshot_complete": True}


def test_crm_export_routes_to_sales_pipeline_and_reconciles_on_open_pipeline(tmp_path: Path) -> None:
    src = _export(tmp_path)
    api = Api()
    info = api.inspect(str(src))
    assert info["ok"] and info["template"]["name"] == "sales_pipeline", info
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    assert roles == {"id": "Opportunity ID", "deal": "Opportunity Name", "customer": "Account Name",
                     "owner": "Opportunity Owner", "segment": "Segment", "stage": "Stage", "amount": "Amount",
                     "probability": "Probability (%)", "date": "Close Date", "created": "Created Date"}
    assert "open pipeline" in info["control_hint"]

    out = tmp_path / "out"
    ok = api.build(str(src), roles, _form(out, 8_238_750))
    assert ok["ok"], ok
    assert ok["reconciliation"]["status"] == "verified"
    assert ok["validation"]["ok"] and twb_validate.validate(build_dir(out) / "sales_pipeline.twb", csv_dir=build_dir(out))["ok"]
    kpis = {k["label"]: (k["value"], k["delta"]) for k in ok["kpis"]}
    assert kpis == {"Open pipeline": ("$8.24M", ""), "Weighted pipeline": ("$3.93M", ""),
                    "Win rate": ("26.0%", "▼ -641 bps vs prior 90 days · unfavorable"),
                    "Bookings": ("$1.39M", "▼ -52.8% vs prior 90 days · unfavorable")}
    copy = list(csv.DictReader((build_dir(out) / "pipeline_opps.csv").open(encoding="utf-8")))
    assert copy[0]["close_date"][4] == "-" and "," not in copy[0]["amount"]  # ISO dates, plain numbers
    assert len({r["opportunity_id"] for r in copy}) == len(copy)  # the repeated ID keeps one row
    assert api.build(str(src), roles, _form(tmp_path / "o2", 8_238_760))["reconciliation"]["status"] == "failed"


def test_export_with_only_the_required_columns_builds(tmp_path: Path) -> None:
    keep = ("opportunity_id", "stage", "amount", "close_date")
    rows = [{k: v for k, v in r.items() if k in keep} for r in csv.DictReader(SAMPLE.open(encoding="utf-8"))]
    src = _export(tmp_path, rows, "minimal.csv")
    api = Api()
    info = api.inspect(str(src))
    assert info["template"]["name"] == "sales_pipeline"
    ok = api.build(str(src), {r["role"]: r["column"] for r in info["roles"] if r["column"]}, _form(tmp_path / "o", None))
    assert ok["ok"] and ok["validation"]["ok"], ok
    copy = list(csv.DictReader((build_dir(tmp_path / "o") / "pipeline_opps.csv").open(encoding="utf-8")))
    assert {r["segment_norm"] for r in copy} == {"All deals"} and {r["owner_norm"] for r in copy} == {"Unassigned"}
    assert all(r["deal_label"] == r["opportunity_id"] for r in copy)  # no name or account: the ID labels the deal
    assert {r["prob"] for r in copy if r["stage_norm"] == "Proposal"} == {"0.6"}  # stage default probability


@pytest.mark.parametrize("example", sorted(EXAMPLES))
def test_every_example_routes_to_its_own_template_in_the_cli_and_the_app(example: str) -> None:
    csv_name, template = EXAMPLES[example]
    src = ROOT / "examples" / example / "input" / csv_name
    assert TL.match(src).name == template
    info = Api().inspect(str(src))
    assert info["ok"] and info["template"]["name"] == template


@pytest.mark.parametrize("example", OLDER)
def test_pipeline_headers_next_to_an_older_example_do_not_change_its_routing(example: str, tmp_path: Path) -> None:
    """Every pipeline-like header added as an empty column to an older example: it still goes to its own template."""
    csv_name, template = next(v for v in EXAMPLES.values() if v[1] == example)
    src = next(ROOT / "examples" / k / "input" / csv_name for k, v in EXAMPLES.items() if v[1] == example)
    rows = list(csv.reader(src.open(encoding="utf-8-sig")))
    extra = [h for h in PIPE_HEADERS if h not in rows[0]]
    dest = tmp_path / csv_name
    with dest.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([rows[0] + extra, *(r + [""] * len(extra) for r in rows[1:])])
    info = Api().inspect(str(dest))
    assert info["ok"] and info["template"]["name"] == template, info.get("template")


def test_pipeline_synonyms_leave_every_older_template_mapping_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """All pipeline-like headers next to each older template's own columns (dropped one at a time): the proposed
    mapping is the same with and without the pipeline synonyms."""
    def proposals() -> dict[str, dict[str, str]]:
        out = {}
        for name in OLDER:
            contract = A._contract(name)
            cols = list(contract["roles"].values())
            for drop in [None, *cols]:
                header = [c for c in cols if c != drop] + PIPE_HEADERS
                out[f"{name}|{drop or ''}"] = {r["role"]: r["column"] for r in
                                               A._propose(header, contract, A._required_columns(name)) if r["column"]}
        return out

    with_pipeline = proposals()
    monkeypatch.delitem(A.KIND_SYNONYMS, "pipeline")
    assert proposals() == with_pipeline


@pytest.mark.parametrize("example", sorted(EXAMPLES))
def test_every_example_builds_into_its_own_template_with_any_one_role_left_out(example: str, tmp_path: Path) -> None:
    """The proposed mapping builds into the example's own template, and with any one role left out the build either
    still lands there or names that template's own missing column."""
    csv_name, template = EXAMPLES[example]
    src = ROOT / "examples" / example / "input" / csv_name
    info = Api().inspect(str(src))
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    res = Api().build(str(src), roles, _form(tmp_path / "all", None))
    assert res["ok"] and res["template"] == template, res.get("error")
    own = A._contract(template)["roles"]
    for role in roles:
        res = Api().build(str(src), {r: c for r, c in roles.items() if r != role}, _form(tmp_path / role, None))
        if res["ok"]:
            assert res["template"] == template, (role, res["template"])
        else:
            assert f"({own[role]})" in res["error"], (role, res["error"])
