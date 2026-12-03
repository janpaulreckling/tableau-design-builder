"""Frozen-app work folder: a bundled run must write under Application Support, never inside the .app."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tdb.app import window


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Set then delete so monkeypatch records and restores the original state of both variables.
    for name in ("TDB_HOME", "TDB_WORK"):
        monkeypatch.setenv(name, "placeholder")
        monkeypatch.delenv(name)


def test_not_frozen_leaves_environment_alone(clean_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    window.prepare_frozen_env()
    import os

    assert "TDB_WORK" not in os.environ and "TDB_HOME" not in os.environ


def test_frozen_work_folder_is_in_application_support(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import os

    bundle = tmp_path / "Tableau Design Builder.app" / "Contents" / "Frameworks"
    home = tmp_path / "home"
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("HOME", str(home))

    window.prepare_frozen_env()

    work = Path(os.environ["TDB_WORK"])
    assert work == home / "Library" / "Application Support" / window.TITLE / "work"
    assert work.is_dir()
    assert Path(os.environ["TDB_HOME"]) == bundle
    # Nothing may land inside the signed bundle.
    assert not str(work).startswith(str(bundle.parent))


def test_explicit_work_folder_wins(clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import os

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    monkeypatch.setenv("TDB_WORK", str(tmp_path / "chosen"))
    window.prepare_frozen_env()
    assert os.environ["TDB_WORK"] == str(tmp_path / "chosen")
