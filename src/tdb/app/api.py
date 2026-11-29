"""Python API exposed to the pywebview window (`js_api=Api()`).

Every public method returns a JSON-serialisable dict and never raises: a failure comes back as
`{"ok": False, "error": "<plain-English message>"}`. The pipeline itself stays in `tdb.jobs`;
this module only maps an analyst's CSV onto a template's column names, writes the generated
brief + dataset contract, calls `jobs.submit(..., foreground=True)` and shapes the result.
"""

from __future__ import annotations

import csv
import re
import secrets
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from .. import data as D
from .. import export, handoff, jobs, numparse, paths, pipeline, sla, status, twb_validate
from .. import templates as TL

TABLEAU_DESKTOP_BUNDLE = "com.tableausoftware.tableaudesktop"
MAX_UNMAPPED = 2  # required roles the analyst may map by hand before the file counts as "no fit"
# template columns whose values must parse, checked before the pipeline runs: column -> kind
NUMERIC = {"amount_usd": "number", "age_days": "whole number", "revenue_usd": "number",
           "cost_usd": "number", "units": "whole number", "actual_usd": "number", "budget_usd": "number",
           "prior_year_usd": "number", "sla_hours": "number", "open_amount": "number", "invoice_amount": "number",
           "amount": "number"}  # probability: its own column-level rule (src/tdb/numparse.py), never rounded
# template columns that must hold a date or timestamp (2026-03-31, 2026-03-31 14:05, 3/31/2026)
DATES = {"order_date", "period", "created_at", "resolved_at", "invoice_date", "due_date", "paid_date", "as_of_date",
         "close_date", "created_date"}

# contract keys that describe the SAMPLE's data conventions; for an analyst's file they come from the file or the user
USER_CHOICES = ("probability_unit", "duplicate_policy", "snapshot_complete", "as_of")

TIMESTAMPS = {"created_at", "resolved_at"}  # written as ISO timestamps, time of day kept (SLA hours need it)

# role -> analyst-facing label for datasets/cash_recon.yaml; other contracts carry their own `labels:`
LABELS = {
    "id": "Item ID", "date": "Cash date", "amount": "Amount (USD)", "customer": "Customer",
    "source": "Source", "status": "Match status", "tier": "Match tier", "exception_code": "Exception code",
    "exception": "Exception reason", "severity": "Severity", "age_days": "Age in days",
    "aging": "Aging bucket",
}

# template column -> accepted alternative headers (compared after normalising case and separators)
SYNONYMS: dict[str, list[str]] = {
    "source_id": ["id", "payment_id", "item_id", "receipt_id", "transaction_id", "txn_id", "sourceid"],
    "cash_date": ["date", "payment_date", "receipt_date", "posting_date", "transaction_date"],
    "amount_usd": ["amount", "amt", "amt_usd", "amount_usd_", "payment_amount", "value_usd", "usd_amount"],
    "customer": ["customer_name", "payer", "payer_name", "client", "account_name"],
    "source": ["channel", "source_system", "payment_source"],
    "status": ["match_status", "reconciliation_status", "recon_status", "state"],
    "match_tier": ["tier", "matching_tier", "match_rule", "match_level"],
    "exception_code": ["exception", "reason_code", "error_code"],
    "exception_reason": ["exception_description", "reason", "exception_text", "exception_desc"],
    "severity": ["priority", "risk"],
    "age_days": ["age", "days_open", "days_outstanding", "aging_days", "days_old"],
    "aging_bucket": ["aging", "age_bucket", "age_group", "aging_group", "bucket"],
    # sales_growth
    "order_id": ["order", "order_no", "order_number", "orderid", "invoice_id", "invoice_no", "transaction_id"],
    "order_date": ["date", "order_dt", "ordered_at", "order_datetime", "sale_date", "sales_date", "invoice_date",
                   "purchase_date", "transaction_date"],
    "product": ["product_name", "sku", "item", "item_name", "product_title", "description"],
    "category": ["product_category", "product_group", "department", "segment"],
    "region": ["sales_region", "territory", "market", "country", "area"],
    "revenue_usd": ["revenue", "sales", "sales_usd", "net_sales", "net_revenue", "total_sales", "sales_amount",
                    "amount", "line_total", "total"],
    "cost_usd": ["cost", "cogs", "cost_of_goods", "cost_of_goods_sold", "unit_cost_total", "total_cost"],
    "units": ["quantity", "qty", "unit_count", "units_sold", "items"],
    # finance_variance
    "period": ["month", "fiscal_month", "fiscal_period", "period_start", "posting_period", "reporting_period",
               "month_start", "date"],
    "department": ["dept", "cost_center", "cost_centre", "costcenter", "business_unit", "function", "team"],
    "account": ["gl_account", "account_name", "gl_account_name", "line_item", "expense_category", "cost_type"],
    "account_type": ["type", "gl_type", "account_class", "category_type", "pnl_type"],
    "actual_usd": ["actual", "actuals", "amount_actual", "actual_amount", "actual_spend", "actuals_usd", "spend"],
    "budget_usd": ["budget", "plan", "target", "budget_amount", "amount_budget", "planned", "plan_usd", "forecast"],
    "prior_year_usd": ["prior_year", "py", "py_actual", "last_year", "prior_year_actual", "ly"],
    # ops_sla (support tickets)
    "ticket_id": ["id", "ticket", "ticket_number", "case_id", "issue_id", "key"],
    "created_at": ["created", "opened", "created_date", "opened_at", "open_date", "submitted_at", "date"],
    "resolved_at": ["resolved", "closed_at", "closed_date", "resolved_date", "completed_at", "closed"],
    "priority": ["severity", "urgency"],
    "agent": ["assignee", "owner", "assigned_to", "handler"],
    "sla_hours": ["sla", "sla_target", "target_hours"],
    "sla_met": ["made_sla", "met_sla", "sla_achieved", "within_sla", "sla_met_flag", "sla_compliant"],
    # ar_aging (open invoices)
    "invoice_id": ["invoice", "invoice_no", "invoice_number", "inv_no", "document_no", "document_number", "doc_no"],
    "invoice_date": ["inv_date", "document_date", "doc_date", "invoice_dt", "billing_date", "date"],
    "due_date": ["due", "payment_due", "due_dt", "net_due_date", "payment_due_date"],
    "open_amount": ["outstanding", "balance", "amount_due", "residual", "open_balance", "balance_due",
                    "amount_outstanding", "amount_remaining", "remaining_amount"],
    "invoice_amount": ["amount", "invoice_total", "original_amount", "gross_amount", "total_amount", "total"],
    "payment_terms": ["terms", "payment_term", "credit_terms"],
    "collector": ["collector_name", "ar_owner", "account_manager", "credit_controller", "owner"],
    # pnl_margin (P&L lines); these three columns exist in no other template
    "line_item": ["line", "pnl_line", "account", "account_name", "gl_account", "gl_account_name", "description",
                  "account_description"],
    "segment": ["entity", "business_unit", "division", "segment_name", "profit_center", "profit_centre", "bu",
                "product_line", "region", "channel"],
    "scenario": ["version", "data_type", "amount_type", "plan_version", "scenario_name"],
}
# extra synonyms that only apply to contracts of one kind (so e.g. a sales file's 'type' is never read as category)
KIND_SYNONYMS: dict[str, dict[str, list[str]]] = {
    "ops": {"category": ["type", "issue_type", "queue", "topic", "complaint_type"]},
    # 'status' and 'paid' are scoped to receivables so they never claim an ops or cash column
    "receivables": {"invoice_status": ["status", "payment_status", "paid", "is_paid", "state"],
                    "paid_date": ["paid_on", "date_paid", "payment_date", "cleared_date", "clearing_date"],
                    "as_of_date": ["as_of", "run_date", "report_date", "snapshot_date", "aging_date"],
                    "customer": ["debtor", "customer_id", "bill_to", "sold_to"]},
    # amount_usd and category are shared with finance_close and sales_growth: P&L headers only for P&L contracts
    "pnl": {"amount_usd": ["amount", "net_amount", "balance", "value", "amount_lc", "net_value", "ytd_amount"],
            "category": ["class", "type", "account_type", "account_class", "account_category", "pnl_type",
                         "line_type", "category_name", "fs_category"]},
    # saas_retention (MRR by customer and month): every MRR header is scoped here, so no older template can take
    # one; mrr has no generic synonym ('amount', 'revenue'), so a sales or P&L file never qualifies as MRR
    "subscriptions": {
        "customer_id": ["account_id", "client_id", "subscriber_id", "company_id", "cust_id", "customer_number",
                        "customer_key", "account_number"],
        "customer_name": ["customer", "account_name", "company", "company_name", "client", "client_name", "account"],
        "segment": ["plan", "plan_name", "tier", "subscription_plan", "customer_segment", "package", "pricing_plan"],
        "month": ["period", "date", "billing_month", "invoice_month", "month_start", "snapshot_month",
                  "revenue_month", "billing_period"],
        "mrr": ["monthly_recurring_revenue", "mrr_usd", "recurring_revenue", "subscription_revenue", "mrr_amount",
                "monthly_mrr", "current_mrr"]},
    # sales_pipeline (CRM opportunities): every pipeline header is scoped here, so no older template can take one;
    # 'amount' only means a deal value inside a pipeline contract
    "pipeline": {
        "opportunity_id": ["opp_id", "opportunity_number", "deal_id", "id", "record_id", "opportunityid", "opp_number"],
        "opportunity_name": ["opp_name", "deal_name", "opportunity", "deal", "name", "deal_title"],
        "account_name": ["account", "customer", "customer_name", "company", "company_name", "client", "client_name"],
        "owner": ["opportunity_owner", "owner_name", "rep", "sales_rep", "account_executive", "ae", "salesperson",
                  "assigned_to", "deal_owner"],
        "segment": ["market_segment", "customer_segment", "territory", "team", "sales_team", "business_unit"],
        "stage": ["stage_name", "deal_stage", "sales_stage", "pipeline_stage", "opportunity_stage", "status"],
        "amount": ["deal_value", "deal_amount", "opportunity_amount", "amount_usd", "value", "total_value", "acv",
                   "tcv", "contract_value"],
        "probability": ["probability_pct", "win_probability", "prob", "close_probability", "likelihood",
                        "probability_percent"],
        "close_date": ["expected_close_date", "close", "closed_date", "closedate", "target_close_date", "date",
                       "expected_close"],
        "created_date": ["created", "created_at", "create_date", "createddate", "opened_date", "open_date"],
        "last_modified": ["last_modified_date", "lastmodifieddate", "modified", "modified_at", "updated",
                          "updated_at", "last_updated", "last_activity", "systemmodstamp"]},
}


def _norm(header: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", header.strip().lower()).strip("_")


class _UserError(Exception):
    """A problem the analyst can act on; the message is shown verbatim."""


def _fail(msg: str) -> dict[str, Any]:
    return {"ok": False, "error": msg}


def _contract(template: str) -> dict[str, Any]:
    """The dataset contract (roles, labels) the template reads its data through."""
    return D.load_config(TL.contract_path(template))


def _control_hint(contract: dict[str, Any]) -> str:
    """Help text under the control-total field: the contract's own hint, else which column gets summed."""
    if contract.get("control_hint"):
        return str(contract["control_hint"])
    return (f"Enter the expected sum of {_label(contract, 'amount')} across all rows. "
            "Without one, the result is shown as not reconciled.")


def _label(contract: dict[str, Any], role: str) -> str:
    return str((contract.get("labels") or {}).get(role) or LABELS.get(role, role))


def _iso_date(raw: str | None) -> str | None:
    """'2026-03-31', '2026-03-31 14:05[:00]', '2026-03-31T14:05:00', '3/31/2026[ 14:05]' -> '2026-03-31'
    (None when it is not a date or timestamp)."""
    ts = sla.parse_ts(raw)
    return ts.date().isoformat() if ts else None


def _iso_ts(raw: str | None) -> str | None:
    """'3/31/2026 14:05' -> '2026-03-31 14:05' (seconds kept when present); None when not a timestamp."""
    ts = sla.parse_ts(raw)
    if ts is None:
        return None
    return ts.strftime("%Y-%m-%d %H:%M:%S" if ts.second else "%Y-%m-%d %H:%M")


def _header(csv_path: Path) -> tuple[list[str], int]:
    if not csv_path.is_file():
        raise _UserError(f"The file {csv_path} does not exist.")
    with csv_path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        header = [h.strip() for h in next(reader, [])]
        rows = sum(1 for r in reader if any(c.strip() for c in r))
    if not header or all(not h for h in header):
        raise _UserError("The CSV has no header row, so its columns cannot be recognised.")
    if rows == 0:
        raise _UserError("The CSV has a header but no data rows.")
    return header, rows


def _filled_columns(csv_path: Path) -> set[str]:
    """Header names (stripped) of the columns that hold at least one non-blank value."""
    with csv_path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        header = [h.strip() for h in next(reader, [])]
        filled: set[str] = set()
        for row in reader:
            filled.update(h for h, v in zip(header, row, strict=False) if v.strip())
            if len(filled) == len(header):
                break
    return filled


def _day_first(raw: str | None) -> bool:
    """'31/03/2026' style: unreadable as US m/d/Y but readable as d/m/Y (never silently swapped)."""
    m = re.match(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})", raw or "")
    return m is not None and int(m.group(1)) > 12 and int(m.group(2)) <= 12


def _check_types(csv_path: Path, mapping: dict[str, str], contract: dict[str, Any]) -> None:
    """Fail early, in plain English, when a mapped numeric column holds text (e.g. 'Widget' as the amount)
    or a mapped date column holds something that is not a date. Supported formats: numbers per src/tdb/numparse.py
    (1,234.56 / $1,234.56 / (1,234.56)); dates ISO 2026-03-31 or US 3/31/2026, with an optional time."""
    checks = {user: (col, NUMERIC.get(col, "date")) for col, user in mapping.items()
              if col in NUMERIC or col in DATES}
    if not checks:
        return
    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        for n, row in enumerate(csv.DictReader(f), start=2):
            for user, (col, kind) in checks.items():
                raw = row.get(user)
                if not (raw or "").strip():
                    continue
                where = f"Column '{user}' is mapped to {_label(contract, _role_of(contract, col))}"
                if kind == "date":
                    if _iso_date(raw) is not None:
                        continue
                    hint = (" It looks day-first (31/03/2026); only ISO 2026-03-31 or US 3/31/2026 are read, so "
                            "convert the column first." if _day_first(raw) else "")
                    raise _UserError(f"{where}, which needs a date such as 2026-03-31 or 3/31/2026, but row {n} "
                                     f"contains '{raw}'.{hint} Choose a different column or fix the file.")
                try:
                    v = D.parse_number(raw)
                    ok = kind == "number" or v.is_integer()
                except ValueError:
                    ok = False
                if not ok:
                    raise _UserError(f"{where}, which needs a {kind} ({numparse.NUMBER_FORMATS}), but row {n} "
                                     f"contains '{raw}'. Choose a different column or fix the file.")


def _probability_column(csv_path: Path, user_roles: dict[str, str],
                        cfg: dict[str, Any]) -> numparse.ProbabilityUnit | None:
    """The probability unit exactly as the pipeline will decide it (open deals after duplicate resolution), so the
    app and the CLI agree. None while duplicate IDs still need a policy: that question is asked first, and the
    next assess decides the unit. Raises _UserError for bad values."""
    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    try:
        return pipeline.probability_unit(rows, user_roles, cfg)
    except pipeline.DuplicateIdError:
        return None
    except numparse.InputValueError as exc:
        raise _UserError(str(exc)) from exc


def _role_of(contract: dict[str, Any], col: str) -> str:
    return next((r for r, c in contract["roles"].items() if c == col), col)


def _propose(header: list[str], contract: dict[str, Any], required: set[str]) -> list[dict[str, Any]]:
    """One entry per contract role: exact header match first, then synonyms, else missing."""
    roles: dict[str, str] = contract["roles"]
    exact_cols = {col for col in roles.values() if col in header}
    claimed = set(exact_cols)
    out: list[dict[str, Any]] = []
    plan: dict[str, tuple[str | None, str]] = {}
    for role, col in roles.items():
        if col in header:
            plan[role] = (col, "exact")
            continue
        same = next((h for h in header if h not in claimed and _norm(h) == _norm(col)), None)
        if same:  # same name up to case, spaces and punctuation ("Aging Bucket" -> aging_bucket)
            claimed.add(same)
            plan[role] = (same, "exact")
            continue
        kind_extra = KIND_SYNONYMS.get(str(contract.get("kind")), {}).get(col, [])
        wanted = {_norm(s) for s in [*SYNONYMS.get(col, []), *kind_extra]}
        hit = next((h for h in header if h not in claimed and _norm(h) in wanted), None)
        if hit:
            claimed.add(hit)
            plan[role] = (hit, "synonym")
        else:
            plan[role] = (None, "missing")
    free = [h for h in header if h and h not in claimed]
    for role, col in roles.items():
        chosen, conf = plan[role]
        cands = ([chosen] if chosen and conf == "synonym" else []) + free
        out.append({"role": role, "label": _label(contract, role), "required": col in required,
                    "column": chosen, "confidence": conf, "candidates": cands})
    return out


def _required_columns(template: str | None = None) -> set[str]:
    """Required columns of one template, or of every template when none is named."""
    cols: set[str] = set()
    for name, spec in TL.load_manifest().items():
        if template in (None, name):
            cols.update(spec.get("required", []))
    return cols


def _plain_number(raw: str, kind: str) -> str:
    """'$2,082.08' -> '2082.08', '(3)' -> '-3'; blanks and unparseable text stay as they are
    (_check_types reports the latter before a build)."""
    if not raw.strip():
        return raw
    try:
        v = D.parse_number(raw)
    except ValueError:
        return raw
    return f"{v:.2f}" if kind == "number" else str(int(round(v)))  # never 1e+06


def _write_renamed(src: Path, dest: Path, mapping: dict[str, str], target_cols: list[str]) -> list[str]:
    """Copy `src` to `dest` with the mapped headers renamed to the template's column names.

    Unmapped template columns are appended blank so the workbook's fields exist; returns those names.
    Columns the template does not know pass through unchanged. `src` is never modified.
    """
    rename = {user: target for target, user in mapping.items()}
    dest.parent.mkdir(parents=True, exist_ok=True)
    with src.open(newline="", encoding="utf-8-sig") as fin, dest.open("w", newline="", encoding="utf-8") as fout:
        reader = csv.reader(fin)
        header = [h.strip() for h in next(reader)]
        new_header = [rename.get(h, h) for h in header]
        blank = [c for c in target_cols if c not in new_header]
        writer = csv.writer(fout)
        writer.writerow(new_header + blank)
        pad = [""] * len(blank)
        # Tableau reads a column as numeric only if every value is a plain number: '$2,082.08' -> 2082.08
        numeric = [i for i, h in enumerate(new_header) if h in NUMERIC]
        # ticket timestamps keep their time of day (the SLA hours are computed from them), but in one ISO form
        dates = [i for i, h in enumerate(new_header) if h in DATES and h not in TIMESTAMPS]
        stamps = [i for i, h in enumerate(new_header) if h in TIMESTAMPS]
        for row in reader:
            if any(c.strip() for c in row):
                row = row + [""] * (len(header) - len(row))
                for i in numeric:
                    row[i] = _plain_number(row[i], NUMERIC[new_header[i]])
                for i in dates:  # '3/31/2026' -> '2026-03-31' so Tableau reads a date
                    row[i] = _iso_date(row[i]) or row[i]
                for i in stamps:  # '3/31/2026 14:05' -> '2026-03-31 14:05'; blank resolved_at stays blank
                    row[i] = _iso_ts(row[i]) or row[i]
                writer.writerow(row + pad)
    return blank


@dataclass
class _Prepared:
    template_name: str
    contract: dict[str, Any]
    mapping: dict[str, str]
    cfg: dict[str, Any]
    job_root: Path
    data_dir: Path
    data_file: str
    dataset_path: Path
    template: dict[str, Any]
    warnings: list[str]
    choices: list[dict[str, Any]]
    vd: D.VerifiedData | None


def _reconciles(contract: dict[str, Any]) -> str:
    return status.RECONCILES.get(str(contract.get("kind") or "cash"), "")


def export_build(parent: Path, base: str, writers: dict[str, Any], workbook: str, vd: D.VerifiedData,
                 prep: _Prepared, source_csv: Path) -> dict[str, Any]:
    """Publish the build into a new folder under `parent` (src/tdb/export.py) with a handoff that names the final,
    relative file names, the five validation statuses, the assumptions and the policies applied."""
    result: dict[str, Any] = {}

    def finalize(stage: Path, check: dict[str, Any]) -> dict[str, str]:
        result["status"] = status.build_status(vd, check, prep.template_name)
        files = sorted([*writers, "handoff.md"])
        return {"handoff.md": handoff.export_markdown(prep.template_name, files, check, result["status"], vd,
                                                      status.action_summary(vd), source_csv.name)}

    out = export.publish(parent, base, writers, workbook, finalize, protect=(source_csv,))
    out["validation"] = {"ok": bool(out["validation"]["ok"]), "summary": twb_validate.summary(out["validation"]),
                         "checks": out["validation"]["checks"]}
    return out | {"status": result["status"]}


class Api:
    """Methods the UI calls via `window.pywebview.api.<name>(...)`."""

    # ---- dialogs -------------------------------------------------------------------------
    def _dialog(self, kind: Any, **kw: Any) -> dict[str, Any]:
        try:
            import webview

            if not webview.windows:
                return _fail("cancelled")
            res = webview.windows[0].create_file_dialog(kind, **kw)
            if not res:
                return _fail("cancelled")
            return {"ok": True, "path": str(Path(res if isinstance(res, str) else res[0]).resolve())}
        except Exception as exc:
            return _fail(f"The file dialog could not be opened: {exc}")

    def pick_csv(self) -> dict[str, Any]:
        import webview

        return self._dialog(webview.FileDialog.OPEN, allow_multiple=False,
                            file_types=("CSV files (*.csv)",))

    def pick_folder(self) -> dict[str, Any]:
        import webview

        return self._dialog(webview.FileDialog.FOLDER)

    # ---- inspect -------------------------------------------------------------------------
    def inspect(self, csv_path: str) -> dict[str, Any]:
        try:
            return self._inspect(Path(csv_path))
        except _UserError as exc:
            return _fail(str(exc))
        except Exception as exc:
            return _fail(f"Could not read this file: {exc}")

    def _inspect(self, csv_path: Path) -> dict[str, Any]:
        header, rows = _header(csv_path)
        filled = _filled_columns(csv_path)
        # Try every template with its own contract: which one reads this file?
        fits: list[tuple[int, int, int, str, list[dict[str, Any]], dict[str, Any], dict[str, Any]]] = []
        near: list[tuple[int, int, str, list[dict[str, Any]], dict[str, Any], dict[str, Any]]] = []
        known = {_norm(c) for spec in TL.load_manifest().values()
                 for c in [*spec.get("required", []), *spec.get("optional", [])]}
        closest: tuple[int, int, str, list[dict[str, Any]], dict[str, Any]] | None = None
        for idx, name in enumerate(TL.load_manifest()):
            contract = _contract(name)
            roles = _propose(header, contract, _required_columns(name))
            mapping = {contract["roles"][r["role"]]: r["column"] for r in roles if r["column"]}
            unmapped = [r for r in roles if r["required"] and not r["column"]]
            if closest is None or len(unmapped) < closest[0]:
                closest = (len(unmapped), idx, name, roles, contract)
            try:
                hit, warnings = self._match(csv_path, mapping, contract, name)
                hit["warnings"] = warnings
                hit["reasons"] = [x for x in hit["reasons"] if x != "chosen with --template"]
                # required columns that exist but hold no value rank the template last (empty extra columns)
                empty = sum(1 for col, user in mapping.items() if col in _required_columns(name) and user not in filled)
                fits.append((empty, -len(mapping), idx, name, roles, contract, hit))
                continue
            except TL.TemplateError:
                pass
            # stand-ins: unused columns that are not themselves a known template column (as_of_date
            # is never "the amount"); with none left, the data really lacks the column -> no fit.
            free = [c for c in header if c and c not in mapping.values() and _norm(c) not in known]
            tpl = self._match_if_user_maps(csv_path, name, mapping, contract, unmapped, free)
            if tpl is not None:
                near.append((len(unmapped), idx, name, roles, contract, tpl))
        pool = [t[1:] for t in sorted(fits, key=lambda t: t[:3])] or sorted(near, key=lambda t: t[:2])
        template: dict[str, Any] | None = None
        no_fit: str | None = None
        if pool:
            _, _, chosen, roles, contract, template = pool[0]
        else:
            assert closest is not None
            _, _, chosen, roles, contract = closest
            unmapped = [r for r in roles if r["required"] and not r["column"]]
            missing = [f"{r['label']} ({contract['roles'][r['role']]})" for r in unmapped]
            no_fit = (f"No template fits {csv_path.name}. Missing required column(s): {', '.join(missing)}."
                      if missing else f"No template fits {csv_path.name}.")
        return {"ok": True, "rows": rows, "columns": header, "template": template, "no_fit_reason": no_fit,
                "roles": roles, "contract": chosen, "control_hint": _control_hint(contract),
                "default_out_dir": str(Path.home() / "Documents" / "Tableau Design Builder" / _norm(csv_path.stem))}

    def _match_if_user_maps(self, csv_path: Path, template: str, mapping: dict[str, str], contract: dict[str, Any],
                            unmapped: list[dict[str, Any]], free: list[str]) -> dict[str, Any] | None:
        """Required roles the app could not recognise don't sink the file while unused columns remain:
        the template is matched as if the analyst picks one for each, and the confirm screen asks them to.
        Value checks are skipped here (the stand-in columns are arbitrary); build re-runs the full match."""
        req_cols = _required_columns(template)
        required = [r for r in contract["roles"] if contract["roles"][r] in req_cols]
        # Only a near-fit qualifies: most required roles recognised, at most MAX_UNMAPPED left to the analyst.
        # A file about something else (sales, HR) must still end in "no template fits".
        if not unmapped or len(unmapped) > MAX_UNMAPPED or len(free) < len(unmapped) \
                or len(required) - len(unmapped) < len(required) // 2 + 1:
            return None
        provisional = dict(mapping)
        for r, col in zip(unmapped, free, strict=False):
            provisional[contract["roles"][r["role"]]] = col
        try:
            tpl, _ = self._match(csv_path, provisional, contract, template)
        except TL.TemplateError:
            return None
        names = ", ".join(r["label"] for r in unmapped)
        tpl["reasons"] = [f"{len(required) - len(unmapped)} of {len(required)} required columns recognised",
                          f"choose the column for: {names}"]
        tpl["warnings"] = [f"Choose which column holds: {names}. The template needs it."]
        return tpl

    def _match(self, csv_path: Path, mapping: dict[str, str], contract: dict[str, Any],
               override: str | None) -> tuple[dict[str, Any], list[str]]:
        """Match on the header as given; if that fails, on the header after renaming to template names."""
        try:
            m = TL.match(csv_path, override)
        except TL.TemplateError:
            import tempfile

            with tempfile.TemporaryDirectory(prefix="tdb-match-") as tmp:
                renamed = Path(tmp) / csv_path.name
                _write_renamed(csv_path, renamed, mapping, [])
                m = TL.match(renamed, override)
        return ({"name": m.name, "use_case": m.use_case, "dashboard": m.dashboard,
                 "reasons": m.reasons, "warnings": m.warnings, "data_file": m.data_file}, m.warnings)

    # ---- assess + build ------------------------------------------------------------------
    def assess(self, csv_path: str, roles: dict[str, str], form: dict[str, Any]) -> dict[str, Any]:
        """Before generation: the material assumptions, the reporting date and its source, and the choices the file
        needs (probability unit, duplicate IDs, snapshot completeness). Writes nothing outside the app's work folder."""
        try:
            prep = self._prepare(Path(csv_path), roles or {}, form or {}, need_form=False)
            try:
                return {"ok": True, "template": prep.template, "choices": prep.choices,
                        "assumptions": prep.vd.assumptions if prep.vd else [],
                        "reporting": prep.vd.reporting if prep.vd else {},
                        "warnings": prep.warnings + (prep.vd.warnings if prep.vd else []),
                        "reconciles": _reconciles(prep.contract)}
            finally:
                shutil.rmtree(prep.job_root, ignore_errors=True)
        except _UserError as exc:
            return _fail(str(exc))
        except (Exception, SystemExit) as exc:
            return _fail(f"The file could not be checked: {exc}")

    def build(self, csv_path: str, roles: dict[str, str], form: dict[str, Any]) -> dict[str, Any]:
        try:
            return self._build(Path(csv_path), roles or {}, form or {})
        except _UserError as exc:
            return _fail(str(exc))
        except (Exception, SystemExit) as exc:
            return _fail(f"The workbook could not be built: {exc}")

    def _prepare(self, csv_path: Path, roles: dict[str, str], form: dict[str, Any], need_form: bool = True) -> _Prepared:
        header, _rows = _header(csv_path)
        ct = form.get("control_total")
        control: float | None = None
        if ct not in (None, ""):
            try:
                control = numparse.parse_amount(str(ct))
            except numparse.InputValueError as exc:
                raise _UserError(f"The control total '{ct}' is not a number.") from exc

        # roles: {role: user header}; the template (and so the contract) is the one the roles belong to: first the
        # templates that know every role sent (role names like id, date, amount are shared, so a template whose
        # required roles are all generic would otherwise take a file that lacks one role of its own template),
        # then the one missing the fewest required roles
        override = str(form["template"]) if form.get("template") else None
        if override and override not in TL.load_manifest():
            raise _UserError(f"Unknown template '{override}'; available: {', '.join(sorted(TL.load_manifest()))}.")
        ranked = []
        for idx, name in enumerate(TL.load_manifest()):
            if override and name != override:
                continue
            c = _contract(name)
            req = _required_columns(name)
            lacking = [r for r, col in c["roles"].items() if col in req and not roles.get(r)]
            foreign = [r for r in roles if r not in c["roles"]]
            ranked.append((len(foreign), len(lacking), idx, name, c, req))
        _, _, _, tname, contract, required = min(ranked, key=lambda t: t[:3])
        mapping: dict[str, str] = {}  # template column -> user header
        for role, col in contract["roles"].items():
            chosen = roles.get(role)
            if chosen:
                if chosen not in header:
                    raise _UserError(f"Column '{chosen}' (for {_label(contract, role)}) is not in the CSV.")
                mapping[col] = chosen
        used = list(mapping.values())
        dupes = sorted({h for h in used if used.count(h) > 1})
        if dupes:
            raise _UserError(f"Column(s) {', '.join(dupes)} are mapped to more than one field.")
        absent = [f"{_label(contract, r)} ({c})" for r, c in contract["roles"].items()
                  if c in required and c not in mapping]
        if absent:
            raise _UserError(f"Required column(s) missing: {', '.join(absent)}. Map each one to a column "
                             "in your file, or add it to the CSV and try again.")
        _check_types(csv_path, mapping, contract)

        # The shipped contract describes the SAMPLE; its data conventions never carry over to an analyst's file.
        cfg = {k: v for k, v in contract.items() if k not in USER_CHOICES}
        choices: list[dict[str, Any]] = []
        if form.get("duplicate_policy"):
            cfg["duplicate_policy"] = str(form["duplicate_policy"])
        prob_col = mapping.get(contract["roles"].get("probability", "\0"))
        if prob_col and contract.get("kind") == "pipeline":
            unit_choice = str(form.get("probability_unit") or "").strip().lower() or None
            if unit_choice:  # only an answer from the analyst is "set explicitly"; otherwise the pipeline decides
                cfg["probability_unit"] = unit_choice
            user_roles = {r: mapping[c] for r, c in contract["roles"].items() if c in mapping}
            unit = _probability_column(csv_path, user_roles, cfg)
            if unit is not None and unit.ambiguous:
                choices.append({"key": "probability_unit", "label": f"How should '{prob_col}' be read?",
                                "detail": f"Open deals only: {unit.source}.",
                                "options": [{"value": "fraction", "label": "Fractions: 0.25 means 25%"},
                                            {"value": "percent", "label": "Percentage points: 0.25 means 0.25%"}]})
        if form.get("snapshot_complete") is not None and form.get("snapshot_complete") != "":
            cfg["snapshot_complete"] = form["snapshot_complete"] in (True, "true", "yes", "1")
        as_of = str(form.get("as_of") or "").strip()
        if as_of:
            if _iso_date(as_of) is None:
                raise _UserError(f"The as-of date '{as_of}' is not a date such as 2026-03-31.")
            cfg["as_of"] = _iso_date(as_of)

        job_root = paths.work_dir() / "app" / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + "-" + secrets.token_hex(3))
        data_dir = job_root / "data"
        try:
            tpl, tpl_warnings = self._match(csv_path, mapping, contract, tname)
        except TL.TemplateError as exc:
            raise _UserError(str(exc)) from exc
        data_file = tpl["data_file"]
        blank = _write_renamed(csv_path, data_dir / data_file, mapping, list(contract["roles"].values()))
        warnings = list(tpl_warnings)
        warnings += [f"Column '{u}' in your file was read as '{t}'." for t, u in mapping.items() if t != u]
        warnings += [f"Optional column '{c}' is not in your file; it is left blank, so charts that use it "
                     "will be empty." for c in blank]
        cfg.update({"name": "app_" + _norm(csv_path.stem), "label": csv_path.name,
                    "primary_source": str(data_dir), "fallback_source": str(data_dir),
                    "tables": {"items": data_file}, "control_total": control})
        dataset_path = job_root / "dataset.yaml"
        dataset_path.write_text(yaml.safe_dump(cfg, sort_keys=False))
        prep = _Prepared(tname, contract, mapping, cfg, job_root, data_dir, data_file, dataset_path, tpl, warnings,
                         choices, None)
        if choices:
            return prep
        try:
            prep.vd = D.load(dataset_path)
        except pipeline.DuplicateIdError as exc:
            choices.append({"key": "duplicate_policy", "label": "Repeated opportunity IDs", "detail": str(exc),
                            "options": [{"value": "last_row", "label": "Use the last row of each (the export lists "
                                                                       "history oldest first)"},
                                        {"value": "exclude", "label": "Leave those opportunities out"}]})
            return prep
        except numparse.InputValueError as exc:
            shutil.rmtree(job_root, ignore_errors=True)
            raise _UserError(str(exc)) from exc
        if prep.vd.config.get("kind") == "subscriptions" and "snapshot_complete" not in cfg \
                and any("NOT confirmed" in a for a in prep.vd.assumptions):
            choices.append({"key": "snapshot_complete", "label": "Does this export list every paying customer in "
                            "every month?", "detail": "Customers without a row in a later month are counted as churned. "
                            "That is only right for a complete monthly snapshot.",
                            "options": [{"value": "true", "label": "Yes, it is a complete monthly snapshot"},
                                        {"value": "false", "label": "Not sure: build, and flag churn as unconfirmed"}]})
        return prep

    def _build(self, csv_path: Path, roles: dict[str, str], form: dict[str, Any]) -> dict[str, Any]:
        audience = str(form.get("audience") or "").strip()
        decision = str(form.get("decision") or "").strip()
        if not audience or not decision:
            raise _UserError("Please fill in both the audience and the decision this dashboard supports.")
        out_raw = str(form.get("out_dir") or "").strip()
        if not out_raw:
            raise _UserError("Please choose an output folder.")
        parent = Path(out_raw).expanduser().resolve()
        prep = self._prepare(csv_path, roles, form)
        pending = [c for c in prep.choices if not (c["key"] == "snapshot_complete" and "snapshot_complete" in form)]
        if pending:
            shutil.rmtree(prep.job_root, ignore_errors=True)
            raise _UserError("Please answer first: " + "; ".join(c["label"] for c in pending))
        brief = {"title": f"{csv_path.stem} - dashboard", "audience": audience, "primary_decision": decision}
        brief_path = prep.job_root / "brief.yaml"
        brief_path.write_text(yaml.safe_dump(brief, sort_keys=False))

        job_id = jobs.submit(brief_path, prep.dataset_path, mode="auto", foreground=True, template=prep.template_name)
        jd = jobs.job_dir(job_id)
        st = jobs.read_status(jd)
        if st.get("state") != "handoff_ready":
            raise _UserError(f"The pipeline stopped ({st.get('state')}): {st.get('error', 'unknown error')}")
        vd = D.load(prep.dataset_path)
        built = jd / "tableau"
        twb_src = next(built.glob("*.twb"))
        wb_data = jd / "workbook_data" / prep.data_file  # the CSV copy the workbook reads (adds derived columns)
        export = export_build(parent, f"{prep.template_name} - {csv_path.stem}", {
            twb_src.name: lambda dest: dest.write_text(
                handoff._point_at_data(twb_src.read_text(encoding="utf-8"), Path(".")), encoding="utf-8"),
            prep.data_file: lambda dest: shutil.copy2(wb_data if wb_data.exists() else prep.data_dir / prep.data_file,
                                                      dest)},
            twb_src.name, vd, prep, source_csv=csv_path)
        kpis = [{"label": m.label, "value": D.fmt(m), "delta": D.fmt_delta(m)} for m in vd.metrics.values()
                if m.provenance != "not-reported"]
        previews = sorted(jd.glob("preview_*.html"))
        return {"ok": True, "job_id": job_id, "template": prep.template["name"], "workbook": export["workbook"],
                "out_dir": export["folder"], "files": export["files"],
                "validation": export["validation"], "status": export["status"],
                "reconciliation": vd.reconciliation, "kpis": kpis, "assumptions": vd.assumptions,
                "reporting": vd.reporting, "action_summary": status.action_summary(vd),
                "preview": str(previews[0]) if previews else None, "warnings": prep.warnings + vd.warnings}

    # ---- macOS helpers -------------------------------------------------------------------
    def open_in_tableau(self, path: str) -> dict[str, Any]:
        # Prefer Tableau Desktop: when Tableau Public is the default .twb app, it opens the workbook
        # but refuses to save it (Public only saves extracts to the web). Fall back to the default app.
        desktop = self._open(["-b", TABLEAU_DESKTOP_BUNDLE, path], path)
        return desktop if desktop.get("ok") else self._open([path], path)

    def reveal(self, path: str) -> dict[str, Any]:
        return self._open(["-R", path], path)

    def _open(self, args: list[str], path: str) -> dict[str, Any]:
        if not Path(path).exists():
            return _fail(f"{path} no longer exists.")
        try:
            subprocess.run(["open", *args], check=True, capture_output=True, timeout=15)
        except Exception as exc:
            return _fail(f"Could not open {path}: {exc}")
        return {"ok": True}
