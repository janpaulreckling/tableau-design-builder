# Showcase: a P&L margin review from one CSV

From a raw P&L export to an executive workbook in one run. Everything here uses synthetic sample data in
`examples/pnl_margin/`. No client data is included.

**Status:** the template is in the library and the workbook has been opened in Tableau Desktop. The current
check per template revision is in [`CAPABILITIES.md`](CAPABILITIES.md), which is generated from the verification
record and is the single source for that status.

## The business question

A CFO reviews the monthly P&L before a quarterly business review. Which segments and cost lines need action to
protect gross margin next quarter? The headline margin looks flat, and the workbook shows where it hides.

## Run it yourself

Option 1, the desktop app: open the app and drop `examples/pnl_margin/input/pnl_lines.csv` into the window. The
app matches the P&L template from the columns.

Option 2, the command line:

```bash
uv sync
uv run tdb run examples/pnl_margin/input/brief.yaml --dataset datasets/pnl_lines.yaml --mode auto \
  --template pnl_margin --wait
```

The job prints its folder under `work/jobs/`. The workbook is in `tableau/pnl_margin.twb`, and it reads the CSV
copy beside it. Open that workbook in Tableau Desktop, not the template in `templates/`, which needs the CSV
next to it.

## What goes in and what comes out

| | File | Size |
|---|---|---|
| In | `examples/pnl_margin/input/pnl_lines.csv` | 1,950 rows: 24 months, 5 segments, 13 P&L lines |
| In | `examples/pnl_margin/input/brief.yaml` | Audience, decision, the views the CFO asked for |
| Out | `examples/pnl_margin/output/tableau/pnl_margin.twb` | The workbook, built from the template |
| Out | `examples/pnl_margin/output/analysis.json` | The template match, the metric definitions and the warnings |

## What the numbers say

Current window: the 12 months to October 2026. Prior year: the 12 months before that. Budget rows are excluded
and the tool says so.

| Measure | Value | Versus prior year |
|---|---|---|
| Revenue | $47.54M | ▲ +6.6% · favorable |
| Gross margin | 42.8% | ▲ +15 bps · favorable |
| Operating margin | 15.3% | ▲ +47 bps · favorable |
| Operating income | $7.26M | ▲ +$657.9K · favorable |

These figures were recomputed independently from the CSV in SQLite and match the app's own P&L rules to the cent.
The reconciliation status is `not_reconciled`, because the sample has no control total from the ledger. The tool
says so rather than claiming a tie-out.

## Talk track

The 90-second walkthrough, with the expected questions and answers, is in
[`INTERVIEW_CASE.md`](INTERVIEW_CASE.md).

## More templates are coming

This is one of eight templates in the library today: cash close, sales growth, budget vs actual variance, support
SLA, accounts receivable aging, P&L margin, subscription retention and sales pipeline. Each one reads a different
kind of export and follows the same layout rules.

Planned or under consideration, not built yet:

- A bullet chart for actual against target. It waits for a reference chart saved from Tableau Desktop, because
  the project does not invent Tableau XML.
- A ninth template, HR or supply chain, only once a real dataset with a stable grain is available.

Each new template gets its own sample, its own Tableau Desktop check and a line in the capabilities page before
it counts as done.
