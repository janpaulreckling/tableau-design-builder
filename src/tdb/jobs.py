"""Background jobs: spawn, run the pipeline, status, cancel.

The worker is a detached headless Python process (own session, no TTY, stdin closed). It
never launches or scripts any GUI app: no `open`, no osascript, no Tableau. Everything it
produces lands in work/jobs/<id>/ so it can be inspected from any workspace.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from . import brief as B
from . import data as D
from . import derive as DV
from . import designs as G
from . import paths, references, render
from . import templates as TL

STEPS = ["references", "data", "designs", "previews", "verify"]


def new_job_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)


def job_dir(job_id: str) -> Path:
    if job_id == "latest":
        jobs = sorted(paths.jobs_dir().glob("*/status.json"), key=lambda p: p.parent.name)
        if not jobs:
            raise SystemExit("no jobs yet")
        return jobs[-1].parent
    d = paths.jobs_dir() / job_id
    if not d.exists():
        matches = sorted(paths.jobs_dir().glob(job_id + "*"))
        if len(matches) != 1:
            raise SystemExit(f"unknown job {job_id}")
        d = matches[0]
    return d


def read_status(d: Path) -> dict[str, Any]:
    out: dict[str, Any] = json.loads((d / "status.json").read_text())
    return out


def write_status(d: Path, **kw: Any) -> dict[str, Any]:
    f = d / "status.json"
    st: dict[str, Any] = json.loads(f.read_text()) if f.exists() else {}
    st.update(kw)
    st["updated_at"] = datetime.now().isoformat(timespec="seconds")
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1))
    tmp.replace(f)
    return st


def log(d: Path, msg: str) -> None:
    with (d / "job.log").open("a") as fh:
        fh.write(f"{datetime.now().isoformat(timespec='seconds')} {msg}\n")


def submit(brief_path: Path, dataset_path: Path, mode: str = "compare", force_fixture: bool = False,
           foreground: bool = False, template: str | None = None) -> str:
    if template and template not in TL.load_manifest():
        raise SystemExit(f"unknown template '{template}'; available: {', '.join(sorted(TL.load_manifest()))}")
    job_id = new_job_id()
    d = paths.jobs_dir() / job_id
    d.mkdir(parents=True)
    shutil.copy(brief_path, d / "brief.yaml")  # the brief travels with the job; data stays in place
    req = {"brief": str(brief_path.resolve()), "dataset": str(dataset_path.resolve()), "mode": mode,
           "force_fixture": force_fixture, "template": template}
    (d / "request.json").write_text(json.dumps(req, indent=1))
    write_status(d, job_id=job_id, state="queued", mode=mode, step=None, submitted_at=time.time())
    if foreground:
        run(d)
        return job_id
    with (d / "worker.out").open("w") as out:
        proc = subprocess.Popen(
            [sys.executable, "-m", "tdb.worker", str(d)],
            stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
            start_new_session=True, close_fds=True, cwd=str(paths.ROOT),
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
    write_status(d, pid=proc.pid)
    return job_id


class Cancelled(Exception):
    pass


def _check_cancel(d: Path) -> None:
    if (d / "CANCEL").exists():
        raise Cancelled()


def cancel(d: Path) -> str:
    (d / "CANCEL").touch()
    st = read_status(d)
    pid = st.get("pid")
    if st.get("state") in ("queued", "running") and pid:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(int(pid), signal.SIGTERM)
        write_status(d, state="cancelled", finished_at=time.time())
        log(d, "cancelled by user")
        return "cancelled"
    return f"not running (state={st.get('state')})"


def notify(title: str, body: str) -> bool:
    """Short cmux notification if cmux is present. Does not focus or switch anything."""
    exe = shutil.which("cmux") or "/Applications/cmux.app/Contents/Resources/bin/cmux"
    if not Path(exe).exists():
        return False
    try:
        r = subprocess.run([exe, "notify", "--title", title, "--body", body], capture_output=True,
                           timeout=5, stdin=subprocess.DEVNULL)
        return r.returncode == 0
    except Exception:
        return False


def run(d: Path) -> None:
    def on_term(signum: int, frame: Any) -> None:
        raise Cancelled()

    # Python allows signal handlers only on the main thread; the desktop app runs jobs from a worker
    # thread, where a foreground job is simply not cancellable.
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, on_term)
    req = json.loads((d / "request.json").read_text())
    t_start = time.perf_counter()
    timings: dict[str, float] = {}
    write_status(d, state="running", started_at=time.time(), pid=os.getpid())
    log(d, f"job start mode={req['mode']} brief={req['brief']}")
    try:
        # 1. references
        write_status(d, step="references")
        t = time.perf_counter()
        pr = references.process_all()
        timings["references"] = time.perf_counter() - t
        log(d, f"references: {len(pr.notes)} entries, cache hits={pr.hits} misses={pr.misses}")
        write_status(d, cache={"hits": pr.hits, "misses": pr.misses})
        _check_cancel(d)

        # 2. data + brief
        write_status(d, step="data")
        t = time.perf_counter()
        vd = D.load(Path(req["dataset"]), force_fixture=req["force_fixture"])
        ba = B.analyse(B.load_brief(d / "brief.yaml"), vd)
        timings["data"] = time.perf_counter() - t
        log(d, f"data: {len(vd.items)} items from {vd.source_dir} fixture={vd.is_fixture} issues={vd.issues}")
        analysis = asdict(ba) | {"data_source": str(vd.source_dir), "is_fixture": vd.is_fixture,
                                 "dataset_fingerprint": vd.fingerprint}
        # template match: which blueprint fits the detected CSV columns (or the --template override)
        items_csv = vd.source_dir / D.load_config(Path(req["dataset"]))["tables"]["items"]
        try:
            tm = TL.match(items_csv, req.get("template"))
        except TL.TemplateError as exc:
            analysis["template"] = {"error": str(exc)}
            (d / "analysis.json").write_text(json.dumps(analysis, indent=1, default=str))
            raise RuntimeError(f"template match failed: {exc}") from exc
        analysis["template"] = tm.to_dict()
        log(d, f"template: {tm.name} ({tm.chosen_by}) warnings={tm.warnings}")
        (d / "analysis.json").write_text(json.dumps(analysis, indent=1, default=str))
        _check_cancel(d)

        if D.kind_of(vd.config).one_layout:
            _finish_sales(d, req, vd, analysis, timings, t_start)
            return

        # 3. designs
        write_status(d, step="designs")
        t = time.perf_counter()
        designs = G.base_designs()
        G.enforce_data_support(designs, vd)
        dist = G.check_distinct(designs)
        if not dist.ok:
            raise RuntimeError("distinctness gate failed: " + "; ".join(dist.rejected))
        rec = G.recommend(designs, ba)
        refs = {x.key: references.retrieve(pr.notes, x, ba) for x in designs}
        timings["designs"] = time.perf_counter() - t
        (d / "designs.json").write_text(json.dumps({
            "designs": [x.to_dict() for x in designs], "distinctness": asdict(dist),
            "recommendation": asdict(rec), "references": refs}, indent=1))
        log(d, f"designs: distinct={dist.ok} recommended={rec.key} scores="
               + json.dumps({k: v['total'] for k, v in rec.scores.items()}))
        _check_cancel(d)

        # 4. previews
        write_status(d, step="previews")
        t = time.perf_counter()
        payloads = {}
        for x in designs:
            page, payload = render.render_design(x, vd, ba, refs[x.key], rec)
            (d / f"preview_{x.key}.html").write_text(page)
            payloads[x.key] = payload
        (d / "compare.html").write_text(render.render_compare(designs, rec, ba, vd, refs, dist, d.name))
        timings["previews"] = time.perf_counter() - t
        _check_cancel(d)

        # 5. verify: metrics identical across previews, chart totals tie to metrics
        write_status(d, step="verify")
        v = verify_previews(payloads, vd)
        (d / "verification.json").write_text(json.dumps(v, indent=1))
        log(d, f"verify: ok={v['ok']} problems={v['problems']}")
        if not v["ok"]:
            raise RuntimeError("preview reconciliation failed: " + "; ".join(v["problems"]))

        timings["total"] = time.perf_counter() - t_start
        state = "awaiting_choice"
        chosen = None
        if req["mode"] == "auto":
            from . import handoff
            handoff.build_native(d)  # the matched template's own layout is the deliverable
            chosen, state = "template", "handoff_ready"
        write_status(d, state=state, step=None, finished_at=time.time(), timings=timings,
                     recommended=rec.key, chosen=chosen, recommendation=rec.sentence)
        log(d, f"done state={state} total={timings['total']:.3f}s")
        what = f"workbook from template {analysis['template']['name']}" if chosen else f"previews ready, recommended {rec.key}"
        sent = notify("Tableau Design Builder", f"Job {d.name}: {what}")
        log(d, f"cmux notification sent={sent}")
    except Cancelled:
        write_status(d, state="cancelled", finished_at=time.time())
        log(d, "cancelled")
    except Exception as exc:
        write_status(d, state="failed", error=str(exc), finished_at=time.time())
        log(d, "FAILED " + traceback.format_exc())


def _finish_sales(d: Path, req: dict[str, Any], vd: D.VerifiedData, analysis: dict[str, Any],
                  timings: dict[str, float], t_start: float) -> None:
    """Sales, variance and ops contracts have one layout (the template's own): no A/B/C design previews, just the
    verified metrics and the workbook."""
    if req["mode"] != "auto":
        raise RuntimeError(f"the {analysis['template']['name']} template ships one layout; run it with --mode auto")
    write_status(d, step="verify")
    metrics = {k: m.value for k, m in vd.metrics.items()}
    (d / "verification.json").write_text(json.dumps(
        {"ok": True, "problems": [], "metrics": metrics, "reconciliation": vd.reconciliation}
        | ({"warnings": vd.warnings} if vd.warnings else {}), indent=1))
    # ranks and top-N flags are computed here and written into the workbook's own CSV copy (src/tdb/derive.py)
    cfg = D.load_config(Path(req["dataset"]))
    items_name = cfg["tables"]["items"]
    DV.enrich(vd.source_dir / items_name, d / "workbook_data" / items_name, vd.config.get("kind"), cfg)
    analysis["workbook_data"] = str(d / "workbook_data")
    (d / "analysis.json").write_text(json.dumps(analysis, indent=1, default=str))
    from . import handoff
    handoff.build_native(d)
    timings["total"] = time.perf_counter() - t_start
    write_status(d, state="handoff_ready", step=None, finished_at=time.time(), timings=timings,
                 recommended=None, chosen="template", recommendation="")
    log(d, f"done state=handoff_ready total={timings['total']:.3f}s")
    sent = notify("Tableau Design Builder", f"Job {d.name}: workbook from template {analysis['template']['name']}")
    log(d, f"cmux notification sent={sent}")


def verify_previews(payloads: dict[str, dict[str, Any]], vd: D.VerifiedData) -> dict[str, Any]:
    problems = []
    keys = list(payloads)
    base = payloads[keys[0]]["metrics"]
    for k in keys[1:]:
        if payloads[k]["metrics"] != base:
            problems.append(f"metrics differ between {keys[0]} and {k}")
    m = vd.metrics
    count_target = m["cash_items"].value
    for k, p in payloads.items():
        for name, value in p["checks"].items():
            view, kind = name.split(":")
            if kind == "sum_amount":
                target = m["review_usd"].value if view in ("queue", "by_reason", "by_aging") else m["cash_usd"].value
            elif kind == "count":
                target = m["open_exceptions"].value if view == "exc_by_tier" else count_target
            else:
                continue  # informational (e.g. top-5 subtotal)
            if abs(float(value) - float(target)) > 0.005:
                problems.append(f"{k}/{name}={value} does not tie to {target}")
    return {"ok": not problems, "problems": problems, "metrics": base,
            "checks": {k: p["checks"] for k, p in payloads.items()}}
