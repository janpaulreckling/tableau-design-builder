"""Timing benchmark for the generation pipeline (machine time only; no manual times are assumed).

Usage: .venv/bin/python scripts/benchmark.py [--repeats 5]
Writes benchmarks/results/<date>-generation.{json,md}. See benchmarks/PROCEDURE.md for the timing boundaries.
"""
from __future__ import annotations

import argparse
import csv
import json
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from tdb import data, jobs, paths
from tdb.app.api import Api

ROOT = Path(__file__).resolve().parent.parent

# (template, brief, dataset contract); same sample inputs as scripts/build_examples.py
TASKS: list[tuple[str, Path, Path]] = [
    ("finance_variance", ROOT / "briefs" / "finance_variance_cfo.yaml", ROOT / "datasets" / "budget_actuals.yaml"),
    ("sales_pipeline", ROOT / "briefs" / "sales_pipeline_cro.yaml", ROOT / "datasets" / "pipeline_opps.yaml"),
    ("saas_retention", ROOT / "briefs" / "saas_retention_cro.yaml", ROOT / "datasets" / "mrr_by_customer.yaml"),
]


def stats(values: list[float]) -> dict[str, float]:
    return {"median": statistics.median(values), "min": min(values), "max": max(values)}


def sh(*cmd: str) -> str:
    try:
        return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def source_csv(dataset: Path) -> Path:
    cfg = data.load_config(dataset)
    return Path(paths.resolve(cfg["primary_source"], dataset.parent.parent) / cfg["tables"]["items"])


def csv_shape(path: Path) -> tuple[int, int]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        return sum(1 for _ in reader), len(header)


def bench_app(csv_path: Path, template: str) -> dict[str, Any]:
    """Desktop-app import path: inspect, then build. Returns timings or a skip reason."""
    api = Api()
    t0 = time.perf_counter()
    insp = api.inspect(str(csv_path))
    t_inspect = time.perf_counter() - t0
    if not insp.get("ok"):
        return {"error": f"inspect failed: {insp.get('error') or insp.get('message')}"}
    roles = {r["role"]: r["column"] for r in insp["roles"] if r.get("column")}
    with tempfile.TemporaryDirectory(prefix="tdb-bench-") as out:
        # answer the questions the app asks before a build, as the samples document them (the analyst's clicks
        # are not timed): the pipeline sample re-exports one ID oldest first, the MRR sample is a full snapshot
        form = {"audience": "benchmark audience", "decision": "benchmark decision", "out_dir": out,
                "template": template, "duplicate_policy": "last_row", "snapshot_complete": True}
        t1 = time.perf_counter()
        res = api.build(str(csv_path), roles, form)
        t_build = time.perf_counter() - t1
    if not res.get("ok"):
        msg = str(res.get("error") or res.get("message") or res)
        return {"skipped": f"skipped: needs user choice ({msg})", "inspect": t_inspect}
    return {"inspect": t_inspect, "build": t_build}


def run_task(template: str, brief: Path, dataset: Path, repeats: int, created: list[Path]) -> dict[str, Any]:
    csv_path = source_csv(dataset)
    rows, cols = csv_shape(csv_path)
    load_t: list[float] = []
    job_t: list[float] = []
    steps: dict[str, list[float]] = {}
    app_inspect: list[float] = []
    app_build: list[float] = []
    app_skip: str | None = None
    app_dir = paths.work_dir() / "app"
    for i in range(repeats + 1):  # iteration 0 is the discarded warm-up
        t = time.perf_counter()
        data.load(dataset)
        d_load = time.perf_counter() - t
        before = set(app_dir.iterdir()) if app_dir.exists() else set()
        t = time.perf_counter()
        job_id = jobs.submit(brief, dataset, mode="auto", foreground=True, template=template)
        d_job = time.perf_counter() - t
        job = paths.jobs_dir() / job_id
        created.append(job)
        status = json.loads((job / "status.json").read_text())
        if status.get("state") != "handoff_ready":
            raise RuntimeError(f"{template}: job {job_id} ended in state {status.get('state')}: {status.get('error')}")
        app = bench_app(csv_path, template)
        created.extend(set(app_dir.iterdir()) - before if app_dir.exists() else [])
        if "error" in app:
            raise RuntimeError(f"{template}: {app['error']}")
        if i == 0:
            continue
        load_t.append(d_load)
        job_t.append(d_job)
        for k, v in (status.get("timings") or {}).items():
            steps.setdefault(k, []).append(float(v))
        if "skipped" in app:
            app_skip = app["skipped"]
        else:
            app_inspect.append(app["inspect"])
            app_build.append(app["build"])
    result: dict[str, Any] = {
        "template": template, "rows": rows, "columns": cols, "file_bytes": csv_path.stat().st_size,
        "load_validate_derive_s": stats(load_t), "auto_job_s": stats(job_t),
        "auto_job_steps_s": {k: stats(v) for k, v in steps.items()},
    }
    if app_skip:
        result["app_import"] = app_skip
    else:
        result["app_inspect_s"] = stats(app_inspect)
        result["app_build_s"] = stats(app_build)
    return result


def fmt(s: dict[str, float] | None) -> str:
    return "n/a" if s is None else f"{s['median']:.3f} / {s['min']:.3f} / {s['max']:.3f}"


def markdown(res: dict[str, Any]) -> str:
    env = res["environment"]
    lines = [f"# Generation benchmark, {res['date']}", "",
             "Machine time only. Excludes human mapping and confirm time, Tableau Desktop launch and render, review, and "
             "template design. Cells are median / min / max in seconds. See `benchmarks/PROCEDURE.md`.", "",
             "| Task | Rows x cols | CSV size | Load + validate + derive | Auto job (end to end) | App inspect | App build |",
             "|---|---|---|---|---|---|---|"]
    for t in res["tasks"]:
        app_build = t.get("app_import") or fmt(t.get("app_build_s"))
        lines.append(f"| {t['template']} | {t['rows']} x {t['columns']} | {t['file_bytes']:,} B | "
                     f"{fmt(t['load_validate_derive_s'])} | {fmt(t['auto_job_s'])} | "
                     f"{fmt(t.get('app_inspect_s')) if 'app_inspect_s' in t else 'n/a'} | {app_build} |")
    lines += ["", "## Auto job steps (from status.json timings, median / min / max seconds)", ""]
    for t in res["tasks"]:
        lines.append(f"- **{t['template']}**: " + "; ".join(f"{k} {fmt(v)}" for k, v in t["auto_job_steps_s"].items()))
    lines += ["", f"N = {res['repeats']} timed repeats after 1 discarded warm-up per stage.", "",
              "## Environment", "",
              f"- Python {env['python']}", f"- macOS {env['macos']}", f"- CPU {env['cpu']}",
              f"- Git commit {env['git_commit']} ({'dirty' if env['git_dirty'] else 'clean'})",
              f"- Timestamp {env['timestamp']}", ""]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repeats", type=int, default=5)
    args = ap.parse_args()
    created: list[Path] = []
    try:
        tasks = [run_task(tpl, brief, ds, args.repeats, created) for tpl, brief, ds in TASKS]
    finally:
        for p in created:
            shutil.rmtree(p, ignore_errors=True)
    now = datetime.now()
    res: dict[str, Any] = {
        "date": now.strftime("%Y-%m-%d"), "repeats": args.repeats, "tasks": tasks,
        "environment": {
            "python": platform.python_version(), "macos": platform.mac_ver()[0],
            "cpu": sh("sysctl", "-n", "machdep.cpu.brand_string"),
            "git_commit": sh("git", "rev-parse", "--short", "HEAD"),
            "git_dirty": bool(sh("git", "status", "--porcelain")),
            "timestamp": now.isoformat(timespec="seconds"),
        },
    }
    out = ROOT / "benchmarks" / "results"
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{res['date']}-generation"
    (out / f"{stem}.json").write_text(json.dumps(res, indent=2) + "\n")
    md = markdown(res)
    (out / f"{stem}.md").write_text(md)
    sys.stdout.write(md + "\n")


if __name__ == "__main__":
    main()
