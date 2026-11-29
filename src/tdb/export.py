"""Safe export of a finished build into the analyst's output folder.

Every build gets its own new folder ("<template> - <file> <date time>"); nothing that already exists is ever
overwritten, replaced or deleted. The files are written to a hidden staging folder inside the chosen parent folder
(same disk, so the final step is an atomic rename), the workbook is validated there against the copy it reads, and
only then is the staging folder renamed to its final name. A failure removes the staging folder and leaves every
existing file and earlier build untouched. Two builds at the same second get "(2)", "(3)" ... instead of colliding.

The workbook's text connection is relative ('.'): the workbook and its CSV travel together, so the whole folder can be
moved or zipped. Tableau resolves a relative CSV path from the workbook's own folder.
"""

from __future__ import annotations

import errno
import os
import re
import shutil
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from . import twb_validate


class ExportError(RuntimeError):
    """The staged output failed a check; nothing was published."""


def folder_name(base: str, now: datetime | None = None) -> str:
    safe = re.sub(r"[^\w\- .()]+", "_", base).strip(" ._")[:80] or "build"
    return f"{safe} {(now or datetime.now()):%Y-%m-%d %H%M%S}"


def _claim(stage: Path, parent: Path, name: str) -> Path:
    """Rename `stage` to the first free name. An existing path is never replaced (os.rename refuses a non-empty
    directory with ENOTEMPTY/EEXIST, which is what a concurrent build's folder always is)."""
    for i in range(1, 1000):
        cand = parent / (name if i == 1 else f"{name} ({i})")
        if cand.exists():
            continue
        try:
            os.rename(stage, cand)
        except OSError as exc:
            if exc.errno in (errno.EEXIST, errno.ENOTEMPTY):
                continue
            raise
        return cand
    raise ExportError(f"No free folder name for '{name}' in {parent}.")


def publish(parent: Path, base: str, writers: dict[str, Callable[[Path], object]], workbook: str,
            finalize: Callable[[Path, dict[str, Any]], dict[str, str]],
            protect: tuple[Path, ...] = ()) -> dict[str, Any]:
    """Write `writers` (file name -> function writing that file) into a staging folder, validate `workbook` there,
    add the text files `finalize(stage, validation)` returns (handoff.md ...), then publish under a new name.
    `protect` lists inputs (the analyst's CSV) that must not be inside the folder being written."""
    parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".tdb-staging-", dir=parent))
    try:
        for p in protect:
            if p.resolve().parent == stage.resolve():
                raise ExportError(f"{p} would be inside the build folder.")
        for fname, write in writers.items():
            write(stage / fname)
        check = twb_validate.validate(stage / workbook, csv_dir=stage, portable=True)
        if not check["ok"]:
            raise ExportError(f"The workbook failed validation, so nothing was exported: {twb_validate.summary(check)}")
        for fname, text in finalize(stage, check).items():
            (stage / fname).write_text(text, encoding="utf-8")
        final = _claim(stage, parent, folder_name(base))
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return {"folder": str(final), "workbook": str(final / workbook), "validation": check,
            "files": sorted(p.name for p in final.iterdir())}
