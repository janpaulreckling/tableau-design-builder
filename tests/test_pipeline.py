from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import time
from pathlib import Path

import pytest

from tdb import brief as B
from tdb import data as D
from tdb import designs as G
from tdb import handoff, jobs, paths, references

ROOT = paths.ROOT
DATASET = ROOT / "datasets" / "cash_recon.yaml"
BRIEFS = ROOT / "briefs"


@pytest.fixture(autouse=True)
def isolated_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("TDB_WORK", str(tmp_path / "work"))
    return tmp_path / "work"


@pytest.fixture
def v8_dataset(tmp_path: Path) -> Path:
    """The dataset config with the template pinned to fixtures/close_v8.twb.

    The design-A build tests check how the builder rewrites a known dashboard (its 'Cash flow by
    step' chart, the 'KPI tiles: no selection' action, the styled root container). The live
    template in cash-reconciliation-engine moves on (v9 is a different layout), so these tests
    pin the v8 copy instead of following it.
    """
    text = DATASET.read_text() + (f"tableau_template:\n  path: {ROOT / 'fixtures' / 'close_v8.twb'}\n"
                                  "  permission: test fixture\n  dashboard: Close dashboard\n")
    text = text.replace("fallback_source: fixtures/demo_cash", f"fallback_source: {ROOT / 'fixtures' / 'demo_cash'}")
    p = tmp_path / "datasets" / "cash_recon_v8.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def run_job(brief: str, mode: str = "compare", fixture: bool = False, dataset: Path = DATASET) -> Path:
    job_id = jobs.submit(BRIEFS / brief, dataset, mode, force_fixture=fixture, foreground=True)
    d = jobs.job_dir(job_id)
    st = jobs.read_status(d)
    assert st["state"] in ("awaiting_choice", "handoff_ready"), st
    return d


def metric_spans(html: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for key, val in re.findall(r'data-metric="([^"]+)" data-value="([^"]+)"', html):
        out.setdefault(key, set()).add(val)
    return out


def test_three_previews_render_and_differ_structurally() -> None:
    d = run_job("cash_recon_review_analyst.yaml")
    spec = json.loads((d / "designs.json").read_text())
    kinds = {}
    for k in "ABC":
        html = (d / f"preview_{k}.html").read_text()
        assert html.startswith("<!doctype html>") and "</html>" in html
        assert "HTML PREVIEW" in html and "TABLEAU RENDERING: UNVERIFIED" in html
        assert "http://" not in html.split("<body>")[1].split('id="tdb-metrics"')[0].replace(
            "https://", "")  # no remote assets in the canvas
        views = re.findall(r'data-view="([^"]+)" data-kind="([^"]+)"', html)
        assert len(views) >= 3
        kinds[k] = [v[1] for v in views]
    assert len({tuple(v) for v in kinds.values()}) == 3
    assert spec["distinctness"]["ok"]
    doms = {x["dominant_kind"] for x in spec["designs"]}
    drills = {x["drill_model"] for x in spec["designs"]}
    assert len(doms) == 3 and len(drills) == 3


def test_recoloured_clone_is_rejected() -> None:
    a, b, c = G.base_designs()
    clone = copy.deepcopy(a)
    clone.key, clone.name = "D", "Review queue (teal)"
    clone.style = {"series": "#1baf7a", "accent": "#e87ba4"}
    rep = G.check_distinct([a, b, c, clone])
    assert not rep.ok
    assert any("D rejected vs A: same structure" in r for r in rep.rejected)


def test_new_question_but_same_dominant_and_drill_is_rejected() -> None:
    a, b, c = G.base_designs()
    variant = copy.deepcopy(a)
    variant.key, variant.main_question = "D", "How much cash is waiting?"
    rep = G.check_distinct([a, variant])
    assert not rep.ok


def test_metrics_reconcile_across_previews() -> None:
    d = run_job("cash_recon_review_analyst.yaml")
    ver = json.loads((d / "verification.json").read_text())
    assert ver["ok"], ver["problems"]
    merged: dict[str, set[str]] = {}
    for k in "ABC":
        for key, vals in metric_spans((d / f"preview_{k}.html").read_text()).items():
            merged.setdefault(key, set()).update(vals)
    assert merged, "previews show no tagged metrics"
    for key, vals in merged.items():
        assert len(vals) == 1, f"{key} shows different values across previews: {vals}"
    vd = D.load(DATASET)
    assert not vd.issues
    assert vd.metrics["review_usd"].provenance == "derived+reconciled"


@pytest.mark.parametrize("brief,expected,profile", [
    ("cash_recon_review_analyst.yaml", "A", "operator"),
    ("cash_recon_executive.yaml", "B", "executive"),
    ("cash_recon_rules_owner.yaml", "C", "diagnostic"),
])
def test_recommendation_follows_audience(brief: str, expected: str, profile: str) -> None:
    vd = D.load(DATASET)
    ba = B.analyse(B.load_brief(BRIEFS / brief), vd)
    designs = G.base_designs()
    G.enforce_data_support(designs, vd)
    rec = G.recommend(designs, ba)
    assert ba.profile == profile
    assert rec.key == expected
    assert rec.sentence.count(".") <= 2  # one sentence


def test_unsupported_asks_are_flagged_not_invented() -> None:
    vd = D.load(DATASET)
    ba = B.analyse(B.load_brief(BRIEFS / "cash_recon_executive.yaml"), vd)
    flagged = {w.text: w.reason for w in ba.unsupported}
    assert "trend vs prior month" in flagged and "period" in flagged["trend vs prior month"]
    designs = G.base_designs()
    G.enforce_data_support(designs, vd)
    a = designs[0]
    assert all(i.target != "erp_invoice" for i in a.interactions)
    assert any("invoice_id" in x for x in a.dropped_interactions)


def test_second_run_reuses_cached_references(tmp_path: Path) -> None:
    first = references.process_all(cache=tmp_path / "c")
    second = references.process_all(cache=tmp_path / "c")
    assert first.misses == len(first.notes) and first.hits == 0
    assert second.hits == len(second.notes) and second.misses == 0
    assert [n["id"] for n in first.notes] == [n["id"] for n in second.notes]


def test_retrieval_explains_selection() -> None:
    vd = D.load(DATASET)
    ba = B.analyse(B.load_brief(BRIEFS / "cash_recon_review_analyst.yaml"), vd)
    notes = references.process_all().notes
    for design in G.base_designs():
        picked = references.retrieve(notes, design, ba)
        assert picked and all(p["reasons"] for p in picked)


def test_library_seed_is_attributable() -> None:
    lib = [e for e in references.load_library() if e.get("kind") == "url"]
    assert len(lib) >= 6
    assert all(e["inspected"] and e["source_url"].startswith("https://") and e["creator"] for e in lib)
    required = {"audience", "decision", "focal_point", "layout", "chart_choices", "color_semantics",
                "interaction_pattern", "useful_because", "fits_poorly_when", "terms"}
    assert all(required <= set(e) for e in lib)
    creators = {e["creator"].split(" (")[0].split(",")[0] for e in lib}
    assert len(creators) >= 4


def test_fixture_is_labelled() -> None:
    d = run_job("cash_recon_review_analyst.yaml", fixture=True)
    html = (d / "preview_A.html").read_text()
    assert "DEMO FIXTURE" in html
    assert json.loads((d / "verification.json").read_text())["ok"]


def test_summary_mismatch_is_reported(tmp_path: Path) -> None:
    fx = tmp_path / "fx"
    shutil.copytree(ROOT / "fixtures" / "demo_cash", fx)
    p = fx / "close_status.csv"
    p.write_text(p.read_text().replace(",9375.75,", ",9999.99,"))
    cfg = (DATASET.read_text().replace("fixtures/demo_cash", str(fx)))
    ds = tmp_path / "datasets" / "x.yaml"
    ds.parent.mkdir()
    ds.write_text(cfg)
    vd = D.load(ds, force_fixture=True)
    assert any(i.startswith("cash_usd") for i in vd.issues)


def test_cancel_stops_job() -> None:
    job_id = jobs.new_job_id()
    d = paths.jobs_dir() / job_id
    d.mkdir(parents=True)
    shutil.copy(BRIEFS / "cash_recon_review_analyst.yaml", d / "brief.yaml")
    (d / "request.json").write_text(json.dumps({"brief": "x", "dataset": str(DATASET), "mode": "compare",
                                                "force_fixture": False}))
    jobs.write_status(d, job_id=job_id, state="queued")
    (d / "CANCEL").touch()
    jobs.run(d)
    assert jobs.read_status(d)["state"] == "cancelled"
    assert not (d / "preview_A.html").exists()


def test_background_job_completes_detached() -> None:
    job_id = jobs.submit(BRIEFS / "cash_recon_review_analyst.yaml", DATASET, "compare")
    d = jobs.job_dir(job_id)
    deadline = time.time() + 60
    while jobs.read_status(d)["state"] in ("queued", "running") and time.time() < deadline:
        time.sleep(0.1)
    st = jobs.read_status(d)
    assert st["state"] == "awaiting_choice", (d / "job.log").read_text()
    assert st["pid"]
    assert (d / "compare.html").exists() and (d / "job.log").exists()


def test_auto_mode_delivers_matched_template_and_never_touches_it() -> None:
    tpl = ROOT / "templates" / "finance_close.twb"
    before = hashlib.sha256(tpl.read_bytes()).hexdigest()
    d = run_job("cash_recon_executive.yaml", mode="auto")
    st = jobs.read_status(d)
    assert st["state"] == "handoff_ready" and st["chosen"] == "template"
    assert st["tableau_rendering"] == "UNVERIFIED"
    an = json.loads((d / "analysis.json").read_text())
    assert an["template"]["name"] == "finance_close" and an["template"]["chosen_by"] == "auto"
    hj = json.loads((d / "tableau" / "handoff.json").read_text())
    assert hj["validation"]["ok"], hj["validation_summary"]
    assert Path(hj["working_copy"]).exists() and Path(hj["working_copy"]) != tpl
    assert "UNVERIFIED" in (d / "tableau" / "handoff.md").read_text()
    assert hashlib.sha256(tpl.read_bytes()).hexdigest() == before


def test_choose_other_design_rebuilds_handoff() -> None:
    d = run_job("cash_recon_review_analyst.yaml")
    r = handoff.build(d, "C")
    assert r["design"]["key"] == "C"
    assert jobs.read_status(d)["chosen"] == "C"


def test_layout_build_into_working_copy(v8_dataset: Path) -> None:
    from xml.etree import ElementTree as ET

    tpl = ROOT / "fixtures" / "close_v8.twb"
    before = hashlib.sha256(tpl.read_bytes()).hexdigest()
    d = run_job("cash_recon_review_analyst.yaml", dataset=v8_dataset)
    r = handoff.build(d, "A")
    lb = r["layout_build"]
    assert lb, r["auto_generation"]
    assert "PASSED" in r["auto_generation"]
    assert all(v is True for k, v in lb["checks"].items() if k not in ("floating_zones", "canvas_px"))
    assert hashlib.sha256(tpl.read_bytes()).hexdigest() == before
    wc = Path(r["working_copy"]).read_text()
    root = ET.fromstring(wc.encode())
    dash = next(x for x in root.iter("dashboard") if x.get("name") == "Close dashboard")
    rz = dash.find("zones/zone")
    assert rz is not None and rz.find("zone-style") is not None  # container style survives
    placed = {z.get("name") for z in dash.iter("zone") if z.get("name")}
    assert {p["sheet"] for p in lb["placed"]} == placed
    assert "directory='.'" not in wc


def test_queue_sorted_by_severity_then_age(v8_dataset: Path) -> None:
    d = run_job("cash_recon_review_analyst.yaml", dataset=v8_dataset)
    r = handoff.build(d, "A")
    wc = Path(r["working_copy"]).read_text()
    ws = re.search(r"<worksheet name='Action_Table'>.*?</worksheet>", wc, re.S)
    assert ws
    rows = re.search(r"<rows>(.*?)</rows>", ws.group(0))
    assert rows and rows.group(1).startswith("[federated.cash].[none:Calc_sev_rank:nk]")
    sorts = re.findall(r"<sort class='computed' column='([^']*)' direction='DESC' using='([^']*)'", ws.group(0))
    dims = [x.strip() for x in rows.group(1).split("/")][1:]
    assert {c for c, _ in sorts} == set(dims)
    assert all(u.endswith("max:age_days:qk]") for _, u in sorts)
    assert "<column-instance column='[age_days]' derivation='Max'" in ws.group(0)
    assert wc.count("name='[Calc_sev_rank]'") == 2  # datasource + worksheet dependency
    assert "Sorted by severity, then oldest first" in wc
    assert "fixed-size=\"64\"" in wc  # two-line queue header is not clipped
    assert "[none:Calc_status_short:nk]" in rows.group(1) and "[none:Calc_ref:nk]" in rows.group(1)
    assert "[none:source_id:nk]" not in rows.group(1)
    assert "<lod column='[federated.cash].[none:source_id:nk]' />" in ws.group(0)  # review-app link keeps its field


def test_filter_actions_pass_only_their_own_dimension(v8_dataset: Path) -> None:
    d = run_job("cash_recon_review_analyst.yaml", dataset=v8_dataset)
    r = handoff.build(d, "A")
    wc = Path(r["working_copy"]).read_text()
    for sheet, field in [("Exception queue by reason", "exception_reason"), ("Unmatched cash aging", "aging_bucket")]:
        act = re.search(rf"<action [^>]*>(?:(?!</action>).)*worksheet='{re.escape(sheet)}'.*?</action>", wc, re.S)
        assert act, sheet
        assert "special-fields' value='all'" not in act.group(0)
        assert f"%5B{field}%5D~s0=&lt;[{field}]~na&gt;" in act.group(0)


def test_filter_actions_target_only_the_queue(v8_dataset: Path) -> None:
    d = run_job("cash_recon_review_analyst.yaml", dataset=v8_dataset)
    r = handoff.build(d, "A")
    wc = Path(r["working_copy"]).read_text()
    placed = [p["sheet"] for p in r["layout_build"]["placed"]]
    assert "Cash flow by step" not in placed
    assert "worksheet='Cash flow by step'" not in wc  # its action left with the chart
    for sheet in ("Exception queue by reason", "Unmatched cash aging"):
        act = re.search(rf"<action [^>]*>(?:(?!</action>).)*worksheet='{re.escape(sheet)}'.*?</action>", wc, re.S)
        assert act, sheet
        exc = re.search(r"<param name='exclude' value='([^']*)' />", act.group(0))
        assert exc and set(exc.group(1).split(",")) == set(placed) - {"Action_Table"}, sheet
    assert "<action caption='KPI tiles: no selection'" in wc  # multi-source trick untouched
    assert "in the review app' name=" in wc  # URL action untouched
