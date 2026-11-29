"use strict";
// Development only: fake window.pywebview.api for opening index.html in a plain browser.
// Responses mirror the real interface (see the A/B contract). Never loaded inside the app.
(function () {
  const wait = (v, ms) => new Promise((r) => setTimeout(() => r(v), ms || 300));
  const roles = [
    { role: "item_id", label: "Item ID", required: true, column: "item_id", confidence: "exact", candidates: ["item_id"] },
    { role: "amount_usd", label: "Amount (USD)", required: true, column: "amt_usd", confidence: "synonym", candidates: ["amt_usd", "amount_local"] },
    { role: "due_date", label: "Due date", required: true, column: null, confidence: "missing", candidates: ["posting_date", "created"] },
    { role: "owner", label: "Owner", required: false, column: null, confidence: "missing", candidates: [] },
  ];
  window.pywebview = { api: {
    pick_csv: () => wait({ ok: true, path: "/Users/demo/cash_items.csv" }, 100),
    pick_folder: () => wait({ ok: true, path: "/Users/demo/Documents/Tableau Output" }, 100),
    inspect: () => wait({
      ok: true, rows: 1842, columns: ["item_id", "amt_usd", "amount_local", "posting_date", "created", "owner"],
      template: { name: "finance_close", use_case: "Month-end close review", dashboard: "Cash items by status, age and owner",
        reasons: ["Found 3 of 3 required columns or close synonyms", "Item-level rows with an amount column"],
        warnings: ["No due date column found; ageing needs one."] },
      no_fit_reason: null, roles, default_out_dir: "/Users/demo/Documents/Tableau Output/finance_close",
    }, 500),
    assess: () => wait({ ok: true, template: { name: "finance_close" }, choices: [],
      assumptions: ["Open items are judged as of the reporting date."],
      reporting: { date: "2026-03-31", source: "inferred: the latest date in the file", overridable: false },
      warnings: [], reconciles: "the sum of the amount column" }, 300),
    build: (csv, r, form) => wait({
      ok: true, job_id: "job-demo", template: "finance_close", workbook: form.out_dir + "/finance_close 2026-11-29 151500/finance_close.twb",
      out_dir: form.out_dir + "/finance_close 2026-11-29 151500",
      validation: { ok: true, summary: "12 of 12 checks passed.", checks: { "XML well-formed": true, "Datatypes mapped": true } },
      reconciliation: form.control_total == null
        ? { status: "not_reconciled", detail: ["No control total supplied."] }
        : { status: "failed", detail: ["Dashboard total 1,249,000.00 vs control 1,250,000.00 (diff 1,000.00)."] },
      kpis: [{ label: "Open items", value: "312" }, { label: "Open amount", value: "$1.25M" }],
      status: { import: { label: "Import and data contract", state: "passed", detail: "1,842 rows read." },
        reconciliation: { label: "Reconciliation to a control total", what: "the sum of the amount column",
          state: form.control_total == null ? "not_run" : "failed", detail: "Only this figure is reconciled." },
        workbook: { label: "Workbook structure (headless)", state: "passed", detail: "Checked without Tableau." },
        rendering: { label: "Tableau rendering", state: "not_verified", detail: "Not checked in Tableau Desktop." },
        interaction: { label: "Tableau filter interaction", state: "not_verified", detail: "Not checked in Tableau Desktop." } },
      assumptions: [], reporting: { date: "2026-03-31", source: "inferred" }, action_summary: "",
      preview: null, warnings: [],
    }, 1500),
    open_in_tableau: () => wait({ ok: true }, 100),
    reveal: () => wait({ ok: true }, 100),
  } };
})();
