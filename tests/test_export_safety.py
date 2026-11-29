"""Phase 2: exports never overwrite, a failed export publishes nothing, concurrent builds never collide, and the
exported folder still validates after it is moved (relative data path)."""

from __future__ import annotations

import shutil
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from tdb import export, paths, twb_validate
from tdb.app.api import Api

CSV = paths.ROOT / "examples" / "sales_growth" / "input" / "sales_orders.csv"


def _build(api: Api, out: Path) -> dict[str, Any]:
    info = api.inspect(str(CSV))
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    return api.build(str(CSV), roles, {"audience": "CFO", "decision": "Where is growth?", "out_dir": str(out)})


def _visible(parent: Path) -> list[Path]:
    return sorted(p for p in parent.iterdir())


def test_existing_files_and_prior_builds_are_preserved(tmp_path: Path) -> None:
    out = tmp_path / "out folder"
    out.mkdir()
    mine = out / "sales_growth.twb"   # a file with the exact name the workbook has
    mine.write_text("my own workbook")
    (out / "handoff.md").write_text("my notes")
    api = Api()
    first, second = _build(api, out), _build(api, out)
    assert first["ok"] and second["ok"], (first, second)
    assert first["out_dir"] != second["out_dir"]
    assert mine.read_text() == "my own workbook" and (out / "handoff.md").read_text() == "my notes"
    assert Path(first["workbook"]).exists() and Path(second["workbook"]).exists()
    assert not [p for p in out.iterdir() if p.name.startswith(".tdb-staging")]  # no staging left behind


def test_failed_export_publishes_nothing_and_keeps_existing_files(tmp_path: Path,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "keep.txt").write_text("keep")
    monkeypatch.setattr(twb_validate, "validate", lambda *a, **k: {"ok": False, "checks": {"x": ["broken"]}, "info": {}})
    res = _build(Api(), out)
    assert res["ok"] is False and "validation" in res["error"]
    assert _visible(out) == [out / "keep.txt"] and (out / "keep.txt").read_text() == "keep"


def test_same_second_collision_gets_a_numbered_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixed = datetime(2026, 11, 29, 9, 0, 0)
    monkeypatch.setattr(export, "folder_name", lambda base, now=None: f"{base} {fixed:%Y-%m-%d %H%M%S}")
    api = Api()
    a, b = _build(api, tmp_path), _build(api, tmp_path)
    assert a["ok"] and b["ok"]
    assert Path(b["out_dir"]).name == Path(a["out_dir"]).name + " (2)"


def test_two_concurrent_builds_into_one_parent(tmp_path: Path) -> None:
    results: list[dict[str, Any]] = []
    threads = [threading.Thread(target=lambda: results.append(_build(Api(), tmp_path))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(r["ok"] for r in results), results
    folders = {r["out_dir"] for r in results}
    assert len(folders) == 2 and all(len(list(Path(f).iterdir())) == 3 for f in folders)


def test_moved_folder_still_resolves_its_data(tmp_path: Path) -> None:
    res = _build(Api(), tmp_path / "a")
    moved = shutil.move(res["out_dir"], tmp_path / "elsewhere with spaces")
    twb = next(Path(moved).glob("*.twb"))
    assert twb_validate.validate(twb, csv_dir=Path(moved), portable=True)["ok"]
    handoff = (Path(moved) / "handoff.md").read_text()
    assert str(paths.work_dir()) not in handoff and "/jobs/" not in handoff  # final names only, no job paths


def test_status_keeps_the_five_checks_apart(tmp_path: Path) -> None:
    res = _build(Api(), tmp_path)
    st = res["status"]
    assert list(st) == ["import", "reconciliation", "workbook", "rendering", "interaction"]
    assert st["import"]["state"] == "passed" and st["workbook"]["state"] == "passed"
    assert st["reconciliation"]["state"] == "not_run"  # no control total typed
    assert st["rendering"]["state"] in ("verified", "stale", "not_verified")
    assert "not been opened" in st["rendering"]["detail"]
