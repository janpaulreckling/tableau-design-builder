"""End-to-end MVP proof. Run: uv run python scripts/verify_mvp.py

Clears the reference cache, then runs the real CLI as background jobs and records:
wall-clock time (cold vs cached), cache hits, recommendation per brief, cross-preview
metric reconciliation, and that the frontmost app, focused cmux pane, and Tableau
process state are the same before and after (read-only probes: lsappinfo, cmux identify,
pgrep - no UI scripting).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from datetime import datetime

from tdb import jobs, paths

BRIEFS = paths.ROOT / "briefs"


def sh(*cmd: str) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception as e:  # probe unavailable
        return f"unavailable: {e}"


def frontmost() -> str:
    asn = sh("lsappinfo", "front")
    return sh("lsappinfo", "info", "-only", "name", asn)


def cmux_focus() -> str:
    out = sh("cmux", "identify", "--no-caller")
    try:
        return str(json.loads(out)["focused"]["surface_ref"])
    except Exception:
        return out[:80]


def tableau_state() -> dict[str, object]:
    pids = sh("pgrep", "-f", "Tableau Desktop").split()
    return {"running": bool(pids), "pids": sorted(pids)}


def probe() -> dict[str, object]:
    return {"frontmost_app": frontmost(), "cmux_focused_surface": cmux_focus(), "tableau": tableau_state()}


def run_cli(brief: str, mode: str = "compare") -> dict[str, object]:
    t0 = time.perf_counter()
    out = subprocess.run([sys.executable, "-m", "tdb.cli", "run", str(BRIEFS / brief), "--mode", mode],
                         capture_output=True, text=True, check=True)
    returned = time.perf_counter() - t0
    job_id = out.stdout.strip().splitlines()[0]
    d = jobs.job_dir(job_id)
    during = probe()
    while jobs.read_status(d)["state"] in ("queued", "running"):
        time.sleep(0.02)
    wall = time.perf_counter() - t0
    st = jobs.read_status(d)
    ver = json.loads((d / "verification.json").read_text()) if (d / "verification.json").exists() else {}
    return {"job": job_id, "brief": brief, "state": st["state"], "cli_returned_s": round(returned, 3),
            "submit_to_done_wall_s": round(wall, 3), "in_job_s": st.get("timings", {}),
            "cache": st.get("cache"), "recommended": st.get("recommended"),
            "metrics_reconcile": ver.get("ok"), "probe_during": during, "dir": str(d)}


def main() -> None:
    cache = paths.cache_dir()
    if cache.exists():
        shutil.rmtree(cache)  # force a cold first run (only the tool's own cache)
    before = probe()
    runs = [run_cli("cash_recon_review_analyst.yaml"), run_cli("cash_recon_review_analyst.yaml"),
            run_cli("cash_recon_executive.yaml"), run_cli("cash_recon_rules_owner.yaml"),
            run_cli("cash_recon_executive.yaml", mode="auto")]
    after = probe()
    first, cached = runs[0], runs[1]
    report = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "before": before, "after": after,
        "focus_unchanged": before["frontmost_app"] == after["frontmost_app"]
        and before["cmux_focused_surface"] == after["cmux_focused_surface"]
        and all(r["probe_during"]["frontmost_app"] == before["frontmost_app"] for r in runs),  # type: ignore[index]
        "tableau_unchanged": before["tableau"] == after["tableau"],
        "first_run": first, "cached_run": cached,
        "cache_reused": bool(cached["cache"] and cached["cache"]["misses"] == 0 and cached["cache"]["hits"] > 0),  # type: ignore[index]
        "recommendations": {r["brief"]: r["recommended"] for r in runs[:4]},
        "all_reconcile": all(r["metrics_reconcile"] for r in runs),
        "runs": runs,
    }
    out = paths.work_dir() / "verification" / f"mvp-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1))
    for k in ("focus_unchanged", "tableau_unchanged", "cache_reused", "all_reconcile", "recommendations"):
        print(f"{k:18} {report[k]}")
    for label, r in (("first (cold)", first), ("second (cached)", cached)):
        print(f"{label:18} wall {r['submit_to_done_wall_s']}s  cli returned {r['cli_returned_s']}s  "
              f"in-job {r['in_job_s'].get('total', 0):.3f}s  cache {r['cache']}")  # type: ignore[union-attr]
    print(f"before/after       {before} -> {after}")
    print(f"report             {out}")


if __name__ == "__main__":
    main()
