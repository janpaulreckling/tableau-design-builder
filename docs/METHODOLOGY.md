# Methodology & AI validation

How this tool was built with AI assistance, which visualization principles it encodes, and how its
output is checked. Written for the CIS 9655 presentation (December 2026).

## Roles and tools

| Role | Who / what | Responsibility |
|---|---|---|
| Product owner, business analyst, final QA | Human (author) | Requirements, template choice, design standards, acceptance in Tableau Desktop |
| Implementation partner | Claude Code (Opus) | Python package, generators, tests, documentation |
| Research and diagnosis | Claude subagents (Sonnet) | Web research on dashboard templates; bisection of a Tableau rendering bug |
| Independent reviewer | Separate Claude session in a parallel terminal pane (supervisor) | Reads the diff and generated `.twb` files, reports defects with file:line and a fix |
| Second opinion | Another AI model (Gemini) given the code dump | Gap list against the spec; only new items were adopted |

Working rules (see [`CLAUDE.md`](../CLAUDE.md)): finish and test before explaining, strict MVP scope,
no task is done on code reading alone, and every Tableau idiom is copied from a workbook Tableau Desktop
itself saved.

## CIS 9655 principles built into the code

| Principle | Where it lives |
|---|---|
| **Data and task abstraction** (Munzner) | Each template has a dataset contract (`datasets/*.yaml`) that names semantic roles (date, amount, budget, department) and the business task (`kind: cash`, `sales`, `variance`, `ops`, `receivables`, `pnl`, `subscriptions`, `pipeline`). Template matching uses roles, not file names. |
| **Spatial position first** (Cleveland & McGill) | Main comparisons are horizontal bars on a common zero baseline; KPI cards carry the exact numbers. |
| **Single-accent pop-out** (preattentive processing) | One accent colour marks only what needs action: unfavorable variance, the top 3 products, unmatched cash, a margin below the prior year. Tests check that every colour in a template is a neutral or the one accent. |
| **Brushing & linking** (coordinated multiple views) | Filter actions run from the breakdown charts to the other views; the KPI cards never filter, so the headline stays stable. |
| **Graphical integrity** (Tufte) | Zero-based bars, no 3D or decorative gridlines, K/M scaling with signs, ▲/▼ only next to a named comparison period. |
| **Context for numbers** (IBCS) | Variance is actual minus budget on net cost; "favorable" depends on the account type (`higher_is_better`), not on the sign alone. |

## Validation

Current coverage and Tableau Desktop state per template: [`CAPABILITIES.md`](CAPABILITIES.md) (generated; the
single source for statuses). Each build reports five separate statuses (import, reconciliation, workbook
structure, Tableau rendering, Tableau filter interaction); one passing never implies another.

1. **Automated tests:** pytest (about 400 cases), plus ruff and mypy in strict mode. They cover:
   - template routing,
   - sign and scaling rules,
   - deterministic top-N ranking,
   - the single-accent palette,
   - field declarations per worksheet,
   - Tableau Public rules,
   - the validator against deliberately broken workbooks,
   - strict input parsing (probability units per column, amounts, dates, duplicate IDs) with the CLI and the app
     giving identical results,
   - safe exports (new folder, staging, no overwrite, relative data path),
   - the app's headless smoke routine, run from source.

   The packaged macOS app is checked separately by `scripts/smoke_app.py`, which builds the `.app` and runs its
   headless `--smoke` mode (`docs/PACKAGING.md`). It is run by hand, not by pytest, and does not open the window;
   last run: 2026-11-29, PASS on 3 fixture CSVs.
2. **Headless workbook validator** (`src/tdb/twb_validate.py`): well-formed XML, valid datatypes, balanced
   formulas, every field present in the CSV and declared per worksheet, KPI cards outside every filter action, no overlapping zones, nothing outside the canvas, no dropdown filters, no static colour overriding a palette.
3. **Reconciliation:** each build ties **one** headline figure per template (listed in `CAPABILITIES.md`, e.g. the
   open pipeline or the ticket count) to a control total the analyst enters (verified / not run / failed). The
   other KPIs are recomputed from the same rows but not checked against an outside number.
4. **Manual check in Tableau Desktop:** recorded per template revision in `templates/verification.yaml`; a later
   template edit marks the record stale. Not every template has been opened in Desktop, and no template's filter
   actions have been clicked through yet (see `CAPABILITIES.md`).
   - Until a person checks it, rendering and interaction are labelled not verified.
   - Every generated handoff and [`ACCEPTANCE.md`](ACCEPTANCE.md) carry the checklist with expected values.

## What the AI got wrong, and how it was caught

Rendering is what tests cannot prove. Three defects passed every automated check and only showed up in Tableau Desktop or in review:

- **Top-10 charts showed about 17 bars, all in the accent colour.**
  - Cause: the generated RANK table calculations did not behave in Desktop.
  - Fix: ranking moved into Python, which writes the rank into the job's CSV copy (`src/tdb/derive.py`).
- **The variance KPI cards mixed signs** (+$525K next to +$544K).
  - The independent reviewer caught it.
  - Fix: the headline now uses net cost, so actual minus budget is the net unfavorable variance.
- **The sales "Top 10 products" sheet rendered blank.**
  - A subagent generated 17 variants of the workbook, and each was opened in Desktop to bisect the cause: a row-level calculated field used for colour.
  - Fix: switch to the aggregate idiom that already worked in another template.
  - A regression test now pins that idiom.

Later review findings (fixed with regression tests): a CRM probability of "1%" was read as 100% because the unit
was guessed per value (now decided per column, ambiguous columns need a choice); duplicate opportunity IDs were
resolved by CSV row order (now an explicit policy or an `updated` timestamp); exports overwrote earlier output and
pointed at an absolute path (now a new staged folder with a relative path); and in an ops sample with real
incident data the fixed hours per priority gave a 51.6% breach rate where the source system's own flag gives
36.6%, so a precomputed SLA flag (`sla_met`) can now be mapped (`examples/ops_sla_uci`).

Lesson: AI-generated Tableau XML has to be checked against the real application. Every defect found
there became a test or a validator rule (see `CLAUDE.md`, section 8).
