"""Packaging check: run the BUILT macOS app headless on the smoke fixtures and assert on its JSON report.

    .venv/bin/python scripts/smoke_app.py               # build dist/Tableau Design Builder.app, then smoke it
    .venv/bin/python scripts/smoke_app.py --skip-build  # smoke the existing bundle
    .venv/bin/python scripts/smoke_app.py --report work/smoke-report.json

The bundle's executable runs with `--smoke` (tdb.app.smoke) in a clean environment: no PYTHONPATH or
virtualenv variables, cwd outside the repo, fixtures copied to a temp folder whose path contains spaces.
This proves the bundled runtime (codecs, templates, data files) works; it does NOT open the window.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_app  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "smoke"
APP = ROOT / "dist" / f"{build_app.APP_NAME}.app"
EXE = APP / "Contents" / "MacOS" / build_app.APP_NAME
TIMEOUT = 600


def clean_env(home: Path) -> dict[str, str]:
    """Only what a Finder launch would roughly have: no PYTHON*/VIRTUAL_ENV/TDB_* leaking in from the dev shell."""
    keep = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": os.environ.get("HOME", str(home)),
            "USER": os.environ.get("USER", ""), "LANG": "en_US.UTF-8", "TMPDIR": os.environ.get("TMPDIR", "/tmp")}
    return {k: v for k, v in keep.items() if v}


def check_report(report: dict[str, Any], expected_cases: int) -> list[str]:
    problems: list[str] = []
    if not report.get("frozen") or not report.get("meipass"):
        problems.append("report says the run was not frozen (sys.frozen / sys._MEIPASS unset)")
    tdb_file = str(report.get("tdb_file"))
    if not tdb_file.startswith(str(APP)) or tdb_file.startswith(str(ROOT / "src")):
        problems.append(f"tdb was not imported from the bundle: {tdb_file}")
    cases = report.get("cases")
    if not isinstance(cases, list) or len(cases) != expected_cases:
        problems.append(f"expected {expected_cases} cases, got {len(cases) if isinstance(cases, list) else cases}")
    else:
        for c in cases:
            if not c.get("ok"):
                bad = {k: v for k, v in c.get("checks", {}).items() if v is not True}
                problems.append(f"{c.get('expected_template')}: {bad}")
    problems += [str(e) for e in report.get("errors") or []]
    if not report.get("ok") and not problems:
        problems.append("report ok is false")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skip-build", action="store_true", help="use the existing dist/ bundle")
    parser.add_argument("--report", type=Path, default=ROOT / "work" / "smoke" / "smoke-report.json",
                        help="where to copy the JSON report (default: work/smoke/smoke-report.json)")
    parser.add_argument("--keep", action="store_true", help="keep the temp folder (inputs and outputs)")
    ns = parser.parse_args(argv)
    if sys.platform != "darwin":
        print("The packaging smoke test needs macOS (it runs the .app bundle).", file=sys.stderr)
        return 2
    if not ns.skip_build and build_app.main([]) != 0:
        print("App build failed.", file=sys.stderr)
        return 1
    if not EXE.is_file():
        print(f"No app executable at {EXE}; build it first (drop --skip-build).", file=sys.stderr)
        return 1

    tmp = Path(tempfile.mkdtemp(prefix="tdb smoke "))  # the space is deliberate
    try:
        fixtures = tmp / "input files"
        shutil.copytree(FIXTURES, fixtures)
        out, report_path = tmp / "output folder", tmp / "smoke report.json"
        cmd = [str(EXE), "--smoke", "--require-frozen", "--fixtures", str(fixtures), "--out", str(out),
               "--report", str(report_path), "--work", str(tmp / "work dir")]
        print("$ " + " ".join(f'"{a}"' if " " in a else a for a in cmd), flush=True)
        proc = subprocess.run(cmd, cwd=tmp, env=clean_env(tmp), capture_output=True, text=True, timeout=TIMEOUT)
        print(f"exit code {proc.returncode}")
        if proc.stderr.strip():
            print("--- stderr (tail) ---\n" + "\n".join(proc.stderr.strip().splitlines()[-20:]))
        if not report_path.is_file():
            print("No report written; stdout tail:\n" + proc.stdout[-2000:], file=sys.stderr)
            return 1
        report = json.loads(report_path.read_text(encoding="utf-8"))
        ns.report.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(report_path, ns.report)
        expected = len(json.loads((FIXTURES / "cases.json").read_text(encoding="utf-8")))
        problems = check_report(report, expected)
        if proc.returncode != 0 and not problems:
            problems.append(f"smoke exited {proc.returncode}")
        print(f"frozen={report.get('frozen')} executable={report.get('executable')}")
        print(f"tdb={report.get('tdb_file')}")
        for c in report.get("cases", []):
            print(f"  {'PASS' if c.get('ok') else 'FAIL'} {c.get('expected_template'):<18} rows={c.get('data_rows')} "
                  f"{c.get('seconds')}s  {Path(str(c.get('csv'))).name}")
        print(f"report: {ns.report}")
        if problems:
            print("SMOKE FAILED:\n  " + "\n  ".join(problems), file=sys.stderr)
            return 1
        print("SMOKE PASSED (headless; the window itself was not launched)")
        return 0
    finally:
        if ns.keep:
            print(f"kept {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
