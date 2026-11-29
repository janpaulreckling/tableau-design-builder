"""Headless packaging smoke test: run the app's own inspect -> build path on fixture CSVs, no window.

Inside the PyInstaller bundle the launcher dispatches here when argv contains `--smoke`:

    "Tableau Design Builder.app/Contents/MacOS/Tableau Design Builder" --smoke \
        --fixtures DIR --out DIR --report FILE [--work DIR] [--require-frozen]

From source (unit test, debugging): `python -m tdb.app.smoke --fixtures DIR --out DIR`.

`DIR/cases.json` lists the cases: `[{"csv": "file name.csv", "template": "sales_growth"}, ...]`.
For each case: Api.inspect, Api.build with the roles inspect proposed, then the workbook, its validation,
and the data CSV it reads (found through the workbook's textscan connection, never a hardcoded name).
Writes a JSON report (stdout and --report) and returns nonzero on any failure.

Nothing here imports tdb.paths at module level: prepare_frozen_env() must run first.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

# A cell that still looks like a formatted amount ('$1,234.50', '(150.00)', '1,234.50') after cleaning.
FORMATTED_AMOUNT = re.compile(r"^\(?-?\$?\d{1,3}(,\d{3})+(\.\d+)?\)?$|^\(?-?\$[\d,.]+\)?$|^\([\d,.]+\)$")


def _data_csvs(workbook: Path) -> list[Path]:
    """The CSV file(s) the workbook reads: textscan connection directory ('.' or relative = next to it) + filename."""
    root = ET.parse(workbook).getroot()
    found: list[Path] = []
    for conn in root.iter("connection"):
        if conn.get("class") != "textscan":
            continue
        directory = Path(conn.get("directory") or ".")
        if not directory.is_absolute():
            directory = workbook.parent / directory
        name = conn.get("filename")
        if name:
            found.append(directory / name)
    return list(dict.fromkeys(found))


def _read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    return (rows[0] if rows else []), [r for r in rows[1:] if any(c.strip() for c in r)]


def _non_ascii_cells(path: Path) -> set[str]:
    _, rows = _read_csv(path)
    return {c for r in rows for c in r if any(ord(ch) > 127 for ch in c)}


def _check(checks: dict[str, Any], name: str, ok: bool, detail: Any = None) -> bool:
    checks[name] = True if ok else (detail if detail not in (None, "", []) else False)
    return ok


def run_case(csv_path: Path, expected: str, out_dir: Path) -> dict[str, Any]:
    from tdb import twb_validate
    from tdb.app.api import Api

    checks: dict[str, Any] = {}
    case: dict[str, Any] = {"csv": str(csv_path), "expected_template": expected, "checks": checks}
    started = time.monotonic()
    try:
        info = Api().inspect(str(csv_path))
        case["inspect_error"] = info.get("error")
        if not _check(checks, "inspect_ok", bool(info.get("ok")), info.get("error")):
            return case
        matched = (info.get("template") or {}).get("name")
        _check(checks, "inspect_template", matched == expected, f"inspect matched {matched!r}")
        roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
        form = {"audience": "Smoke test", "decision": "Packaging check", "out_dir": str(out_dir), "template": expected}
        res = Api().build(str(csv_path), roles, form)
        case["build_error"] = res.get("error")
        if not _check(checks, "build_ok", bool(res.get("ok")), res.get("error")):
            return case
        _check(checks, "build_template", res.get("template") == expected, f"built {res.get('template')!r}")
        if isinstance(res.get("validation"), dict):  # optional key
            _check(checks, "build_validation", bool(res["validation"].get("ok")), res["validation"].get("summary"))
        workbook = Path(str(res.get("workbook") or ""))
        case["workbook"] = str(workbook)
        if not _check(checks, "workbook_exists", workbook.is_file(), f"missing {workbook}"):
            return case
        data = _data_csvs(workbook)
        case["data_csvs"] = [str(p) for p in data]
        if not _check(checks, "data_csv_exists", bool(data) and all(p.is_file() for p in data),
                      [str(p) for p in data if not p.is_file()] or "no textscan connection"):
            return case
        result = twb_validate.validate(workbook, csv_dir=data[0].parent)
        _check(checks, "twb_validate", bool(result["ok"]), twb_validate.summary(result))
        header, rows = _read_csv(data[0])
        case["data_rows"] = len(rows)
        _check(checks, "data_csv_parses", bool(header) and bool(rows), "empty header or no rows")
        leftovers = sorted({c for r in rows for c in r if FORMATTED_AMOUNT.match(c.strip())})[:5]
        _check(checks, "amounts_plain", not leftovers, leftovers)
        source_unicode = _non_ascii_cells(csv_path)
        if source_unicode:
            kept = source_unicode & {c for r in rows for c in r}
            _check(checks, "unicode_preserved", bool(kept), "no non-ASCII value of the input survived")
    except Exception as exc:  # report, never crash: the report is the product of this run
        checks["exception"] = f"{type(exc).__name__}: {exc}"
        case["traceback"] = traceback.format_exc()
    finally:
        case["seconds"] = round(time.monotonic() - started, 2)
        case["ok"] = bool(checks) and all(v is True for v in checks.values())
    return case


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tdb-smoke", description="Headless packaging smoke test.")
    parser.add_argument("--fixtures", type=Path, required=True, help="folder with cases.json and the CSVs")
    parser.add_argument("--out", type=Path, required=True, help="output root; one subfolder per case")
    parser.add_argument("--report", type=Path, help="also write the JSON report here")
    parser.add_argument("--work", type=Path, help="TDB_WORK for this run (default: a fresh temp folder)")
    parser.add_argument("--require-frozen", action="store_true", help="fail unless running inside the bundle")
    ns = parser.parse_args(argv)

    # Keep job folders out of ~/Library/Application Support: prepare_frozen_env only setdefaults TDB_WORK.
    os.environ["TDB_WORK"] = str((ns.work or Path(tempfile.mkdtemp(prefix="tdb-smoke-work-"))).resolve())
    from tdb.app.window import prepare_frozen_env

    prepare_frozen_env()
    import tdb

    frozen = bool(getattr(sys, "frozen", False))
    meipass = getattr(sys, "_MEIPASS", None)
    report: dict[str, Any] = {
        "frozen": frozen, "meipass": meipass, "executable": sys.executable, "tdb_file": tdb.__file__,
        "python": sys.version.split()[0], "platform": platform.platform(), "cwd": os.getcwd(),
        "tdb_home": os.environ.get("TDB_HOME"), "tdb_work": os.environ.get("TDB_WORK"),
        "require_frozen": ns.require_frozen, "cases": [], "errors": [],
    }
    if ns.require_frozen and not (frozen and meipass):
        report["errors"].append("not running inside a PyInstaller bundle (sys.frozen / sys._MEIPASS unset)")
    # PyInstaller reports bundled modules under _MEIPASS (Contents/Frameworks); don't resolve: it symlinks into Resources
    if ns.require_frozen and meipass and not str(tdb.__file__).startswith(str(meipass)):
        report["errors"].append(f"tdb imported from outside the bundle: {tdb.__file__}")
    try:
        cases = json.loads((ns.fixtures / "cases.json").read_text(encoding="utf-8"))
    except Exception as exc:
        cases = []
        report["errors"].append(f"cannot read {ns.fixtures / 'cases.json'}: {exc}")
    for i, spec in enumerate(cases, start=1):
        out = ns.out / f"{i:02d} {spec['template']} out"
        report["cases"].append(run_case(ns.fixtures / spec["csv"], spec["template"], out))
    if cases and not report["cases"]:
        report["errors"].append("no cases ran")
    report["ok"] = not report["errors"] and bool(report["cases"]) and all(c["ok"] for c in report["cases"])
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if ns.report:
        ns.report.parent.mkdir(parents=True, exist_ok=True)
        ns.report.write_text(text, encoding="utf-8")
    if sys.stdout is not None:  # a windowed bundle may have no stdout
        print(text)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
