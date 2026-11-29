"""Drive the desktop app's Python API headless (no window)."""

from __future__ import annotations

import csv
import threading
from pathlib import Path
from typing import Any

import pytest

from helpers import build_dir
from tdb import twb_validate
from tdb.app.api import Api

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "examples" / "cash_close_review" / "input" / "cash_items.csv"
CASH_TOTAL = 210423.98  # close_status.csv cash_usd, equals the sum of amount_usd


def _form(out: Path, control: float | None = None) -> dict[str, Any]:
    return {"audience": "Cash application analyst", "decision": "Which payments do I review first?",
            "control_total": control, "out_dir": str(out), "template": None}


def _roles(info: dict[str, Any]) -> dict[str, str]:
    return {r["role"]: r["column"] for r in info["roles"] if r["column"]}


def _rewrite(tmp: Path, rename: dict[str, str], drop: tuple[str, ...] = ()) -> Path:
    dest = tmp / "in" / "payments.csv"
    dest.parent.mkdir()
    with CSV.open(newline="", encoding="utf-8-sig") as f, dest.open("w", newline="") as g:
        rows = list(csv.reader(f))
    keep = [i for i, h in enumerate(rows[0]) if h not in drop]
    with dest.open("w", newline="") as g:
        w = csv.writer(g)
        w.writerow([rename.get(rows[0][i], rows[0][i]) for i in keep])
        for r in rows[1:]:
            w.writerow([r[i] for i in keep])
    return dest


def test_inspect_example() -> None:
    info = Api().inspect(str(CSV))
    assert info["ok"] and info["rows"] == 58
    assert info["template"]["name"] == "finance_close" and info["no_fit_reason"] is None
    assert all(r["confidence"] == "exact" for r in info["roles"])
    assert {r["role"] for r in info["roles"] if r["required"]} >= {"id", "amount", "status"}


def test_build_verified_not_reconciled_failed(tmp_path: Path) -> None:
    api = Api()
    out = tmp_path / "out"
    ok = api.build(str(CSV), _roles(api.inspect(str(CSV))), _form(out, CASH_TOTAL))
    assert ok["ok"], ok
    assert ok["reconciliation"]["status"] == "verified"
    assert ok["validation"]["ok"] and ok["validation"]["summary"] == "PASSED"
    assert {p.name for p in build_dir(out).iterdir()} >= {"finance_close.twb", "cash_items.csv", "handoff.md"}
    assert twb_validate.validate(build_dir(out) / "finance_close.twb", csv_dir=build_dir(out))["ok"]
    assert "directory='.'" in (build_dir(out) / "finance_close.twb").read_text()  # relative: the folder can move
    assert any(k["label"] == "Cash received" and k["value"] == "$210,423.98" for k in ok["kpis"])

    none = api.build(str(CSV), _roles(api.inspect(str(CSV))), _form(tmp_path / "o2"))
    assert none["ok"] and none["reconciliation"]["status"] == "not_reconciled"

    bad = api.build(str(CSV), _roles(api.inspect(str(CSV))), _form(tmp_path / "o3", 1000.0))
    assert bad["ok"] and bad["reconciliation"]["status"] == "failed"


def test_synonym_headers(tmp_path: Path) -> None:
    src = _rewrite(tmp_path, {"amount_usd": "amount", "source_id": "payment_id", "cash_date": "date"})
    api = Api()
    info = api.inspect(str(src))
    by_role = {r["role"]: r for r in info["roles"]}
    assert by_role["amount"]["column"] == "amount" and by_role["amount"]["confidence"] == "synonym"
    assert by_role["id"]["column"] == "payment_id"
    assert info["template"] and info["template"]["name"] == "finance_close"
    res = api.build(str(src), _roles(info), _form(tmp_path / "out", CASH_TOTAL))
    assert res["ok"] and res["reconciliation"]["status"] == "verified", res
    with (build_dir(tmp_path / "out") / "cash_items.csv").open() as f:
        assert "amount_usd" in next(csv.reader(f))
    assert "amount" in src.read_text().splitlines()[0]  # original untouched
    assert twb_validate.validate(build_dir(tmp_path / "out") / "finance_close.twb", csv_dir=build_dir(tmp_path / "out"))["ok"]


def test_missing_required_column(tmp_path: Path) -> None:
    src = _rewrite(tmp_path, {}, drop=("amount_usd",))
    api = Api()
    info = api.inspect(str(src))
    assert info["ok"] and info["template"] is None and "amount_usd" in info["no_fit_reason"]
    res = api.build(str(src), _roles(info), _form(tmp_path / "out"))
    assert res["ok"] is False and "amount_usd" in res["error"]
    assert not (tmp_path / "out").exists()


def test_optional_column_missing_is_blank_with_warning(tmp_path: Path) -> None:
    src = _rewrite(tmp_path, {}, drop=("severity",))
    api = Api()
    res = api.build(str(src), _roles(api.inspect(str(src))), _form(tmp_path / "out"))
    assert res["ok"], res
    assert any("severity" in w for w in res["warnings"])


def test_never_raises_and_never_touches_the_original(tmp_path: Path) -> None:
    api = Api()
    assert api.inspect(str(tmp_path / "nope.csv"))["ok"] is False
    assert api.build(str(CSV), {}, {})["ok"] is False
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    own = src_dir / "cash_items.csv"
    own.write_text(CSV.read_text())
    before = own.read_bytes()
    res = api.build(str(own), _roles(api.inspect(str(own))), _form(src_dir, None))
    assert res["ok"], res  # the build goes into a new subfolder, so the CSV's own folder is a safe target
    assert own.read_bytes() == before and Path(res["out_dir"]).parent == src_dir


def test_build_from_worker_thread(tmp_path: Path) -> None:
    """pywebview calls the API off the main thread; the pipeline's signal handler must not break it."""
    api = Api()
    box: list[dict[str, Any]] = []
    t = threading.Thread(target=lambda: box.append(
        api.build(str(CSV), _roles(api.inspect(str(CSV))), _form(tmp_path / "out", CASH_TOTAL))))
    t.start()
    t.join()
    assert box[0]["ok"], box[0]


def test_dialogs_without_window() -> None:
    pytest.importorskip("webview")
    assert Api().pick_csv() == {"ok": False, "error": "cancelled"}


def test_open_in_tableau_prefers_desktop_then_falls_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tableau Public can open a .twb but not save it locally, so Desktop is asked for by bundle id first."""
    import subprocess

    from tdb.app import api as api_mod

    twb = tmp_path / "w.twb"
    twb.write_text("<workbook/>")
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_k: Any) -> None:
        calls.append(cmd)
        if "-b" in cmd and missing_desktop:
            raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(subprocess, "run", fake_run)
    missing_desktop = False
    assert Api().open_in_tableau(str(twb)) == {"ok": True}
    assert calls == [["open", "-b", api_mod.TABLEAU_DESKTOP_BUNDLE, str(twb)]]
    calls.clear()
    missing_desktop = True
    assert Api().open_in_tableau(str(twb)) == {"ok": True}
    assert calls[-1] == ["open", str(twb)]


def test_header_differing_only_in_case_and_spaces_counts_as_exact(tmp_path: Path) -> None:
    src = Path(__file__).resolve().parents[1] / "examples/cash_close_review/input/cash_items.csv"
    rows = list(csv.reader(src.open(encoding="utf-8-sig")))
    rows[0] = [h.replace("_", " ").title() for h in rows[0]]  # aging_bucket -> "Aging Bucket"
    f = tmp_path / "titled.csv"
    with f.open("w", newline="") as fh:
        csv.writer(fh).writerows(rows)
    info = Api().inspect(str(f))
    assert info["ok"] and info["template"], info
    assert {r["role"]: r["confidence"] for r in info["roles"]}["aging"] == "exact"


def _erp_export(tmp_path: Path) -> Path:
    """A cash export from another ERP: synonyms, title case, one role named so nothing recognises it."""
    src = Path(__file__).resolve().parents[1] / "examples/cash_close_review/input/cash_items.csv"
    rows = list(csv.reader(src.open(encoding="utf-8-sig")))
    rename = {"source_id": "Payment ID", "amount_usd": "Amount", "customer": "Payer Name",
              "match_tier": "Matching Method", "aging_bucket": "Aging Bucket", "age_days": "Days Open"}
    rows[0] = [rename.get(h, h) for h in rows[0]]
    f = tmp_path / "erp_cash_export.csv"
    with f.open("w", newline="") as fh:
        csv.writer(fh).writerows(rows)
    return f


def test_unrecognised_required_column_is_left_for_the_analyst_to_map(tmp_path: Path) -> None:
    f = _erp_export(tmp_path)
    info = Api().inspect(str(f))
    assert info["ok"] and info["template"] and info["no_fit_reason"] is None, info
    tier = next(r for r in info["roles"] if r["role"] == "tier")
    assert tier["confidence"] == "missing" and "Matching Method" in tier["candidates"]
    assert any("Match tier" in w for w in info["template"]["warnings"])

    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    unmapped = Api().build(str(f), roles, _form(tmp_path / "out_missing"))
    assert unmapped["ok"] is False

    roles["tier"] = "Matching Method"
    res = Api().build(str(f), roles, _form(tmp_path / "out"))
    assert res.get("ok") is not False and res["validation"]["ok"], res


def test_unrelated_csv_is_no_fit_not_a_stand_in(tmp_path: Path) -> None:
    f = tmp_path / "sales.csv"
    f.write_text("order_id,product,region,revenue,units\n1,Widget,West,120.5,3\n2,Gadget,East,80,1\n")
    info = Api().inspect(str(f))
    assert info["ok"] and info["template"] is None and info["no_fit_reason"], info


def test_text_in_a_numeric_column_is_a_plain_error(tmp_path: Path) -> None:
    f = _erp_export(tmp_path)
    info = Api().inspect(str(f))
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    roles["tier"] = "Matching Method"
    roles["amount"] = "Payer Name"
    roles["customer"] = "Amount"
    res = Api().build(str(f), roles, _form(tmp_path / "out"))
    assert res["ok"] is False and "Payer Name" in res["error"] and "number" in res["error"], res


def test_excel_formatted_amounts_are_accepted_and_written_plain(tmp_path: Path) -> None:
    src = Path(__file__).resolve().parents[1] / "examples/cash_close_review/input/cash_items.csv"
    rows = list(csv.reader(src.open(encoding="utf-8-sig")))
    i = rows[0].index("amount_usd")
    total = 0.0
    for n, r in enumerate(rows[1:]):
        v = float(r[i])
        total += v
        r[i] = f"${v:,.2f}" if n % 2 else f"{v:,.2f}"
    rows[1][i] = f"({float(rows[1][i].replace(',', '')):,.2f})"  # accounting negative
    total -= 2 * float(rows[1][i].strip("()").replace(",", ""))
    f = tmp_path / "excel.csv"
    with f.open("w", newline="") as fh:
        csv.writer(fh).writerows(rows)
    api = Api()
    info = api.inspect(str(f))
    res = api.build(str(f), {r["role"]: r["column"] for r in info["roles"] if r["column"]},
                    _form(tmp_path / "out", control=round(total, 2)))
    assert res.get("ok") is not False and res["validation"]["ok"], res
    assert res["reconciliation"]["status"] == "verified", res["reconciliation"]
    written = list(csv.DictReader((build_dir(tmp_path / "out") / "cash_items.csv").open()))
    assert all("$" not in r["amount_usd"] and "," not in r["amount_usd"] for r in written)
    assert written[0]["amount_usd"].startswith("-")


def test_parse_number_formats() -> None:
    from tdb.data import parse_number

    assert parse_number("$2,082.08") == 2082.08
    assert parse_number("(150.00)") == -150.0
    assert parse_number("") == 0.0
    with pytest.raises(ValueError):
        parse_number("Widget")
