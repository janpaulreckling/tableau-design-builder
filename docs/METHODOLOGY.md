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
| **Data and task abstraction** (Munzner) | Each template has a dataset contract (`datasets/*.yaml`) that names semantic roles (date, amount, budget, department) and the business task (`kind: cash`, `sales`, `variance`, `ops`, `receivables`, `pnl`). Template matching uses roles, not file names. |
| **Spatial position first** (Cleveland & McGill) | Main comparisons are horizontal bars on a common zero baseline; KPI cards carry the exact numbers. |
| **Single-accent pop-out** (preattentive processing) | One accent colour marks only what needs action: unfavorable variance, the top 3 products, unmatched cash, a margin below the prior year. Tests check that every colour in a template is a neutral or the one accent. |
| **Brushing & linking** (coordinated multiple views) | Filter actions run from the breakdown charts to the other views; the KPI cards never filter, so the headline stays stable. |
| **Graphical integrity** (Tufte) | Zero-based bars, no 3D or decorative gridlines, K/M scaling with signs, ▲/▼ only next to a named comparison period. |
| **Context for numbers** (IBCS) | Variance is actual minus budget on net cost; "favorable" depends on the account type (`higher_is_better`), not on the sign alone. |

## Validation

1. **Automated tests:** 259 pytest cases, plus ruff and mypy in strict mode. They cover:
   - template routing,
   - sign and scaling rules,
   - deterministic top-N ranking,
   - the single-accent palette,
   - field declarations per worksheet,
   - Tableau Public rules,
   - the validator against deliberately broken workbooks.
2. **Headless workbook validator** (`src/tdb/twb_validate.py`): well-formed XML, valid datatypes, balanced
   formulas, every field present in the CSV and declared per worksheet, KPI cards outside every filter action, no overlapping zones, nothing outside the canvas, no dropdown filters, no static colour overriding a palette.
3. **Reconciliation:** every build sums the amount column and ties it to a control total the analyst enters
   (verified / not reconciled / failed).
4. **Manual check in Tableau Desktop:** every template was opened in Tableau Desktop.
   - Until a person checks it this way, a workbook's rendering is labelled UNVERIFIED.
   - Every generated handoff includes a checklist for this step.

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

Lesson: AI-generated Tableau XML has to be checked against the real application. Every defect found
there became a test or a validator rule (see `CLAUDE.md`, section 8).
