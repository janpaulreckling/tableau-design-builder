# Case study: from a CRM export to a reviewed Tableau dashboard

## Problem

Analysts rebuild the same executive dashboards every period: pick a layout, place KPI cards, connect the CSV,
write calculated fields, wire filter actions, and tie the headline back to a report. The work is repetitive and
error-prone in the places that matter (units, duplicates, as-of dates), and a dashboard that renders is not yet
a dashboard that is right.

## What the tool does

A local tool (CLI and macOS app) that takes a CSV export and returns a ready-to-open Tableau workbook from a
library of eight researched, executive-style templates (cash close, sales growth, budget variance, support SLA,
AR aging, P&L margin, SaaS retention, sales pipeline). Nothing leaves the machine.

1. **Match:** the file's columns are matched to a template's data contract (the app also maps common synonyms).
2. **Validate and derive:** strict parsing (amounts, dates, probability units per column), derived fields such
   as past-due flags, rank columns and 90-day windows are computed in Python and written into a CSV copy.
3. **Before you build:** material assumptions and the reporting date are shown; ambiguous inputs (a 0–1
   probability column, conflicting duplicate IDs, an unconfirmed SaaS snapshot) must be answered.
4. **Build and check:** the workbook is staged in a new folder, validated headlessly, then published; one
   headline figure is reconciled to a control total the analyst enters.
5. **Report honestly:** five separate statuses (import, reconciliation, workbook structure, Tableau rendering,
   Tableau interaction). Rendering and interaction stay *not verified* until a person checks the template
   revision in Tableau Desktop ([`ACCEPTANCE.md`](ACCEPTANCE.md), state in [`CAPABILITIES.md`](CAPABILITIES.md)).

## Evidence

- **Speed (machine time only):** 0.09–0.34 s per CLI auto job, about 0.6–1.4 s for inspect plus build in the
  app (staging and validation included), on 336 to 10,806 rows ([`benchmarks/results/2026-11-29-generation.md`](../benchmarks/results/2026-11-29-generation.md)).
  No manual baseline was timed, so no "hours saved" figure is claimed.
- **Correctness:** about 400 automated tests, ruff and mypy strict; tests check that the CLI and the app give
  identical numbers on the same file. The packaged macOS app passed a headless smoke test on 2026-11-29
  (`scripts/smoke_app.py`, run by hand: paths with spaces, BOM, Unicode); the app window itself was not opened.
- **Real data:** a week of the UCI incident log (CC BY 4.0, 2,258 incidents, [`examples/ops_sla_uci`](../examples/ops_sla_uci/README.md))
  showed that fixed hours per priority overstate breaches against the source system's own SLA flag: 72.9% vs
  69.8% for that week, 51.6% vs 36.6% on the full log. That led to the optional `sla_met` role.
- **Tableau Desktop:** the sales pipeline template was opened and its KPI values checked against the sample;
  that check found cut deal labels, which were fixed. Its header status line (as-of date, past-due deals) was
  added afterwards, so that revision's record is now marked stale and needs a re-check. Filter interaction has
  not been clicked through for any template yet; see `CAPABILITIES.md` for the exact state.

## Roles: my contribution and the AI's

| | Product owner and analyst (me) | AI implementation partner (Claude Code) |
|---|---|---|
| Scope | Defined the problem, the MVP, the eight use cases and the acceptance criteria | Proposed designs within that scope |
| Design standard | Wrote the dashboard standard (layout grid, one accent colour, KPI cards, interaction rules) from visualization research | Encoded it in generators and validator rules |
| Data logic | Decided the business rules: what reconciles, how duplicates and probability units are resolved, what counts as an SLA breach | Implemented and tested them |
| QA | Opened workbooks in Tableau Desktop, found rendering defects (blank top-10 sheet, cut deal labels), ran an independent reviewer session, tested on real incident data | Fixed each defect and turned it into a regression test or validator rule |
| Honesty rules | Required that no status claims more than was checked (source tests are not app tests, XML validation is not rendering, a control total is not every KPI) | Built the five-status model and revision-bound verification records |

## 60–90 second demo script

| Time | On screen | Say |
|---|---|---|
| 0:00–0:10 | Finder: `examples/sales_pipeline/input/pipeline_opps.csv` | "This is a raw CRM export: 859 opportunities. Building the pipeline dashboard by hand means layout, calculated fields, filter actions and checking the totals." |
| 0:10–0:25 | App: drop the CSV; Confirm screen shows `sales_pipeline` and the mapped columns | "The app matches the file to the sales-pipeline template and shows which column became which role. Synonyms like 'Close Date' are mapped, but I confirm them." |
| 0:25–0:40 | **Before you build** card: assumptions, as-of date, duplicate choice | "Before anything is built, it shows its assumptions: where the as-of date comes from, which deals use stage-default probabilities, and one opportunity ID that appears twice. It won't guess which row is newer, so I choose." |
| 0:40–0:55 | Result screen: five statuses, "N past-due deals · $X", new output folder | "The workbook lands in a new folder, validated before it appears. Five separate statuses: the data and the workbook structure pass; rendering and filter interaction are not claimed, because no one has checked them in Tableau yet." |
| 0:55–1:15 | Tableau Desktop: the dashboard opens without a data prompt; hover a KPI | "It opens straight in Tableau: open and weighted pipeline, win rate, bookings vs the prior 90 days, and past-due deals in the one accent colour. The handoff file lists the expected values, so the review takes minutes." |
| 1:15–1:25 | `docs/CAPABILITIES.md` | "Every template's verification state is generated from one file and tied to the template revision, so a status can't outlive the change that broke it." |

Use the synthetic sample only; do not show client data. Read the action summary off the result screen rather
than from this script, because it is computed from the file.

## GitHub repository text (proposal, not applied)

- **Description:** "Local CSV-to-Tableau workbook generator: 8 executive dashboard templates, strict data
  validation, visible assumptions, and honest per-revision verification status. Python, macOS app."
- **Topics:** `tableau`, `tableau-desktop`, `dashboard`, `data-visualization`, `business-intelligence`,
  `financial-analytics`, `csv`, `python`, `data-validation`, `pywebview`

Changing the repository description or topics is a public action; it is left to the owner.
