"""Five separate validation statuses for a build, so a successful build never implies all of them passed.

1. import          the CSV met the data contract (columns mapped, numbers and dates readable, choices made)
2. reconciliation  one named figure tied to an outside control total the analyst typed (or not run / failed)
3. workbook        the .twb's structure was validated headlessly (XML, fields, datatypes, layout, data path)
4. rendering       the TEMPLATE revision was opened in Tableau Desktop and looked right (templates/verification.yaml)
5. interaction     the TEMPLATE revision's filter actions were clicked through in Tableau Desktop

3 does not prove 4; 2 checks one figure, not every KPI; 4 and 5 are recorded per template revision (sha256), so a
template edit makes them stale, and they never cover the analyst's own data in Tableau.
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from . import paths, pipeline, receivables, saas
from .pnl import label as month_label

VERIFICATION = paths.ROOT / "templates" / "verification.yaml"
# what the control total of each kind is compared with (src/tdb/data.py: the _reconcile* functions)
RECONCILES = {"cash": "the sum of the amount column", "sales": "total revenue (sum of the amount column)",
              "variance": "total actuals (sum of the actual column)", "ops": "the ticket count",
              "receivables": "the open amount over unpaid invoices", "pnl": "the plain sum of the amount column",
              "subscriptions": "ending MRR of the latest month", "pipeline": "the open pipeline"}
LABELS = {"import": "Import and data contract", "reconciliation": "Reconciliation to a control total",
          "workbook": "Workbook structure (headless)", "rendering": "Tableau rendering",
          "interaction": "Tableau filter interaction"}


def template_sha(name: str) -> str:
    return hashlib.sha256((paths.ROOT / "templates" / f"{name}.twb").read_bytes()).hexdigest()


def verification(name: str, path: Path = VERIFICATION) -> dict[str, Any]:
    """The Desktop record for the template's CURRENT revision: rendering / interaction each verified, stale (an
    earlier revision was checked) or not_verified, plus the record itself."""
    records: list[dict[str, Any]] = ((yaml.safe_load(path.read_text()) or {}).get(name) or []) if path.exists() else []
    sha = template_sha(name)
    current = [r for r in records if r.get("sha256") == sha]
    out: dict[str, Any] = {"sha256": sha[:12]}
    for key in ("rendering", "interaction"):
        hit = next((r for r in reversed(current) if r.get(key) is True), None)
        if hit:
            out[key] = {"state": "verified", "detail": f"template revision {sha[:12]} checked in {hit['tableau']} on "
                        f"{hit['date']}" + (f" ({hit['evidence']})" if hit.get("evidence") else "")}
        elif any(r.get(key) is True for r in records):
            out[key] = {"state": "stale", "detail": "an earlier template revision was checked; the current one "
                        f"({sha[:12]}) has not been"}
        else:
            out[key] = {"state": "not_verified", "detail": "not checked in Tableau Desktop"}
    return out


def build_status(vd: Any, check: dict[str, Any], template: str) -> dict[str, dict[str, Any]]:
    kind = vd.config.get("kind") or "cash"
    unconfirmed = [w for w in vd.warnings if "not confirmed" in w.lower()]
    rec = vd.reconciliation or {}
    rec_state = {"verified": "passed", "failed": "failed"}.get(rec.get("status", ""), "not_run")
    ver = verification(template)
    tail = " This exported workbook itself has not been opened in Tableau."
    status = {
        "import": {"state": "passed_with_warnings" if unconfirmed else "passed",
                   "detail": f"{len(vd.items):,} rows read; required columns mapped; numbers and dates parsed under the "
                             "stated formats." + (" Unconfirmed: " + " ".join(unconfirmed) if unconfirmed else "")},
        "reconciliation": {"state": rec_state, "what": RECONCILES.get(kind, ""),
                           "detail": " ".join(rec.get("detail", [])) + (
                               "" if rec_state == "not_run" else
                               " Only this figure is reconciled; the other KPIs are recomputed from the same rows "
                               "but not checked against an outside number.")},
        "workbook": {"state": "passed" if check.get("ok") else "failed",
                     "detail": "XML, field references, datatypes, layout and the relative data path were checked "
                               "without Tableau."},
        "rendering": {"state": ver["rendering"]["state"], "detail": ver["rendering"]["detail"] + "." + tail},
        "interaction": {"state": ver["interaction"]["state"], "detail": ver["interaction"]["detail"] + "." + tail},
    }
    for k, v in status.items():
        v["label"] = LABELS[k]
    return status


def _money(v: float) -> str:
    from .fmt import money
    return money(v)


def action_summary(vd: Any) -> str:
    """One computed line naming what needs action, when the data supports it ('' otherwise). No invented fields."""
    kind = vd.config.get("kind")
    if kind == "pipeline":
        m = pipeline.compute_metrics(vd.items, vd.roles, vd.config)
        n = m["past_due_count"]
        return f"{n} past-due deal{'s' if n != 1 else ''} · {_money(m['past_due_amt'])}" if n else ""
    if kind == "receivables":
        as_of, invs = receivables.classify_rows(vd.items, vd.roles, vd.config)
        late = [i for i in invs if i.overdue > 0]
        return f"{len(late)} overdue invoice{'s' if len(late) != 1 else ''} · {_money(sum(i.overdue for i in late))}" \
            if late else ""
    if kind == "subscriptions":
        book = saas.classify(vd.items, vd.roles, vd.config)
        lost = book.churned_now()
        return (f"{len(lost)} customer{'s' if len(lost) != 1 else ''} churned in {month_label(book.latest)}"
                if lost and book.latest else "")
    return ""


def record_template(name: str, tableau: str, rendering: bool, interaction: bool, checks: list[str],
                    evidence: str = "", path: Path = VERIFICATION) -> None:
    """Append a Desktop check for the template's current revision (used after a manual acceptance pass)."""
    data = (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}
    data.setdefault(name, []).append({"sha256": template_sha(name), "date": date.today().isoformat(),
                                      "tableau": tableau, "rendering": rendering, "interaction": interaction,
                                      "checks": checks, "evidence": evidence})
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
