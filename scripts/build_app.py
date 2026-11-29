"""Build 'Tableau Design Builder.app' (macOS) or the Windows equivalent with PyInstaller.

    .venv/bin/python scripts/build_app.py            # real build into dist/
    .venv/bin/python scripts/build_app.py --dry-run  # print the PyInstaller arguments only

Intermediate files (launcher, .spec, PyInstaller work dir) go to work/app-build/ (git-ignored).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "Tableau Design Builder"
BUNDLE_ID = "com.tableaudesignbuilder.app"
ICON = ROOT / "assets" / "icon.icns"  # optional, macOS only
BUILD_DIR = ROOT / "work" / "app-build"
LAUNCHER = BUILD_DIR / "launcher.py"
# `--smoke` runs the headless packaging check (tdb.app.smoke, see scripts/smoke_app.py) instead of opening the window.
LAUNCHER_SOURCE = """import sys

if __name__ == '__main__':
    if '--smoke' in sys.argv[1:]:
        from tdb.app.smoke import main

        raise SystemExit(main([a for a in sys.argv[1:] if a != '--smoke']))
    from tdb.app.window import run

    run()
"""

# (source, destination inside the bundle). Destinations mirror the repo layout that tdb.paths expects.
DATA = [
    (ROOT / "src" / "tdb" / "app" / "ui", "tdb/app/ui"),
    (ROOT / "templates", "templates"),
    (ROOT / "library", "library"),
    (ROOT / "datasets", "datasets"),
]


def pyinstaller_args() -> list[str]:
    args = [
        str(LAUNCHER),
        "--name",
        APP_NAME,
        "--windowed",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(ROOT / "dist"),
        "--workpath",
        str(BUILD_DIR / "pyinstaller"),
        "--specpath",
        str(BUILD_DIR),
        "--paths",
        str(ROOT / "src"),
        "--hidden-import",
        "tdb.app.api",
        "--hidden-import",
        "tdb.app.smoke",
        # CSVs are opened with utf-8-sig (Excel's BOM); codecs are looked up by name at runtime, so PyInstaller's
        # import scan misses them and the bundled app failed with "unknown encoding: utf-8-sig"
        "--collect-submodules",
        "encodings",
        "--osx-bundle-identifier",
        BUNDLE_ID,
    ]
    for src, dest in DATA:
        args += ["--add-data", f"{src}{os.pathsep}{dest}"]
    if sys.platform == "darwin" and ICON.exists():
        args += ["--icon", str(ICON)]
    return args


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print the PyInstaller arguments and exit")
    ns = parser.parse_args(argv)
    args = pyinstaller_args()
    if ns.dry_run:
        print("pyinstaller " + " ".join(f'"{a}"' if " " in a else a for a in args))
        return 0
    try:
        import PyInstaller.__main__ as pyi
    except ImportError:
        print("PyInstaller is not installed. Install the app dependency group first.", file=sys.stderr)
        return 1
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    LAUNCHER.write_text(LAUNCHER_SOURCE, encoding="utf-8")
    pyi.run(args)
    print(f"Built {ROOT / 'dist' / (APP_NAME + '.app')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
