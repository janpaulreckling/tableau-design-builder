# Interview case: from a raw P&L export to a margin review in one run

A portfolio case for analyst interviews (FP&A, finance and business intelligence). Use the synthetic sample in
`examples/pnl_margin/`; do not show client data.

## The business question
A CFO reviews the monthly P&L before a quarterly business review. The question: which segments and cost lines need
action to protect gross margin next quarter? A flat headline margin can hide the answer.

## The data
- `examples/pnl_margin/input/pnl_lines.csv`: 1,950 rows from an ERP-style export. 24 months, 5 segments, 13 P&L lines.
- Budget rows (390) are in the export but are excluded from every number, and the tool says so in its warnings.
- No control total was supplied, so the run reports `not_reconciled`. The tool does not claim a tie-out it did not make.

## What the tool did
1. Read the brief (audience, decision, requested views) and matched the file to the `pnl_margin` template.
2. Checked the columns and the scenario field, and excluded budget rows with a stated reason.
3. Built a workbook with four KPI cards against the prior year, a monthly revenue and margin view, a gross margin view
   by segment and a cost-share view.
4. Validated the workbook structure before handing it over.

## Headline figures (same numbers the app computes from the file)
| Measure | Value | Versus prior year |
|---|---|---|
| Revenue | $47.54M | ▲ +6.6% |
| Gross margin | 42.8% | ▲ +15 bps |
| Operating margin | 15.3% | ▲ +47 bps |
| Operating income | $7.26M | ▲ +$657.9K · favorable |

The headline margin looks steady. The accent in the workbook marks the months and segments whose gross margin is below
the prior year, and the cost lines whose share of revenue rose. That is where the review should start. The deltas were checked against the workbook in Tableau Desktop
2026.2 (see `docs/CAPABILITIES.md`, revision `d573cf28ad32`).

## Talk track (about 90 seconds)
- **Problem (15 s):** "The CFO asked which segments and cost lines need action. The headline margin was flat, so the
  question was where it was hiding."
- **Data and rules (20 s):** "The export mixed budget with actuals. I excluded budget from every number and kept the
  exclusion visible, so nobody reads a budget figure as an actual."
- **Tool (25 s):** "I gave the tool the CSV and a short brief. It chose the template, built the KPIs as deltas against
  the prior year, and validated the workbook. Everything it assumed is listed in the output."
- **Result and limits (30 s):** "The four headline figures recompute from the file to the cent. There is no ledger control
  total, so the run is honestly marked not reconciled. I checked the workbook in Tableau Desktop before calling it verified."

## Questions to expect, with answers
- **How do you know the numbers are right?** I recomputed each headline figure independently in SQLite from the same CSV,
  and the app's numbers matched to the cent. Without an outside control total, the output says `not_reconciled`, and I
  do not claim more.
- **What would you change for production?** A control total from the ledger, a refresh schedule and row-level access
  rules. None of these are built.
- **What did you not automate?** Opening the workbook in Tableau Desktop and clicking through the filter actions. Those
  stay a human check, recorded per template revision.
- **Why a template and not free-form charts?** Repeatable layout and one accent colour make a review faster and make
  two runs comparable.
