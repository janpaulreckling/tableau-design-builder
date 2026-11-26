"""Template library: matching, override, validator, palette, and the CLI's exit codes."""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tdb import paths, templates, twb_validate

ROOT = paths.ROOT
TEMPLATE = ROOT / "templates" / "finance_close.twb"
ITEMS = ROOT / "examples" / "cash_close_review" / "input" / "cash_items.csv"
NEUTRALS = {"#FFFFFF", "#0F172A", "#172033", "#334155", "#475569", "#64748B", "#94A3B8", "#CBD5E1",
            "#E5E7EB", "#F4F6F9", "#F4F6FA"}
ACCENT = "#D9531E"


def write_csv(path: Path, drop: tuple[str, ...] = (), status: str | None = None) -> Path:
    with ITEMS.open(newline="") as f:
        rows = list(csv.DictReader(f))
    cols = [c for c in rows[0] if c not in drop]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r | ({"status": status} if status else {}))
    return path


# --- matching -------------------------------------------------------------------------------

def test_cash_close_data_matches_finance_close() -> None:
    m = templates.match(ITEMS)
    assert m.name == "finance_close" and m.chosen_by == "auto" and not m.warnings
    assert "match_tier" in m.matched_required


def test_missing_required_column_fails_with_its_name(tmp_path: Path) -> None:
    csv_path = write_csv(tmp_path / "cash_items.csv", drop=("match_tier",))
    with pytest.raises(templates.TemplateError, match="match_tier"):
        templates.match(csv_path)
    with pytest.raises(templates.TemplateError, match="match_tier"):
        templates.match(csv_path, override="finance_close")


def test_unknown_override_lists_available_templates() -> None:
    with pytest.raises(templates.TemplateError, match="available: .*finance_close"):
        templates.match(ITEMS, override="nope")


def test_ranking_prefers_full_required_then_optional_coverage(tmp_path: Path) -> None:
    manifest = tmp_path / "templates.yaml"
    manifest.write_text(yaml.safe_dump({"templates": {
        "narrow": {"file": "n.twb", "dashboard": "D", "required": ["amount_usd"], "optional": ["nope_1", "nope_2"]},
        "rich": {"file": "r.twb", "dashboard": "D", "required": ["amount_usd"], "optional": ["status", "customer"]},
        "impossible": {"file": "i.twb", "dashboard": "D", "required": ["budget_usd"], "optional": []},
    }}))
    m = templates.match(ITEMS, manifest=manifest)
    assert m.name == "rich"
    assert [r["name"] for r in m.ranking] == ["rich", "narrow", "impossible"]
    assert templates.match(ITEMS, override="narrow", manifest=manifest).chosen_by == "override"


def test_unexpected_status_values_warn(tmp_path: Path) -> None:
    m = templates.match(write_csv(tmp_path / "cash_items.csv", status="open"))
    assert m.warnings and "charts would be empty" in m.warnings[0]


# --- validator ------------------------------------------------------------------------------

def broken_copy(tmp_path: Path, old: str, new: str, count: int = 1) -> Path:
    shutil.copy(ITEMS, tmp_path / "cash_items.csv")
    text = TEMPLATE.read_text(encoding="utf-8")
    assert old in text, old
    p = tmp_path / "broken.twb"
    p.write_text(text.replace(old, new, count), encoding="utf-8")
    return p


def test_template_passes_validation() -> None:
    r = twb_validate.validate(TEMPLATE, csv_dir=ITEMS.parent, portable=True)
    assert r["ok"], twb_validate.summary(r)


@pytest.mark.parametrize("old,new,check", [
    ("datatype='real' name='[amount_usd]'", "datatype='money' name='[amount_usd]'", "datatypes_valid"),
    ("<column datatype='string' name='source_id' ordinal", "<column datatype='int' name='source_id' ordinal",
     "datatypes_valid"),  # the text connection's column list, not the datasource column
    ("name='[match_tier]'", "name='[match_tier_x]'", "fields_in_csv"),
    ("<connection class='textscan' directory='.'", "<connection class='textscan' directory='/Users/x'", "portable_paths"),
])
def test_validator_catches_broken_workbooks(tmp_path: Path, old: str, new: str, check: str) -> None:
    p = broken_copy(tmp_path, old, new)
    if check == "fields_in_csv":  # rename every reference so the field really is unknown to the CSV
        p.write_text(TEMPLATE.read_text().replace("[match_tier]", "[match_tier_x]")
                     .replace(":match_tier:", ":match_tier_x:"))
    if check == "portable_paths":
        r = twb_validate.validate(p, csv_dir=tmp_path, portable=True)
    else:
        r = twb_validate.validate(p, portable=True)
    assert not r["ok"] and r["checks"][check] is not True


def test_validator_catches_unbalanced_formula(tmp_path: Path) -> None:
    # a formula with a function call outside any string literal, e.g. SUM([amount_usd])
    m = re.search(r"<calculation class='tableau' formula='[^']*SUM\(\[[^']*'", TEMPLATE.read_text())
    assert m
    p = broken_copy(tmp_path, m.group(0), m.group(0).replace("SUM(", "SUM((", 1))
    r = twb_validate.validate(p, portable=True)
    assert r["checks"]["formulas_balanced"] is not True


def test_validator_catches_overlapping_zones(tmp_path: Path) -> None:
    # move the 'Exception queue' card (zone 9) onto the 'Unmatched cash aging' card (zone 10)
    text = TEMPLATE.read_text()
    m = re.search(r'<zone x="(\d+)" y="(\d+)" (w="\d+" h="\d+" id="9" )', text)
    n = re.search(r'<zone x="(\d+)" y="(\d+)" w="\d+" h="\d+" id="10" ', text)
    assert m and n
    p = broken_copy(tmp_path, m.group(0), f'<zone x="{n.group(1)}" y="{n.group(2)}" {m.group(3)}')
    r = twb_validate.validate(p, portable=True)
    assert r["checks"]["no_overlaps"] is not True


# --- design rules ---------------------------------------------------------------------------

def test_template_uses_one_accent_colour() -> None:
    colours = {h.upper() for h in re.findall(r"#[0-9A-Fa-f]{6}\b", TEMPLATE.read_text())}
    assert colours - NEUTRALS == {ACCENT}, colours - NEUTRALS


def test_template_has_no_dataset_specific_text() -> None:
    text = re.sub(r"source-build='[^']*'", "", TEMPLATE.read_text())  # Tableau's build number is not data
    for s in ("November", "Nov ", "Northwind", "/Users/", "View 14", "58 ", "2026"):
        assert s not in text, s


# --- CLI --------------------------------------------------------------------------------------

def tdb(*args: str, work: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "tdb.cli", *args], capture_output=True, text=True,
                          cwd=ROOT, env={**os.environ, "TDB_WORK": str(work)}, timeout=120)


def test_cli_unknown_template_exits_nonzero(tmp_path: Path) -> None:
    r = tdb("run", "briefs/cash_recon_review_analyst.yaml", "--template", "nope", "--foreground", work=tmp_path)
    assert r.returncode != 0 and "available: " in r.stderr and "finance_close" in r.stderr


def run_on_csv(tmp_path: Path, drop: tuple[str, ...] = (), bom: bool = False) -> subprocess.CompletedProcess[str]:
    """Run the auto pipeline against a copy of the example CSV pointed at by a temp dataset contract."""
    data = tmp_path / "data"
    items = write_csv(data / "cash_items.csv", drop=drop)
    if bom:
        items.write_bytes(b"\xef\xbb\xbf" + items.read_bytes())
    shutil.copy(ITEMS.parent / "close_status.csv", data / "close_status.csv")
    ds = tmp_path / "datasets" / "variant.yaml"
    ds.parent.mkdir()
    ds.write_text((ROOT / "datasets" / "cash_recon.yaml").read_text()
                  .replace("primary_source: ~/vibecode/cash-reconciliation-engine/bi", f"primary_source: {data}")
                  .replace("fallback_source: fixtures/demo_cash", f"fallback_source: {ROOT / 'fixtures' / 'demo_cash'}"))
    return tdb("run", "briefs/cash_recon_review_analyst.yaml", "--dataset", str(ds), "--mode", "auto",
               "--foreground", work=tmp_path / "work")


@pytest.mark.parametrize("col", ["match_tier", "source", "cash_date", "exception_code"])
def test_cli_dataset_missing_column_exits_nonzero_with_its_name(tmp_path: Path, col: str) -> None:
    """A missing column fails the job with a message naming it, never a bare KeyError."""
    r = run_on_csv(tmp_path, drop=(col,))
    assert r.returncode != 0
    assert col in r.stdout and "KeyError" not in r.stdout + r.stderr, r.stdout + r.stderr


def test_cli_csv_with_byte_order_mark_still_matches(tmp_path: Path) -> None:
    """Excel's 'CSV UTF-8' export starts with a BOM; the first column must still be recognised."""
    r = run_on_csv(tmp_path, bom=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_validation_failure_stops_the_job(tmp_path: Path) -> None:
    """A template that fails validation must not reach handoff_ready."""
    from tdb import handoff, jobs

    broken = tmp_path / "finance_close.twb"
    broken.write_text(TEMPLATE.read_text().replace("datatype='integer' name='[age_days]'",
                                                   "datatype='int' name='[age_days]'"))
    assert "datatype='int' name='[age_days]'" in broken.read_text()
    job = tmp_path / "job"
    job.mkdir()
    match = templates.match(ITEMS).to_dict() | {"path": str(broken)}
    (job / "analysis.json").write_text(json.dumps({"template": match, "data_source": str(ITEMS.parent)}))
    jobs.write_status(job, state="building")
    with pytest.raises(RuntimeError, match="validation failed"):
        handoff.build_native(job)
    assert json.loads((job / "status.json").read_text())["state"] != "handoff_ready"
    assert (job / "tableau" / "handoff.json").exists()  # diagnostics are still written


# --- aging buckets --------------------------------------------------------------------------

def test_every_contract_aging_bucket_is_coloured_and_ordered() -> None:
    """A bucket without a colour map is drawn in Tableau's default palette and sorted alphabetically."""
    order = yaml.safe_load((ROOT / "datasets" / "cash_recon.yaml").read_text())["aging_order"]
    text = TEMPLATE.read_text()
    encodings = re.findall(r"<encoding attr='color' field='[^']*aging_bucket:nk\]' type='palette'>(.*?)</encoding>", text, re.S)
    sorts = re.findall(r"<sort class='manual' column='[^']*aging_bucket:nk\][^>]*><dictionary>(.*?)</dictionary>", text, re.S)
    assert encodings and sorts
    for enc in encodings:
        colours = dict((b, c.upper()) for c, b in re.findall(r"<map to='(#\w+)'><bucket>&quot;([^&]*)&quot;", enc))
        assert set(order) <= set(colours), set(order) - set(colours)
        for bucket in order:  # past the 7-day SLA -> accent, inside it -> gray
            past_sla = bucket not in ("0-3 days", "4-7 days")
            assert (colours[bucket] == ACCENT) == past_sla, (bucket, colours[bucket])
    for s in sorts:
        listed = re.findall(r"&quot;([^&]*)&quot;", s)
        assert [b for b in listed if b in order] == order


def test_fixture_with_15_30_bucket_matches_without_warning() -> None:
    m = templates.match(ROOT / "fixtures" / "demo_cash" / "cash_items.csv")
    assert m.name == "finance_close" and not m.warnings, m.warnings


def test_unknown_aging_bucket_warns(tmp_path: Path) -> None:
    src = write_csv(tmp_path / "in.csv")
    rows = list(csv.DictReader(src.open()))
    rows[0]["aging_bucket"] = "60+ days"
    out = tmp_path / "cash_items.csv"
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    m = templates.match(out)
    assert any("60+ days" in w and "default colours" in w for w in m.warnings), m.warnings


def test_validator_rejects_dropdown_filter_cards(tmp_path: Path) -> None:
    """A checkdropdown filter card renders as a clipped checkbox list on Tableau Public; every template must avoid it."""
    for name in ("finance_close", "sales_growth", "finance_variance"):
        assert twb_validate.validate(ROOT / "templates" / f"{name}.twb")["checks"]["no_dropdown_filters"] is True
    p = broken_copy(tmp_path, '<zone x="62344" y="1628"',
                    '<zone mode="checkdropdown" param="[federated.cash].[none:status:nk]" x="62344" y="1628"')
    r = twb_validate.validate(p, portable=True)
    assert not r["ok"] and r["checks"]["no_dropdown_filters"] == ["[federated.cash].[none:status:nk]"]


@pytest.mark.parametrize("name", ["sales_growth", "finance_variance"])
def test_bar_labels_are_never_culled(name: str) -> None:
    """Tableau Public dropped some bar labels; every label-showing mark rule also sets mark-labels-mode='all'."""
    text = (ROOT / "templates" / f"{name}.twb").read_text()
    for rule in re.findall(r"<style-rule element='mark'>.*?</style-rule>", text, flags=re.S):
        if "mark-labels-cull" in rule:
            assert "attr='mark-labels-mode' value='all'" in rule


def test_validator_rejects_static_mark_colour_over_a_palette(tmp_path: Path) -> None:
    """A static <format attr='color'> on marks overrides the colour encoding; every bar would get one colour."""
    for name in ("finance_close", "sales_growth", "finance_variance"):
        assert twb_validate.validate(ROOT / "templates" / f"{name}.twb")["checks"]["no_static_colour_override"] is True
    text = TEMPLATE.read_text()
    i = text.find("<color column=")
    j = text.find("<style-rule element='mark'>", i)
    k = text.find("</panes>", i)
    assert i > 0 and 0 < j < k  # a pane with a colour encoding and its own mark style rule
    rule = "<style-rule element='mark'>"
    p = tmp_path / TEMPLATE.name
    p.write_text(text[:j] + rule + "<format attr='color' value='#D9531E' />" + text[j + len(rule):])
    for f in (ROOT / "examples").glob("cash_close_review/output/tableau/*.csv"):
        (tmp_path / f.name).write_bytes(f.read_bytes())
    r = twb_validate.validate(p)
    assert r["checks"]["no_static_colour_override"] not in (True, [])


def test_validator_rejects_undeclared_fields_and_kpi_cards_in_filter_actions(tmp_path: Path) -> None:
    """Both rules were learned in Desktop: an undeclared field blanks a sheet; a filtered KPI card moves the headline."""
    for name in ("finance_close", "sales_growth", "finance_variance", "ops_sla"):
        c = twb_validate.validate(ROOT / "templates" / f"{name}.twb")["checks"]
        assert c["fields_declared"] is True and c["kpi_cards_never_filtered"] is True, name
    p = broken_copy(tmp_path, "value='Match rate by tier,KPI rate,", "value='Match rate by tier,")
    r = twb_validate.validate(p, portable=True)
    assert not r["ok"] and r["checks"]["kpi_cards_never_filtered"] == ["Filter from Match rate by tier: filters KPI rate"]
    p = broken_copy(tmp_path, "<encodings><text column='[federated.cash].[Multiple Values]' />",
                    "<encodings><text column='[federated.cash].[not_declared]' />")
    assert twb_validate.validate(p, portable=True)["checks"]["fields_declared"] == ["Tooltip_Open_Items: not_declared"]
