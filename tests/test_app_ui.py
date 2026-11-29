"""Static, headless checks of the desktop UI files and the .app build script."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "src" / "tdb" / "app" / "ui"
API_METHODS = {"pick_csv", "pick_folder", "inspect", "assess", "build", "open_in_tableau", "reveal"}
ALLOWED_COLOURS = {"#D9531E", "#0F172A", "#334155", "#64748B", "#E5E7EB", "#F4F6F9", "#FFFFFF"}
SHIPPED = ["index.html", "app.css", "app.js"]


def read(name: str) -> str:
    return (UI / name).read_text(encoding="utf-8")


def test_no_network_references() -> None:
    for name in [*SHIPPED, "dev_mock.js"]:
        assert not re.search(r"https?://", read(name)), f"{name} references a URL"
    assert "//cdn" not in read("index.html")


def test_app_js_only_calls_interface_methods() -> None:
    called = set(re.findall(r"api\(\)\.(\w+)\(", read("app.js")))
    assert called, "app.js calls no api method"
    assert called <= API_METHODS, f"unknown api methods: {called - API_METHODS}"
    assert called >= API_METHODS, f"api methods never used: {API_METHODS - called}"


def test_css_uses_only_neutrals_and_one_accent() -> None:
    colours = {c.upper() for c in re.findall(r"#[0-9a-fA-F]{6}\b", read("app.css"))}
    assert "#D9531E" in colours
    assert colours <= ALLOWED_COLOURS, f"unexpected colours: {colours - ALLOWED_COLOURS}"
    assert not re.search(r"#[0-9a-fA-F]{3}\b|rgba?\(|hsla?\(", read("app.css")), "use the six-digit hex palette only"


def test_mock_is_dev_only() -> None:
    assert "dev_mock" not in read("index.html")
    js = read("app.js")
    assert re.search(r"!window\.pywebview\s*&&\s*window\.location\.protocol\s*===\s*\"file:\"", js)


def test_build_script_dry_run() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_app.py"), "--dry-run"], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout
    for needle in [
        "--windowed",
        "Tableau Design Builder",
        "tdb/app/ui",
        "templates",
        "library",
        "datasets",
        "tdb.app.api",
        "launcher.py",
    ]:
        assert needle in out, f"missing {needle!r} in dry-run output"
