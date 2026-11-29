"""Shared test helpers."""

from __future__ import annotations

from pathlib import Path


def build_dir(parent: Path) -> Path:
    """The one build folder an app build created under `parent` (src/tdb/export.py: a new folder per build)."""
    dirs = [p for p in parent.iterdir() if p.is_dir() and not p.name.startswith(".")]
    assert len(dirs) == 1, dirs
    return dirs[0]
