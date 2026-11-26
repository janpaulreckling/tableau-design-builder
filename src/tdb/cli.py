"""tdb - Tableau Design Builder CLI."""

from __future__ import annotations

import argparse
import importlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import yaml

from . import handoff, jobs, paths, references

DEFAULT_DATASET = paths.ROOT / "datasets" / "cash_recon.yaml"


def _print_status(d: Path) -> None:
    st = jobs.read_status(d)
    print(f"job       {st['job_id']}  [{st['state']}]  mode={st.get('mode')}  step={st.get('step')}")
    if st.get("cache"):
        print(f"cache     references hits={st['cache']['hits']} misses={st['cache']['misses']}")
    if st.get("timings"):
        print("timings   " + "  ".join(f"{k}={v:.3f}s" for k, v in st["timings"].items()))
    an = d / "analysis.json"
    tm = (json.loads(an.read_text()).get("template") or {}) if an.exists() else {}
    if tm.get("name"):
        print(f"template  {tm['name']} ({tm['chosen_by']}): {'; '.join(tm['reasons'])}")
        for w in tm.get("warnings", []):
            print(f"warning   {w}")
    if st.get("recommended"):
        print(f"recommend {st['recommendation']}")
    if st.get("chosen"):
        print(f"chosen    {st['chosen']}  handoff: {st.get('handoff')}")
        print(f"tableau   working copy: {st.get('working_copy')}  rendering: {st.get('tableau_rendering')}")
    if st.get("error"):
        print(f"error     {st['error']}")
    print(f"files     {d}")
    if st["state"] in ("awaiting_choice", "handoff_ready"):
        print(f"previews  {d / 'compare.html'}  (open with: tdb open {st['job_id']})")


def cmd_run(a: argparse.Namespace) -> None:
    job_id = jobs.submit(Path(a.brief), Path(a.dataset), a.mode, a.fixture, a.foreground, a.template)
    print(job_id)
    if a.wait or a.foreground:
        d = jobs.job_dir(job_id)
        while jobs.read_status(d)["state"] in ("queued", "running"):
            time.sleep(0.2)
        _print_status(d)
        if jobs.read_status(d)["state"] == "failed":
            raise SystemExit(1)
    else:
        print(f"running in background. status: tdb status {job_id} | cancel: tdb cancel {job_id}", file=sys.stderr)


def cmd_status(a: argparse.Namespace) -> None:
    _print_status(jobs.job_dir(a.job))


def cmd_jobs(a: argparse.Namespace) -> None:
    for s in sorted(paths.jobs_dir().glob("*/status.json")):
        st = json.loads(s.read_text())
        print(f"{st['job_id']}  {st['state']:<16} rec={st.get('recommended', '-')} chosen={st.get('chosen', '-')}")


def cmd_cancel(a: argparse.Namespace) -> None:
    print(jobs.cancel(jobs.job_dir(a.job)))


def cmd_open(a: argparse.Namespace) -> None:
    """Opens a preview in the default browser - only ever on explicit request."""
    d = jobs.job_dir(a.job)
    target = {"compare": "compare.html", "handoff": "tableau/handoff.md"}.get(a.what, f"preview_{a.what}.html")
    f = d / target
    if not f.exists():
        raise SystemExit(f"{f} does not exist")
    print(f)
    if not a.print_only:
        subprocess.run(["open", str(f)], check=False)


def cmd_choose(a: argparse.Namespace) -> None:
    d = jobs.job_dir(a.job)
    st = jobs.read_status(d)
    if st["state"] not in ("awaiting_choice", "handoff_ready"):
        raise SystemExit(f"job is {st['state']}; previews must be ready first")
    spec = json.loads((d / "designs.json").read_text())
    rec = spec["recommendation"]["key"]
    key = a.key
    if not key:
        ordered = sorted(spec["designs"], key=lambda x: x["key"] != rec)
        print(f"Recommendation: {spec['recommendation']['sentence']}\n")
        for i, x in enumerate(ordered, 1):
            tag = "  <- recommended" if x["key"] == rec else ""
            print(f"  {i}. {x['key']} {x['name']}{tag}\n     serves {x['audience_label']}; trade-off: {x['trade_off']}")
        raw = input(f"\nChoose 1-{len(ordered)} [1]: ").strip() or "1"
        key = ordered[int(raw) - 1]["key"]
    key = key.upper()
    r = handoff.build(d, key)
    print(f"{r['label']}\n  handoff: {d / 'tableau' / 'handoff.md'}\n  working copy: {r['working_copy']}")


def _tableau_app() -> Path | None:
    apps = sorted(Path("/Applications").glob("Tableau Desktop*.app"))
    return apps[-1] if apps else None


def cmd_inspect(a: argparse.Namespace) -> None:
    """Explicit, foreground action: opens the working copy in Tableau Desktop."""
    d = jobs.job_dir(a.job)
    st = jobs.read_status(d)
    wc = st.get("working_copy")
    app = _tableau_app()
    if not wc or not app:
        raise SystemExit("no working copy yet (run `tdb choose`) or Tableau Desktop not installed")
    print(f"Opening {wc} in {app.name}. Work through the checklist in {st.get('handoff')}.")
    subprocess.run(["open", "-a", str(app), wc], check=False)
    jobs.log(d, "tableau inspection opened by user")


def cmd_mark_verified(a: argparse.Namespace) -> None:
    d = jobs.job_dir(a.job)
    jobs.write_status(d, tableau_rendering=f"VERIFIED by user: {a.notes}", verified_at=time.time())
    jobs.log(d, f"tableau rendering marked verified: {a.notes}")
    print("recorded")


def cmd_log(a: argparse.Namespace) -> None:
    print((jobs.job_dir(a.job) / "job.log").read_text(), end="")


def cmd_ref(a: argparse.Namespace) -> None:
    if a.ref_cmd == "list":
        for e in references.load_library():
            mark = "inspected" if e.get("inspected") else "NOT inspected"
            print(f"{e['id']:<34} {e.get('kind', 'url'):<10} {mark:<13} {e.get('creator', '')[:50]}")
    elif a.ref_cmd == "add":
        meta: dict[str, Any] = yaml.safe_load(Path(a.meta).read_text()) if a.meta else {}
        kind, loc = ("url", a.url) if a.url else ("screenshot", a.screenshot) if a.screenshot else ("workbook", a.workbook)
        if loc is None:
            raise SystemExit("give --url, --screenshot or --workbook")
        e = references.add_entry(kind, loc, meta)
        print(f"added {e['id']} ({kind}); it is processed and cached on the next job")
    elif a.ref_cmd == "process":
        r = references.process_all()
        print(f"{len(r.notes)} references, cache hits={r.hits} misses={r.misses}, {r.seconds:.3f}s")


def cmd_app(_a: argparse.Namespace) -> None:
    try:
        run = importlib.import_module("tdb.app.window").run
    except (ImportError, AttributeError) as exc:
        raise SystemExit(f"The desktop app is not available: {exc}. "
                         "Install its dependencies with: uv sync --group app (pywebview).") from exc
    run()


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="tdb", description="Tableau Design Builder")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="start a background job (references, data validation, previews)")
    r.add_argument("brief")
    r.add_argument("--dataset", default=str(DEFAULT_DATASET))
    r.add_argument("--mode", choices=["compare", "auto"], default="compare")
    r.add_argument("--fixture", action="store_true", help="force the labelled demo fixture")
    r.add_argument("--template", help="use this template from templates/templates.yaml instead of auto-matching")
    r.add_argument("--wait", action="store_true", help="poll until done (job still runs detached)")
    r.add_argument("--foreground", action="store_true", help="run in this process (debugging)")
    r.set_defaults(func=cmd_run)
    for name, fn, hlp in [("status", cmd_status, "job status"), ("cancel", cmd_cancel, "cancel a job"),
                          ("log", cmd_log, "print job log"), ("inspect-tableau", cmd_inspect,
                          "EXPLICIT: open the working copy in Tableau Desktop")]:
        s = sub.add_parser(name, help=hlp)
        s.add_argument("job", nargs="?" if name != "cancel" else None, default="latest")
        s.set_defaults(func=fn)
    sub.add_parser("jobs", help="list jobs").set_defaults(func=cmd_jobs)
    o = sub.add_parser("open", help="open a preview in the browser (only on request)")
    o.add_argument("job", nargs="?", default="latest")
    o.add_argument("what", nargs="?", default="compare", help="compare | A | B | C | handoff")
    o.add_argument("--print-only", action="store_true")
    o.set_defaults(func=cmd_open)
    c = sub.add_parser("choose", help="pick a design (numbered prompt without KEY) and build the handoff")
    c.add_argument("job", nargs="?", default="latest")
    c.add_argument("key", nargs="?")
    c.set_defaults(func=cmd_choose)
    m = sub.add_parser("mark-verified", help="record that the Tableau workbook was opened and checked")
    m.add_argument("job")
    m.add_argument("--notes", required=True)
    m.set_defaults(func=cmd_mark_verified)
    ref = sub.add_parser("ref", help="reference library")
    rs = ref.add_subparsers(dest="ref_cmd", required=True)
    rs.add_parser("list")
    rs.add_parser("process")
    ra = rs.add_parser("add")
    g = ra.add_mutually_exclusive_group(required=True)
    g.add_argument("--url")
    g.add_argument("--screenshot")
    g.add_argument("--workbook")
    ra.add_argument("--meta", help="YAML file with title, creator, audience, decision, layout, tags, ...")
    ref.set_defaults(func=cmd_ref)
    sub.add_parser("app", help="open the desktop app (drop a CSV, get a validated .twb)").set_defaults(func=cmd_app)
    a = p.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
