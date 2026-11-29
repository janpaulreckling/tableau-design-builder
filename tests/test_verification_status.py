"""Phase 4: Desktop verification is recorded per template revision; an edited template never inherits it."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tdb import paths, status


def test_record_matches_only_the_current_revision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "repo"
    (root / "templates").mkdir(parents=True)
    shutil.copy(paths.ROOT / "templates" / "sales_growth.twb", root / "templates" / "sales_growth.twb")
    monkeypatch.setattr(paths, "ROOT", root)
    rec = root / "templates" / "verification.yaml"
    assert status.verification("sales_growth", rec)["rendering"]["state"] == "not_verified"
    status.record_template("sales_growth", "Tableau Desktop 2026.2", True, False, ["opened"], "test", rec)
    v = status.verification("sales_growth", rec)
    assert (v["rendering"]["state"], v["interaction"]["state"]) == ("verified", "not_verified")
    with (root / "templates" / "sales_growth.twb").open("a") as f:
        f.write("<!-- edited -->")
    assert status.verification("sales_growth", rec)["rendering"]["state"] == "stale"


def test_repository_records_are_honest_about_stale_and_unchecked_templates() -> None:
    states = {t: status.verification(t)["rendering"]["state"] for t in
              ("finance_close", "sales_growth", "finance_variance", "ops_sla", "ar_aging", "pnl_margin",
               "saas_retention", "sales_pipeline")}
    assert all(s in ("verified", "stale", "not_verified") for s in states.values())


def test_capabilities_page_is_current() -> None:
    """docs/CAPABILITIES.md is generated from templates.yaml, the contracts and verification.yaml (one source)."""
    import subprocess
    import sys
    r = subprocess.run([sys.executable, str(paths.ROOT / "scripts" / "capabilities.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
