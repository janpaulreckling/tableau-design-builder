# Examples: input vs. output

Each folder holds one real run of the tool: the files that went in and everything that came out.
Rebuild them with `.venv/bin/python scripts/build_examples.py`.

## `cash_close_review/`: November cash close, analyst review queue

**Business question:** a cash application analyst has 58 payments ($210,423.98) from the November
close. Which ones need review first, and why are they stuck?

**Data:** the BI export of the sibling project
[cash-reconciliation-engine](https://github.com/janpaulreckling/cash-reconciliation-engine).
Its records come from sandbox systems (Odoo 17, Stripe test mode, Plaid Sandbox), so the data
contains no real customers.

### Input

| File | What it is |
|---|---|
| `input/brief.yaml` | Plain-language dashboard request: audience, the decision it supports, and what they want to see |
| `input/cash_items.csv` | One row per payment or bank receipt (58 rows): amount, customer, match status, exception reason, severity, age |
| `input/close_status.csv` | One row per close period: the totals reported by the reconciliation pipeline, used as the control totals |

### Output

| File | What it is |
|---|---|
| `output/compare.html` | Side-by-side comparison of three structurally different designs, with the recommendation. **Start here** (open in any browser). |
| `output/preview_A.html`, `_B`, `_C` | One self-contained HTML preview per design: A *Review queue first*, B *Close status brief*, C *Matching diagnostics* |
| `output/tableau/close__design-A.twb` | **The generated Tableau workbook** for the recommended design. It opens in Tableau Desktop 2026.2+ and reads `cash_items.csv` from the same folder. |
| `output/tableau/handoff.md` | Build spec for the workbook: sheet mapping, zone geometry, filter actions, what was dropped and why, and a runtime checklist |
| `output/analysis.json` | How the brief was read: audience profile with the keyword cues behind it, and fields the data lacks |
| `output/verification.json` | Reconciliation: every metric recomputed from the rows and tied to the pipeline's control totals |
| `output/designs.json` | The three designs as structure: question, reading order, dominant view, drill model, zones |

### What the tool decided, and why

- **Audience:** classified as *operator*, based on cues in the brief such as "analyst", "cash application",
  "queue" and "triage". Design A, the review queue, is therefore recommended and built.
- **Numbers reconcile:** 58 payments, $210,423.98 cash, 75.9% auto-match rate, 14 payments and $35,165.25
  awaiting review. Every chart total in A ties to $35,165.25, and `verification.json` reports `"ok": true`.
- **Dashboard layout:** four views placed on existing sheets: the review KPI strip, the payment queue
  (sorted by severity, then age), exceptions by reason, and unmatched-cash aging. Clicking a reason or
  an aging bucket filters the queue.
- **Request refused rather than faked:** the brief asked to drill from a payment into its ERP invoice.
  The data has no `invoice_id`, so that action is listed as dropped in `handoff.md`, not built.

### Checks behind this example

- Headless workbook checks pass: well-formed XML, unique zone IDs, every zone points to a real
  sheet, no overlaps, all zones inside the 1280 x 860 canvas.
- Every column has a valid Tableau datatype (`string`, `integer`, `real`, `date`, `boolean`), and every
  field maps to a header in `cash_items.csv`.
- In this run, `handoff.md` says rendering is UNVERIFIED because nothing renders in the background. The same
  Design A build was opened and clicked through in Tableau Desktop 2026.2 on 2026-11-19 (see the main README).

Note: `handoff.md` records the data-path patch the tool made for local use. The copy in this folder
points to `.` instead, so it works wherever the repo is cloned.
