# Tableau Design Builder

A local tool that turns a CSV export plus a plain-language dashboard brief into a **ready-to-open
Tableau workbook**. It matches the data to a curated, executive-grade layout from its template library,
points the workbook at the data, reconciles one headline figure per template to a control total the analyst
enters, and validates the `.twb` structure before handing it over. For the cash-close template
(`finance_close`) three alternative layouts are previewed as HTML, so the structural decision is made before
anyone touches the workbook; the other seven templates have one layout each.

## The problem

Each monthly export means the same manual Tableau work again: sheets, KPI cards, filters and layout checks,
then a hand check of the numbers. This tool does the setup from a CSV and a short brief, so the analyst's time
goes into reviewing the figures. There is no timed manual baseline yet, so this README makes no hours-saved claim
(see [Speed](#speed-measured-and-what-it-does-not-cover)).

## Start here

- **See it run:** the [P&L margin showcase](docs/SHOWCASE.md) builds an executive workbook from one synthetic CSV.
  The [interview walkthrough](docs/INTERVIEW_CASE.md) has the talk track and the expected questions.
- **Without a terminal:** the macOS app, see [`docs/INSTALL_MAC.md`](docs/INSTALL_MAC.md).
- **Developers:** [Quickstart](#quickstart) below.

![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB) ![Tableau 2026.2](https://img.shields.io/badge/Tableau%20Desktop-2026.2-E97627) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

![pnl_margin template opened in Tableau Desktop](docs/screenshots/pnl_margin.png)

*`pnl_margin` from a 24-month P&L sample (5 segments, 13 lines, a Budget block the template excludes), opened unchanged in
Tableau Desktop 2026.2 on 2026-11-26: $47.54M revenue (▲ +6.6% vs PY), 42.8% gross margin (▲ +15 bps), 15.3% operating
margin (▲ +47 bps), $7.26M operating income, the same figures and deltas as the app. A flat headline margin hides two
segments and three months that slipped against the prior year; the accent finds them.*

**What is verified, and how far:** [`docs/CAPABILITIES.md`](docs/CAPABILITIES.md) is the single, generated
source for each template's reconciliation figure and its Tableau Desktop status (rendering and filter
interaction, per template revision). The screenshots below show the revision that was checked on the date in
the caption; a later template edit marks that check as stale there.

Showcase: [`docs/SHOWCASE.md`](docs/SHOWCASE.md) walks through a P&L margin review from one synthetic CSV, with
the figures checked independently. More templates are planned, and the status of each is in
[`docs/CAPABILITIES.md`](docs/CAPABILITIES.md).

Demo: a November 2026 cash close (58 payments, $210,423.98). The public fixture in `fixtures/demo_cash` holds synthetic rows with the same schema.

![ops_sla template opened in Tableau Desktop](docs/screenshots/ops_sla.png)

*`ops_sla` as generated from a 750-ticket sample, opened unchanged in Tableau Desktop 2026.2 (Presentation Mode,
2026-11-26). The KPI cards show the same figures the app computes from the file: 750 tickets, 6.9 h, 58 open, 13.2%.
The filter actions still need a manual click-through.*

![ar_aging template opened in Tableau Desktop](docs/screenshots/ar_aging.png)

*`ar_aging` from a 556-row ledger sample (paid and open invoices, credit notes), opened unchanged in Tableau Desktop
2026.2 on 2026-11-26: $3.39M open AR, 51.1% overdue, $674.8K over 60 days, DSO 77 days, the same figures as the app.*


![sales_pipeline template opened in Tableau Desktop](docs/screenshots/sales_pipeline.png)

*`sales_pipeline` from an 859-row CRM sample (open and closed deals, one ID exported twice), opened unchanged in Tableau
Desktop 2026.2 on 2026-11-29: $8.24M open pipeline (5.9x the last 90 days' bookings), $3.93M weighted, 26.0% win rate
(▼ -641 bps vs prior 90 days), $1.39M bookings (▼ -52.8%), the same figures as the app. Past due ($1.28M in 15 deals) and
the one slipped top-10 deal carry the accent. The filter actions still need a manual click-through.*

**How it was built and validated (AI-assisted, CIS 9655 principles):** [`docs/METHODOLOGY.md`](docs/METHODOLOGY.md) · **Case study and demo script:** [`docs/CASE_STUDY.md`](docs/CASE_STUDY.md)

**Two real-data runs (CC BY 4.0, raw files not committed):** [`examples/ops_sla_uci`](examples/ops_sla_uci/README.md)
(UCI incident log, one week, 2,258 incidents; the source's own SLA flag gives 36.6% breaches over all 24,918 incidents where
fixed hours per priority gave 51.6%) and [`examples/sales_growth_retail`](examples/sales_growth_retail/README.md) (UCI
Online Retail II, Dec 2010 to Nov 2011: GBP 9.35M net sales, 511,051 lines reconciled to the cent, every exclusion counted;
rebuild with `scripts/make_retail_example.py`). Both workbooks are **pending** Tableau Desktop acceptance. Not claimed:
hours saved (no manual baseline), production readiness, or that a passing test means a usable dashboard.

**What is automated and what is not:** CSV mapping, validation, reconciliation, template choice, workbook generation and
the structural checks are automated. Opening each workbook in Tableau Desktop, checking how it renders and clicking
through the filter actions stays a human step ([`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md)). Product owner: requirements,
priorities, business decisions and acceptance. Implementation: AI-assisted.

**See input vs. output without installing anything:** [`examples/`](examples/README.md) holds the brief,
the CSVs, the HTML previews and the generated `.twb` from one real run.

## Speed (measured) and what it does not cover

Machine time from `scripts/benchmark.py` (median of 5 runs after a warm-up, Apple M5; full table and procedure in
[`benchmarks/results/2026-11-29-generation.md`](benchmarks/results/2026-11-29-generation.md) and
[`benchmarks/PROCEDURE.md`](benchmarks/PROCEDURE.md)):

| Task | Rows | CLI auto job, end to end | App: inspect + build |
|---|---|---|---|
| `finance_variance` | 336 | 0.09 s | about 0.6 s |
| `sales_pipeline` | 859 | 0.13 s | about 0.8 s |
| `saas_retention` | 10,806 | 0.34 s | about 1.4 s |

This is generation time only. It excludes the analyst's mapping and confirmation in the app, opening and
checking the workbook in Tableau Desktop, and the one-off work of designing each template. No timed manual
baseline has been measured, so this README makes no "hours saved" claim; an earlier "~3 hours vs 0.08 s"
comparison rested on an unmeasured estimate and was removed. What the tool removes is the repeat setup work
(layout, data connection, calculated fields, filter actions, a reconciliation figure); the review in Tableau
stays manual and every build says so.

## UI/UX design principles

Every template in `templates/` follows the same executive-dashboard rules:

- **KPI cards first.** The 3-5 numbers a manager acts on sit in a row across the top, each with
  its context (target, gap, or what is waiting). Where the file has a monthly series, each card carries a
  slate sparkline (no axes, its own scale, the real value in the tooltip) so the shape of the trend sits next to
  the number. Snapshot templates (`ar_aging`, `finance_close`) and cohort ratios (NRR, logo churn) have none.
- **F-pattern reading order.** The eye goes left to right across the KPIs, then down: one
  full-width overview chart, then two detail charts side by side.
- **One accent colour.** Slate and gray carry the data; a single accent (burnt orange in
  `finance_close`) marks only what needs action. Nothing is coloured for decoration.
- **IBCS-inspired labelling.** Titles say what the chart answers, subtitles say the unit and what
  a click does, and values are labelled directly on the bars instead of read off an axis.
- **Consistent spacing.** A fixed canvas (1280 x 860), equal gaps between white cards, and no
  overlapping zones (checked by the validator).
- **Accessible colour.** The accent differs from the grays in lightness, not only hue, so it stays
  readable with colour-vision deficiency.

## Architecture

```mermaid
flowchart LR
    subgraph IN["1 · Input"]
        direction TB
        D["CSV export<br/>items + control totals"]
        B["Dashboard brief<br/>briefs/*.yaml"]
        C["Data contract<br/>datasets/*.yaml"]
    end

    subgraph PROC["2 · Processing"]
        direction TB
        P1["Load data, derive KPIs<br/>from the item rows"]
        P2["Read the brief<br/>audience + capability check"]
        P1 --> P2
    end

    subgraph TM["3 · Template Match"]
        direction TB
        T1["Detect CSV columns"]
        T2["Pick the blueprint whose<br/>required columns are all present"]
        T3["templates/finance_close.twb<br/>or --template NAME"]
        T1 --> T2 --> T3
    end

    subgraph QA["4 · QA Check"]
        direction TB
        Q1["Headline figure reconciles<br/>to a control total, to the cent"]
        Q2["Every chart total ties<br/>across all previews"]
        Q3["Workbook validation<br/>XML, datatypes, fields, formulas, zones"]
        Q1 --> Q2 --> Q3
    end

    subgraph OUT["5 · Tableau Output"]
        direction TB
        O1["Ready-to-open .twb<br/>template layout, pointed at the data"]
        O2["handoff.md<br/>why this template, checks, checklist"]
        O3["compare.html<br/>+ 3 HTML previews"]
        O1 --> O2 --> O3
    end

    IN --> PROC --> TM --> QA -->|pass| OUT
    TM -.->|no template fits| X["Job fails<br/>names the missing columns"]
    QA -.->|numbers do not tie| X2["Job fails<br/>no workbook built"]
```

The job fails before any workbook is built when no template has all its required columns (the error
names them) or when the numbers do not reconcile. The workbook validation result is reported as PASSED
or FAILED at the top of `handoff.md`. If the real export is missing, the run falls back to a synthetic
fixture and every page is labelled **DEMO FIXTURE**.

## Quickstart

```bash
uv sync
uv run tdb run briefs/cash_recon_review_analyst.yaml          # background job, prints a job id
uv run tdb status <job>                                        # state, timings, cache hits, recommendation
uv run tdb open <job>                                          # opens compare.html (only when you ask)
uv run tdb choose <job>                                        # numbered prompt, recommendation first
uv run tdb choose <job> B                                      # or pick directly -> Tableau handoff
uv run tdb inspect-tableau <job>                               # EXPLICIT: open the working copy in Tableau
uv run tdb mark-verified <job> --notes "checked zones + actions"
uv run tdb run briefs/cash_recon_executive.yaml --mode auto    # auto: match a template, build the workbook
uv run tdb run <brief> --mode auto --template finance_close    # force a template (still checks its columns)
uv run tdb cancel <job> ; uv run tdb log <job> ; uv run tdb jobs
uv run tdb ref list | add --url URL --meta notes.yaml | add --screenshot x.png | add --workbook mine.twb
```

Everything a job produces is in `work/jobs/<id>/`: `compare.html`, `preview_A|B|C.html`,
`analysis.json` (including the template match), `designs.json`, `verification.json` and `job.log`.
In auto mode, or after you choose a design, it also holds `tableau/handoff.md|json` and the workbook.

## Desktop app (macOS, for analysts)

Business analysts can use the tool without the terminal or YAML. The desktop app wraps the same pipeline in a native window with three screens:

1. **Data.** Drop a CSV, or click to choose one.
2. **Confirm.** Shows the matched template and why it fits. Column roles that matched exactly are taken as they are. Roles matched only by a synonym, or missing, are shown for you to confirm. Enter audience, decision, an optional control total and an output folder. **Before you build** then lists the material assumptions (for example stage-default win probabilities, how duplicate IDs were resolved, where the as-of date came from) and the reporting date, which you can override. Ambiguous inputs must be answered before the build: a probability column holding only values between 0 and 1 (fractions or percent?), opportunity IDs that repeat with different values (keep the last row or exclude them; CSV order is never treated as recency), and whether a SaaS export is a complete monthly snapshot.
3. **Result.** Shows five separate statuses (import, reconciliation, workbook structure, Tableau rendering, Tableau filter interaction), the as-of date, an action summary computed from the data (for example "15 past-due deals · $1.28M"), the assumptions and the KPIs. **Open in Tableau** and **Show in Finder** act on the output folder.

```bash
uv sync --group app
uv run tdb app                          # run from source
uv run python scripts/build_app.py      # -> dist/Tableau Design Builder.app (ad-hoc signed, not notarized)
.venv/bin/python scripts/smoke_app.py   # build the .app and run its headless --smoke check (docs/PACKAGING.md)
```

Each build goes into a **new folder** inside the chosen output folder, named `<template> - <CSV name> YYYY-MM-DD HHMMSS`
(`(2)` is appended on a collision). The files are written to a staging folder first, the workbook is validated
there, and only then is the folder renamed into place; an existing folder or file is never overwritten. It holds
three files:

- the workbook;
- a copy of the CSV with its columns renamed to the template's names (your original file is never modified);
- `handoff.md`.

The workbook's data connection is relative (`directory='.'`), so the folder is meant to be movable or zippable
without Tableau asking for the CSV. The validator checks that no absolute path is left; that Tableau Desktop
resolves the relative path after a move is on the acceptance checklist and not yet confirmed there.

The app tries every template's contract against the file and uses the one that fits: a sales file (order date, revenue, product; common headers such as `Date`, `Sales`, `SKU` are recognised, and `$1,200.50`, `(20.00)` and `3/14/2026` are read) gets `sales_growth`, a budget-vs-actual file (period, department, actual, budget; `Month`, `Dept`, `Actuals`, `Plan` work) gets `finance_variance`, a support-ticket export (ticket id, created, resolved; `Case ID`, `Opened`, `Closed` work) gets `ops_sla`, an open-invoice export (invoice id, customer, invoice and due date, open amount; `Invoice No`, `Balance`, `Due Date`, `Status` work) gets `ar_aging`, a monthly P&L export (period, segment, line, category, amount; `Fiscal Period`, `Entity`, `Account`, `Account Type`, `Version`, `Amount` work) gets `pnl_margin`, an MRR export from a billing system (customer, month, MRR; `Account ID`, `Company`, `Plan`, `Billing Month`, `Monthly Recurring Revenue` work) gets `saas_retention`, a CRM opportunity export (opportunity id, stage, amount, close date; `Opportunity ID`, `Opportunity Owner`, `Probability (%)`, `Close Date` work) gets `sales_pipeline`, a cash file gets `finance_close`. When an export carries empty extra columns, a template whose required columns hold no value ranks after one whose columns carry data. For sales the control total is checked against the revenue total, for budget files against the actual total. Every `handoff.md` ends with a **Design rationale** (why this template, chart types, colour) and a **Verification checklist** (how to check the numbers, filter actions and layout in Tableau Desktop).

Reconciliation is reported as **verified** only when the template's headline figure (see `docs/CAPABILITIES.md`) ties to a control total: the one you enter, or for `finance_close` the close report's summary table. Without one, the status list says **not run** (the reconciliation card: "not reconciled"); when they do not tie it says **failed**. Only that one figure is reconciled; the other KPIs are recomputed from the same rows but not checked against an outside number.

The packaged app stores its jobs in `~/Library/Application Support/Tableau Design Builder/`. Code signing and a Windows build are out of scope for now; macOS Gatekeeper warns on first launch.

## How it works

| Stage | What happens |
|---|---|
| References | `library/references.yaml` holds annotated, attributable examples. Each records source, creator, audience, decision, focal point, layout, charts, colour semantics, interaction, why it is useful, where it fits poorly, reuse terms, and whether it was actually inspected. Processed notes are cached in `work/cache/references/`, keyed by the entry's content, its file bytes and the extractor version. For each design, the best-matching inspected references are retrieved with the reasons they were chosen. |
| Data | `datasets/cash_recon.yaml` is the data contract: it maps roles to columns and defines the metrics. Data is read in place, never copied or uploaded. Metrics are recomputed from the item rows and reconciled to the pipeline summary to the cent; anything that cannot be re-derived is labelled *source-reported*. If the export is missing, a synthetic fixture is used and every page says **DEMO FIXTURE**. |
| Brief | The audience profile (operator, executive or diagnostic) comes from keyword cues, and the cues are shown. Each requested capability is checked against the data. Requests the data cannot support are flagged, and the matching interactions are dropped rather than faked. Examples: *trend vs prior month* with only one period, or *drill to ERP invoice* without an invoice ID. |
| Template match | `templates/templates.yaml` lists each blueprint's required and optional CSV columns. The items CSV header decides: a template qualifies only when all its required columns are present, and ties go to the one covering more optional columns. `--template NAME` overrides the ranking but still checks the columns. If no template fits, the job fails and names the missing columns. Values the template's calculations compare against (e.g. the status labels) are checked too, with a warning when a chart would come out empty. |
| Designs | A *Review queue first*, B *Close status brief*, C *Matching diagnostics*. A design is pure structure: question, reading order, dominant view, drill model, and zones in px on the template's 1200x820 canvas. A gate requires every pair to differ in question or reading order, **and** in dominant view, **and** in drill model. A structural fingerprint that excludes colour rejects recoloured clones. |
| Previews | Self-contained HTML (inline CSS/SVG/JS, no external requests). Every number carries `data-metric`. The job fails if a metric differs across previews or a chart total does not tie to its metric. |
| Workbook | Auto mode copies the matched template, points its text connection at the dataset and runs `src/tdb/twb_validate.py` (XML, datatypes, fields present in the CSV, balanced formulas, zone ids, bounds and overlaps). The template file is never written; tests hash it before and after. |
| Handoff | `tdb choose A\|B\|C` instead rebuilds that design's dashboard layout inside a copy of the template (see below). A rebuild re-zones the dashboard, so a styled template loses part of its card styling. The handoff writes the sheet mapping (reuse or new), chart types, zone geometry and moves, dashboard actions, dropped interactions, preserved calculations, and a runtime checklist. Tableau rendering stays **UNVERIFIED** until `mark-verified`, and nothing is published. |
| Background | `tdb run` starts a detached headless worker (its own session, no TTY, stdin closed) and returns immediately. The worker never calls `open`, osascript or Tableau. When it finishes, it sends a short `cmux notify` if cmux is installed. |

## Template library (`templates/`)

Reconciliation figure and Tableau Desktop status per template: [`docs/CAPABILITIES.md`](docs/CAPABILITIES.md).

| Template | Use case | Built from |
|---|---|---|
| `finance_close.twb` | Month-end cash reconciliation close | `recipes/close_v9.py`: the close_v9 card layout, recoloured to one accent and with dataset-specific text made generic. The recipe reads its base workbook from the sibling repo at a pinned commit; the committed `.twb` works without it. |
| `sales_growth.twb` | Sales and e-commerce growth: revenue, gross margin, month-over-month growth, top products | `recipes/sales_growth.py`, written from scratch (`.venv/bin/python recipes/sales_growth.py`). 1280x860: header, four KPI cards, monthly revenue, top-10 products and revenue by category as horizontal bars. One accent (`#D9531E`) marks the latest month and the top 3 products; there is no categorical palette. Clicking a bar filters the monthly trend. Each KPI card carries a 12-month sparkline. Sample: `examples/sales_growth` (`scripts/make_sales_sample.py`, deterministic). |
| `finance_variance.twb` | Budget vs actual variance by department and account | `recipes/finance_variance.py`, written from scratch (`.venv/bin/python recipes/finance_variance.py`). 1280x860: header, four KPI cards (actual, budget, variance $, variance %), monthly actual columns labelled with their variance to budget, variance by department and top-10 accounts as horizontal bars. One accent (`#D9531E`) marks UNFAVORABLE variance only (expense over budget, revenue under budget; the `higher_is_better` list in `datasets/budget_actuals.yaml` drives the sign logic); favorable bars are grey. Clicking a department filters the monthly chart and the accounts. Each KPI card carries a sparkline over all months. Sample: `examples/finance_variance` (`scripts/make_variance_sample.py`, deterministic). |
| `ar_aging.twb` | Accounts receivable aging: open AR, overdue share, money over 60 days past due, DSO, who to call | `recipes/ar_aging.py`, written from scratch (`.venv/bin/python recipes/ar_aging.py`). 1280x860: header, four KPI cards, open AR by days past due (Current, 1-30, 31-60, 61-90, 90+), the top 10 overdue customers and the money coming due by days to due date. Paid rows, credit notes, the as-of date, buckets, customer ranks and the DSO switch are computed in Python (`src/tdb/receivables.py`) and written into the job's CSV copy. One accent (`#D9531E`) marks the 61+ buckets and the top 3 overdue customers. Clicking a bucket filters the customers; clicking a customer filters the buckets and the coming-due view. Sample: `examples/ar_aging` (`scripts/make_ar_aging_sample.py`, deterministic). Desktop status: [CAPABILITIES](docs/CAPABILITIES.md). |
| `pnl_margin.twb` | P&L margin structure: revenue, gross and operating margin vs prior year, by month and segment | `recipes/pnl_margin.py`, written from scratch (`.venv/bin/python recipes/pnl_margin.py`). 1280x860: header, four KPI cards with the change vs PY (growth, bps, dollars), monthly revenue labelled with gross margin, gross margin by segment and costs as a share of revenue. Category mapping, sign detection, scenarios, the Current/Prior windows and segment ranks are computed in Python (`src/tdb/pnl.py`) and written into the job's CSV copy; the colour flags compare two aggregate margins, so they follow the filter actions. One accent (`#D9531E`) marks what got worse than PY: months and segments with a lower gross margin, operating cost lines with a higher share of revenue. Clicking a month filters the segments and cost shares (prior rows carry their Current month); clicking a segment filters the months and cost shares. Each KPI card carries a sparkline of the 12 current months. Sample: `examples/pnl_margin` (`scripts/make_pnl_sample.py`, deterministic). Desktop status: [CAPABILITIES](docs/CAPABILITIES.md). |
| `saas_retention.twb` | Subscription retention: MRR growth, net revenue retention, logo churn, customers with the largest MRR loss | `recipes/saas_retention.py`, written from scratch (`.venv/bin/python recipes/saas_retention.py`). 1280x860: header, four KPI cards (ending MRR and net new MRR vs last month, NRR with GRR, logo churn), MRR by month labelled with net new MRR, NRR by segment and the ten customers with the largest net MRR loss. The customer-month grain, movements (new, reactivation, expansion, contraction, churn), the 12-month NRR cohort and the loss ranks are computed in Python (`src/tdb/saas.py`); the job's CSV copy is a customer-month table with one zero-MRR row per churn month. One accent (`#D9531E`) marks what needs a retention play: months with a net MRR loss, segments below 100% NRR, customers who left. Clicking a segment filters the months and customers; clicking a customer filters the months. Ending MRR and net new MRR carry a 12-month sparkline. Sample: `examples/saas_retention` (`scripts/make_saas_sample.py`, deterministic). Desktop status: [CAPABILITIES](docs/CAPABILITIES.md). |
| `sales_pipeline.twb` | Sales pipeline: open and weighted pipeline, win rate, bookings, slipped deals | `recipes/sales_pipeline.py`, written from scratch (`.venv/bin/python recipes/sales_pipeline.py`). 1280x860: header, four KPI cards (open pipeline with its coverage of the last 90 days' bookings, weighted pipeline, win rate and bookings of the last 90 days vs the 90 days before), open pipeline by expected close month with Past due first, open pipeline by stage along the funnel and the ten largest open deals. Status from the stage, win probability (the CRM's, else the stage default), past due, close-month buckets, the 90-day windows and the deal ranks are computed in Python (`src/tdb/pipeline.py`). One accent (`#D9531E`) marks deals whose expected close date has passed while they are still open. Clicking a close month filters the stages and deals; clicking a stage filters the months and deals; clicking a deal filters the months. Win rate and bookings carry a sparkline of the 12 full months before the as-of month. Sample: `examples/sales_pipeline` (`scripts/make_pipeline_sample.py`, deterministic). Desktop status: [CAPABILITIES](docs/CAPABILITIES.md). |
| `ops_sla.twb` | Support SLA: ticket volume, median resolution time, open backlog, SLA breach rate | `recipes/ops_sla.py`, written from scratch (`.venv/bin/python recipes/ops_sla.py`). 1280x860: header, four KPI cards, SLA breach rate by month with a 10% ceiling line, breach rate by category, median resolution hours by priority with the SLA target as a line. Per-ticket target, status (Met / Breached / Open) and flags are computed in Python (`src/tdb/sla.py`) and written into the job's CSV copy. One accent (`#D9531E`) marks months and categories above the ceiling and priorities over target. Clicking a category or priority filters the other views. Each KPI card carries a sparkline by ticket creation month. Sample: `examples/ops_sla` (`scripts/make_sla_sample.py`, deterministic). Desktop status: [CAPABILITIES](docs/CAPABILITIES.md). |

Each manifest entry also names its dataset contract (`contract:` in `templates/templates.yaml`, a file in
`datasets/`), so the app and the pipeline read the data through the roles, labels and metrics of the template
that matched. `sales_growth` needs `order_date`, `revenue_usd` and `product`; `category`, `region`,
`cost_usd`, `units` and `order_id` are optional. The cash file does not qualify for it, and the sales file does not
qualify for `finance_close`. `finance_variance` needs `period`, `department`, `actual_usd` and `budget_usd`; `account`,
`account_type` and `prior_year_usd` are optional; neither of the other two samples qualifies for it, and it qualifies for neither of them.

`ops_sla` needs `ticket_id`, `created_at` and `resolved_at` (blank = open); `priority`, `category`, `agent` and `sla_hours`
are optional. Its control total is the ticket count.

`ar_aging` needs `invoice_id`, `customer`, `invoice_date`, `due_date` and `open_amount` (negative = credit note);
`invoice_amount`, `payment_terms`, `collector`, `invoice_status`, `paid_date` and `as_of_date` are optional. Paid rows
(status Paid/Closed/Cleared, or a paid date) never count in aging or Open AR. The fourth card shows DSO (open AR over the
last 90 days of invoicing) when the file holds paid invoices and invoice amounts; otherwise it shows the average days
past due and says why. Its control total is the sum of `open_amount` over the unpaid rows.

`pnl_margin` needs `period`, `segment`, `line_item`, `category` and `amount_usd`; `scenario` is optional (blank = Actual).
Categories map to Revenue, COGS, OpEx, D&A and Interest/Tax through the contract's `category_map` (anything else is Other,
left out of every margin and named in the warnings). The sign convention is detected once from the summed Revenue and
COGS, so a signed export (costs negative), a magnitude export (costs positive) and a trial balance give the same margins.
The Current window is the latest 12 months of Actual data; the prior year is the Prior-year scenario rows when the file has
them, else the Actual rows 12 months earlier, and comparisons are shown only when every Current month has prior data.
Budget and Forecast rows are excluded, never summed with actuals. Margins are ratios of sums; operating income is EBIT
(revenue less COGS, OpEx and D&A, before interest and tax). Its control total is the plain sum of `amount_usd` over all rows.

`saas_retention` needs `customer_id`, `month` and `mrr`; `customer_name` and `segment` (or plan) are optional. Several
rows for the same customer and month are summed; a month without a row is 0 MRR, and the first month after a paying
month at 0 is churn. NRR and GRR compare the latest month's MRR of the customers paying 12 months earlier with their MRR
then (a shorter file uses its first month and says so); logo churn is the latest month's lost customers over those paying
the month before. Its control total is the ending MRR of the latest month.

`sales_pipeline` needs `opportunity_id`, `stage`, `amount` and `close_date`; `opportunity_name`, `account_name`, `owner`,
`segment`, `probability` and `created_date` are optional. A stage naming won or lost closes the deal; every other stage is
open and follows the usual funnel order. Without a probability the stage default applies (Prospecting 10% ... Negotiation
80%). The as-of date is the latest created or closed date (an open deal's forecast close date never moves it). Win rate
(by count) and bookings compare the deals closed in the last 90 days with the 90 days before. A repeated opportunity ID
keeps its last row. Its control total is the open pipeline.

## Layout build into the working copy (`src/tdb/twb_build.py`, `tdb choose` only)

The builder edits only these parts of the copy. Every other byte stays identical to the
template.

1. **Dashboard zones.** Each design view is placed on an existing sheet: the design's
   preferred sheet first, then its `sheet_candidates`. The px geometry is converted to
   Tableau's 1/100000 units. A hidden pop-up panel is promoted as a whole, with its
   header, and a two-line fixed header gets 64 px. Unused zones, floating objects and
   their viewpoints are removed; the sheets themselves stay in the workbook.
2. **Row scope.** A view with `row_scope="review"` gets the same status `union` filter
   as the template's exception sheet. Its title is renamed so it stays truthful.
3. **Sort.** `sort_by="severity_then_age"` adds one calculated field, *Severity*
   (`CASE [severity] … "1 critical" … END`). Every row level is sorted by
   `MAX(age_days)` desc, so the group holding the oldest item comes first. The verified
   `Calc_age` (MIN) is left untouched.
4. **Filter actions.** "All fields" filter actions are narrowed to the source chart's own
   dimension, using the `<link expression='tsl:…'>` form the template already uses.
5. **Data path.** A relative text-file `directory` is made absolute, so the copy finds its
   CSVs.

Headless checks after the build cover well-formed XML, unique zone ids, zones that
reference real sheets, no hidden zones, in-bounds geometry and no overlaps. Views without
a matching sheet are listed as "needs a NEW sheet" in the handoff.

### What Tableau showed (Design A, Tableau Desktop 2026.2, 2026-11-19)

Checked on window screenshots of the opened copy:
- Layout, data, sort order and numbers match the HTML preview (14 payments, $35,165.25).
- Clicking a reason bar filters the queue, headline and aging.
- Clearing the selection restores the start state. This only held after fix 4: with
  "all fields", Tableau also passed `status`, which replaced the target sheets' own
  status filter, and clearing then showed all 58 payments.
- Lessons kept in code: `fit-width` on a text table inside a dashboard rendered a short
  scrolling viewport, so table views keep `entire-view` (filtered rows stretch, which is
  cosmetic). A 120 px context strip was too cramped for the waterfall; it is now 180 px.

## Verification

Current coverage and Desktop state: [`docs/CAPABILITIES.md`](docs/CAPABILITIES.md); manual Desktop checklist
with expected values per template: [`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md); packaged-app smoke test:
[`docs/PACKAGING.md`](docs/PACKAGING.md).

Run `.venv/bin/python scripts/verify_mvp.py`. It clears the cache, runs the real CLI as
background jobs, and checks focus with read-only probes (`lsappinfo front`, `cmux identify`,
`pgrep`). The report goes to `work/verification/`.

`.venv/bin/python -m pytest -q` covers, among others:
- distinctness and recolour rejection
- cross-preview reconciliation and summary-mismatch detection
- the recommendation for each audience, and flagged requests
- cache reuse and fixture labelling
- cancel, detached completion, and template immutability
- template matching, the `--template` override and its exit codes, the single-accent palette,
  and the workbook validator against deliberately broken copies (`tests/test_templates.py`)

## Publish to Tableau Public

The generator writes a `.twb` with a live CSV connection and never writes `.hyper` extracts. Tableau Public
rejects live text connections, so publishing is a short manual step (also listed in every job's handoff notes):

1. Open the `.twb` in Tableau Desktop and check the dashboard.
2. On the Data Source tab, switch from Live to **Extract**.
3. Save as a packaged workbook (`.twbx`); the extract sits under `Data/`.
4. Server > Tableau Public > Save to Tableau Public, then check that accent colours and mark labels match Desktop.

Generated workbooks avoid two things that render differently online: dropdown filter cards
(`mode='checkdropdown'` shows as a clipped checkbox list; the validator rejects it) and culled mark labels
(bar charts set `mark-labels-mode='all'` next to `mark-labels-cull='false'`).

## Developer notes

- Tableau Desktop rewrites the XML when it saves a workbook. Diff generator output only against generator
  output, never against a Desktop-saved copy.
- When scripting Tableau Desktop on macOS, never quit the app (`osascript ... quit`): it closes every open
  workbook. Close only the specific process IDs you opened.

## Limits

- Brief understanding is a keyword lexicon: deterministic and explainable, but not language
  understanding. A brief with no matching cues falls back to the operator profile.
- The three designs are templates parameterised by data roles. A new domain needs its own
  roles and its own design set.
- The layout build reuses existing sheets only; it never creates worksheets. It is tuned
  to one template family (text-file connection `federated.cash`, a status column).
- The template library holds eight blueprints (`finance_close`, `sales_growth`, `finance_variance`, `ops_sla`, `ar_aging`, `pnl_margin`, `saas_retention`, `sales_pipeline`). Matching in the CLI
  compares exact column names; the desktop app also maps common synonyms. All but `finance_close` have one layout (no A/B/C previews) and
  run in `--mode auto` only.
- Tableau runtime behaviour is checked by opening the copy (`tdb inspect-tableau`), never
  in the background. Headless checks cannot prove rendering.
- The reference library stores notes, not images. Seed entries record exactly what was
  inspected; several chapter texts were unreachable (see `inspection_note`).

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Jan Paul Reckling.
