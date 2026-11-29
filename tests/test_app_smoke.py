"""The packaging smoke module (tdb.app.smoke), run from source so it keeps working between app builds."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tdb.app import smoke

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "smoke"


def test_fixtures_cover_bom_unicode_and_formatted_amounts() -> None:
    cases = json.loads((FIXTURES / "cases.json").read_text(encoding="utf-8"))
    assert len({c["template"] for c in cases}) >= 3
    raw = {c["csv"]: (FIXTURES / c["csv"]).read_bytes() for c in cases}
    assert any(b.startswith(b"\xef\xbb\xbf") for b in raw.values())
    text = "".join(b.decode("utf-8-sig") for b in raw.values())
    assert "Café Müller GmbH" in text and "Zoë Ångström" in text
    assert '"$1,' in text and "(150.00)" in text


@pytest.mark.parametrize("cell, formatted", [("$1,234.50", True), ("(150.00)", True), ("1,234.50", True),
                                             ("-150.00", False), ("1234.50", False), ("Café (Berlin)", False)])
def test_formatted_amount_pattern(cell: str, formatted: bool) -> None:
    assert bool(smoke.FORMATTED_AMOUNT.match(cell)) is formatted


def test_smoke_from_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("TDB_WORK", str(tmp_path / "work"))  # main() overwrites it; monkeypatch restores it
    fixtures = tmp_path / "input files"
    shutil.copytree(FIXTURES, fixtures)
    report_path = tmp_path / "smoke report.json"
    code = smoke.main(["--fixtures", str(fixtures), "--out", str(tmp_path / "output folder"),
                       "--report", str(report_path), "--work", str(tmp_path / "work dir")])
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert code == 0, json.dumps(report, indent=1)[:3000]
    assert report["ok"] and not report["frozen"] and report["errors"] == []
    assert json.loads(capsys.readouterr().out)["ok"]
    for case in report["cases"]:
        assert all(v is True for v in case["checks"].values()), case["checks"]
        assert Path(case["workbook"]).is_file() and " " in case["workbook"]


def test_smoke_require_frozen_fails_from_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TDB_WORK", str(tmp_path / "work"))
    (tmp_path / "fx").mkdir()
    (tmp_path / "fx" / "cases.json").write_text("[]")
    assert smoke.main(["--fixtures", str(tmp_path / "fx"), "--out", str(tmp_path / "o"), "--require-frozen"]) == 1
