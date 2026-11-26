"""Desktop window: one pywebview window that serves the static UI and exposes the Python API."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

TITLE = "Tableau Design Builder"
SIZE = (1100, 760)
MIN_SIZE = (900, 640)


def ui_dir() -> Path:
    """Folder holding index.html: next to this module, also inside a frozen PyInstaller bundle."""
    frozen_root = getattr(sys, "_MEIPASS", None)
    if frozen_root:
        return Path(frozen_root) / "tdb" / "app" / "ui"
    return Path(__file__).resolve().parent / "ui"


def dropped_csv_path(event: dict[str, Any]) -> str | None:
    """Full path of the first dropped file, or None (pywebview only exposes it to Python handlers)."""
    files = (event.get("dataTransfer") or {}).get("files") or []
    if not files:
        return None
    path = files[0].get("pywebviewFullPath")
    return str(path) if path else None


def prepare_frozen_env() -> None:
    """Inside the PyInstaller bundle, point tdb at the bundled templates and a writable work folder.

    Must run before any tdb module that reads tdb.paths is imported (ROOT is fixed at import time).
    """
    bundle = getattr(sys, "_MEIPASS", None)
    if not bundle:
        return
    os.environ.setdefault("TDB_HOME", str(bundle))
    support = Path.home() / "Library" / "Application Support" / TITLE if sys.platform == "darwin" else Path.home() / f".{TITLE}"
    os.environ.setdefault("TDB_WORK", str(support / "work"))
    Path(os.environ["TDB_WORK"]).mkdir(parents=True, exist_ok=True)


def run() -> None:
    prepare_frozen_env()
    import webview
    from webview.dom import DOMEventHandler

    from tdb.app.api import Api

    index = ui_dir() / "index.html"
    window = webview.create_window(
        TITLE,
        url=str(index),
        js_api=Api(),
        width=SIZE[0],
        height=SIZE[1],
        min_size=MIN_SIZE,
        background_color="#F4F6F9",
    )
    if window is None:
        raise RuntimeError("Could not create the application window.")

    def on_drop(event: dict[str, Any]) -> None:
        path = dropped_csv_path(event)
        # The UI validates the extension and shows a plain-English message for non-CSV files.
        window.evaluate_js(f"window.tdbDropped && window.tdbDropped({json.dumps(path)})")

    def on_loaded() -> None:
        document = window.dom.document
        document.on("dragover", DOMEventHandler(lambda _e: None, prevent_default=True))
        document.on("drop", DOMEventHandler(on_drop, prevent_default=True, stop_propagation=True))

    window.events.loaded += on_loaded
    webview.start()


if __name__ == "__main__":
    run()
