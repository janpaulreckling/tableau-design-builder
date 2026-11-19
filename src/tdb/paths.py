"""Filesystem locations. Everything the tool writes lives under work/ (git-ignored)."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("TDB_HOME", Path(__file__).resolve().parents[2]))


def work_dir() -> Path:
    return Path(os.environ.get("TDB_WORK", ROOT / "work"))


def jobs_dir() -> Path:
    return work_dir() / "jobs"


def cache_dir() -> Path:
    return work_dir() / "cache" / "references"


def library_file() -> Path:
    return Path(os.environ.get("TDB_LIBRARY", ROOT / "library" / "references.yaml"))


def resolve(path: str, base: Path = ROOT) -> Path:
    p = Path(os.path.expanduser(path))
    return p if p.is_absolute() else (base / p).resolve()
