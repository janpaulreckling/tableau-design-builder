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
| `output/tableau/finance_close.twb` | **The generated Tableau workbook.** Built from the `finance_close` template and reads `cash_items.csv` from the same folder. Opens in Tableau Desktop 2026.2+. |
| `output/tableau/handoff.md` | Why this template was chosen, the headless validation result, and a runtime checklist |
| `output/compare.html` | Three alternative layouts side by side (A *Review queue first*, B *Close status brief*, C *Matching diagnostics*), with the one that best fits the brief's audience. Open in any browser. |
| `output/preview_A.html`, `_B`, `_C` | One self-contained HTML preview per alternative layout |
| `output/analysis.json` | How the brief was read (audience profile and the keyword cues behind it) and the template match with its reasons |
| `output/verification.json` | Reconciliation: every metric recomputed from the rows and tied to the pipeline's control totals |
| `output/designs.json` | The three alternative layouts as structure: question, reading order, dominant view, drill model, zones |

### What the tool decided, and why

- **Template:** `finance_close`, picked automatically because the CSV has all 8 columns the template
  needs (amount, status, match tier, exception reason, age, ...) and all 5 optional ones.
- **Layout:** four KPI cards across the top (auto-match rate vs. an 85% target, cash received, items
  and cash awaiting review), match rate by tier across the full width, then the exception queue
  and unmatched-cash aging side by side. Clicking a bar filters the other charts; a button opens
  the list of open items.
- **Colour:** slate and gray, with burnt orange as the only accent. It marks only what needs action:
  unmatched cash and items past the 7-day SLA.
- **Numbers reconcile:** 58 payments, $210,423.98 cash, 75.9% auto-match rate, 14 payments and $35,165.25
  awaiting review. `verification.json` reports `"ok": true`.
- **Request refused rather than faked:** the brief asked to drill from a payment into its ERP invoice.
  The data has no `invoice_id`, so the alternative layouts list that action as dropped.

### Checks behind this example

- `src/tdb/twb_validate.py` passes on the shipped workbook: well-formed XML, valid Tableau datatypes,
  every used field present in `cash_items.csv`, balanced formulas, dashboard zones unique and inside
  the 1280 x 860 canvas with no overlaps, and no machine-specific paths.
- `handoff.md` says UNVERIFIED because nothing renders in the background. The workbook was then opened in
  Tableau Desktop 2026.2 on 2026-11-25: no prompt to locate the CSV; KPI cards show 76% auto-matched,
  $210K from 58 payments, 14 items (9 unmatched, 5 needs review) and $35,165 awaiting review; colours
  are slate with orange only on Unmatched; clicking "Short payment" filters the tier and aging charts
  (KPI cards stay on the full close by design), and clicking again restores the start state.

## `sales_growth/`: monthly sales review (synthetic data)

**Business question:** is revenue growing, and which products and categories drive it?

**Data:** 600 synthetic orders over 14 months (`scripts/make_sales_sample.py`, fixed seed). No real customers or sales.

| File | What it is |
|---|---|
| `input/sales_orders.csv` | One row per order: order id, ISO date, product, category, region, revenue, cost, units |
| `output/tableau/sales_growth.twb` | The generated workbook from the `sales_growth` template; reads `sales_orders.csv` from the same folder |
| `output/tableau/handoff.md` | Why this template, design rationale, validation result and the verification checklist |
| `output/verification.json` | Metrics recomputed from the CSV (revenue, gross margin, growth vs prior month, orders) |

## `finance_variance/`: budget vs actual review (synthetic data)

**Business question:** which departments and accounts are running over budget, and by how much?

**Data:** 336 synthetic ledger rows, 12 months of FY 2026 across 6 departments (`scripts/make_variance_sample.py`, fixed seed). Mostly operating expenses plus two small income accounts so both sign directions appear. No real company data.

| File | What it is |
|---|---|
| `input/budget_actuals.csv` | One row per month, department and account: actual, budget, prior year |
| `output/tableau/finance_variance.twb` | The generated workbook from the `finance_variance` template; reads `budget_actuals.csv` from the same folder |
| `output/tableau/handoff.md` | Why this template, design rationale, validation result and the verification checklist |
| `output/verification.json` | Metrics recomputed from the CSV (actual, budget, variance, variance %, net unfavorable variance) |

The accent colour marks unfavorable variance only: an expense above budget or revenue below it. The workbook has not been opened in Tableau Desktop yet (handoff status UNVERIFIED).

## `ops_sla/`: support SLA review (synthetic data)

**Business question:** where are we breaching SLA, and which categories and priorities drive it?

**Data:** 750 synthetic tickets created over 12 months of 2026 (`scripts/make_sla_sample.py`, fixed seed), four priorities, several
categories and agents, about 8% still open at the end. No real company data.

| File | What it is |
|---|---|
| `input/support_tickets.csv` | One row per ticket: created and resolved timestamps, priority, category, agent, optional SLA hours |
| `output/tableau/ops_sla.twb` | The generated workbook from the `ops_sla` template; reads `support_tickets.csv` (with the derived SLA columns) from the same folder |
| `output/tableau/handoff.md` | Why this template, design rationale, validation result and the verification checklist |
| `output/verification.json` | Metrics recomputed from the CSV: 750 tickets, median 6.9 h, 58 open, 13.2% SLA breach rate |

The accent marks SLA problems only: months and categories above the 10% breach ceiling, priorities whose median resolution
exceeds their target. Opened in Tableau Desktop 2026.2 on 2026-11-26: it renders as generated (screenshot in
`docs/screenshots/ops_sla.png`); the filter actions still need a manual click-through.

## `ar_aging/`: accounts receivable aging review (synthetic data)

**Business question:** how much of our receivables is late, how late, and which customers do we call first?

**Data:** 556 synthetic ledger rows as of 2026-11-30 (`scripts/make_ar_aging_sample.py`, fixed seed): 335 paid invoices,
214 open ones spread over the aging buckets (some partly paid), 7 credit notes, 40 customers, four collectors. Most of
the money over 60 days past due sits with a few customers. No real company data.

| File | What it is |
|---|---|
| `input/open_invoices.csv` | One row per invoice or credit note: dates, open and invoice amount, terms, collector, status, paid date, as-of date |
| `output/tableau/ar_aging.twb` | The generated workbook from the `ar_aging` template; reads `open_invoices.csv` (with the derived aging columns) from the same folder |
| `output/tableau/handoff.md` | Why this template, design rationale, validation result and the verification checklist |
| `output/verification.json` | Metrics recomputed from the CSV: $3.39M open AR, 51.1% overdue, $674.8K over 60 days, DSO 77 days |

The accent marks money that needs a call only: the 61-90 and 90+ buckets and the three largest overdue customers. Paid
rows and credit notes are never netted into a bucket. Opened in Tableau Desktop 2026.2 on 2026-11-26: it renders as
generated (`docs/screenshots/ar_aging.png`); the filter actions still need a manual click-through.

## `pnl_margin/`: profit and margin review (synthetic data)

**Business question:** where is margin made or lost against the prior year, by month and by segment?

**Data:** 1,950 synthetic P&L rows (`scripts/make_pnl_sample.py`, fixed seed): 24 months of actuals (Nov 2024 - Oct 2026)
for five segments and 13 lines (product and service revenue, sales returns, materials, direct labor, five OpEx lines,
depreciation, interest, income tax), stored as a signed export (costs negative), plus 390 Budget rows for Jul - Dec 2026
that the template excludes. Two segments (Consumer, Online) lose about 3 points of gross margin and three months
(Feb, Jun, Sep 2026) dip about 3.5 points; the headline margin is nearly flat. No real company data.

| File | What it is |
|---|---|
| `input/pnl_lines.csv` | One row per month, segment and P&L line: period, segment, line item, category, scenario, signed amount |
| `output/tableau/pnl_margin.twb` | The generated workbook from the `pnl_margin` template; reads `pnl_lines.csv` (with the derived P&L columns) from the same folder |
| `output/tableau/handoff.md` | Why this template, design rationale, validation result and the verification checklist |
| `output/verification.json` | Metrics recomputed from the CSV: $47.54M revenue, 42.8% gross margin, 15.3% operating margin, $7.26M operating income; the Budget rows are named in `warnings` |

The accent marks what got worse than the prior year only: the three months and two segments with a lower gross margin,
and operating cost lines whose share of revenue went up (none in the sample: COGS fell, interest and tax never take the
accent). Opened in Tableau Desktop 2026.2 on 2026-11-26: it renders as generated (`docs/screenshots/pnl_margin.png`);
the filter actions still need a manual click-through.

## `saas_retention/`: subscription retention review (synthetic data)

**Business question:** is recurring revenue growing on its own customer base, which segments leak, and which customers
took the most MRR away?

**Data:** 10,806 synthetic MRR rows (`scripts/make_saas_sample.py`, fixed seed): one row per paying customer and month
over 24 months (Nov 2024 - Oct 2026) for four segments (Enterprise, Mid-Market, SMB, Education), with a few add-on lines
exported as a second row and customers who leave and come back. An SMB price change (Mar 2026) and Education summer
non-renewals (Jul 2026) make net new MRR negative in those two months; Enterprise and Mid-Market retain more than 100%
of their revenue, SMB and Education far less. No real company data.

| File | What it is |
|---|---|
| `input/mrr_by_customer.csv` | One row per customer and month: customer ID, name, segment, month, MRR |
| `output/tableau/saas_retention.twb` | The generated workbook from the `saas_retention` template; reads `mrr_by_customer.csv` (the customer-month table with the derived MRR columns) from the same folder |
| `output/tableau/handoff.md` | Why this template, design rationale, validation result and the verification checklist |
| `output/verification.json` | Metrics recomputed from the CSV: $2.57M ending MRR, +$50.4K net new MRR, 104.1% NRR (GRR 86.9%), 0.6% logo churn |

The accent marks what needs a retention play only: the two months with a net MRR loss, the two segments below 100% NRR
and, among the ten customers with the largest net loss, those who left. Not yet opened in Tableau Desktop.

## `sales_pipeline/`: sales pipeline review (synthetic data)

**Business question:** how much revenue is in play, how much of it is likely to close, is the team still winning at its
usual rate, and which deals have slipped past the date the forecast counts on?

**Data:** 859 synthetic CRM opportunities (`scripts/make_pipeline_sample.py`, fixed seed) exported on 2026-11-27: deals
created since Jan 2025 in three segments (Enterprise, Mid-Market, SMB), worked by eight reps through Prospecting ->
Negotiation -> Closed Won / Closed Lost. A competitor entering the Mid-Market and SMB in September 2026 pulls the win rate
and bookings of the last 90 days below the 90 days before; large Enterprise deals slip, so 15 open deals are past their
expected close date. About one row in ten leaves the probability blank (the stage default applies) and one opportunity is
exported twice (the later row wins). No real company data.

| File | What it is |
|---|---|
| `input/pipeline_opps.csv` | One row per opportunity: ID, name, account, owner, segment, stage, amount, probability, close date, created date |
| `output/tableau/sales_pipeline.twb` | The generated workbook from the `sales_pipeline` template; reads `pipeline_opps.csv` (one row per opportunity with the derived pipeline columns) from the same folder |
| `output/tableau/handoff.md` | Why this template, design rationale, validation result and the verification checklist |
| `output/verification.json` | Metrics recomputed from the CSV: $8.24M open pipeline (85 deals), $3.93M weighted, 26.0% win rate (32.5% the 90 days before), $1.39M bookings ($2.95M before) |

The accent marks only deals whose expected close date has passed while they are still open: the Past due column ($1.28M
in 15 deals) and the slipped deal among the ten largest. Rendered in Tableau Desktop 2026.2 (2026-11-29); filter actions not yet clicked through.
