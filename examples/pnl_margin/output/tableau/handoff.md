# TABLEAU WORKBOOK - template layout, rendering UNVERIFIED

**Template `pnl_margin`** - P&L margin structure (revenue, gross and operating margin vs prior year, by month and segment) (chosen: auto).

> The template's own layout, with its data connection pointed at this dataset.
> Nothing has been rendered in Tableau. Status: **UNVERIFIED** until the workbook is
> opened and checked (`tdb inspect-tableau <job>`). Nothing is published.

## Why this template

- all 5 required columns present (period, segment, line_item, category, amount_usd)
- 1/1 optional columns present

## Headless validation

Result: **PASSED**

- well_formed_xml: True
- datatypes_valid: True
- formulas_balanced: True
- no_dropdown_filters: True
- no_static_colour_override: True
- fields_declared: True
- kpi_cards_never_filtered: True
- fields_in_csv: True
- zone_ids_unique: True
- zones_reference_existing_sheets: True
- in_bounds: True
- no_overlaps: True
- no_hidden_zones (info): True - hidden pop-up panels are shown by a toggle button on the dashboard
- floating_zones (info): 0 - floating objects on the dashboard
- canvas_px (info): [1280, 860] - fixed dashboard size

## Design rationale

- **Why this template:** The data is a monthly P&L by segment and line, so the question is where margin is made or lost: how the last 12 months compare with the same months a year earlier, which months and segments slipped, and which cost line ate into revenue.
- **Chart:** KPI cards for the last 12 months of actuals: revenue (growth vs PY), gross margin and operating margin (change in basis points), operating income (dollar change). Operating income is EBIT: revenue less COGS, OpEx and D&A, before interest and tax. Each card carries a slate sparkline of the 12 current months (prior-year and budget rows stay off the line). Each line has its own scale and no axes: it shows the shape, the tooltip gives the month's value; compare levels on the cards, not line heights.
- **Chart:** Monthly revenue as columns on a zero baseline, each labelled with its gross margin, so volume and margin read in one view without a dual axis.
- **Chart:** Gross margin by segment as horizontal bars sorted by margin, and each cost category as a share of revenue, both on a common zero baseline. Margins are always ratios of sums, never averages of row percentages.
- **Colour:** One accent (#D9531E) on muted slate, only for what got worse than the prior year: months and segments whose gross margin is below the same period a year earlier, operating cost lines (COGS, OpEx, D&A) whose share of revenue went up; interest and tax rise with profit and never take it. Everything else is grey. There is no red/green. The flags compare two aggregates in the view, so they follow the filter actions.
- **Interaction:** Clicking a month filters the segments and the cost shares to that month (and the same month last year); clicking a segment filters the months and the cost shares to that segment (dashboard filter actions). The KPI cards always show the full file.

## Verification checklist (Tableau Desktop)

**Numbers**

- [ ] Revenue equals the sum of revenue_amt over the rows with comp_period Current; the card's window matches window_label.
- [ ] Gross margin equals (revenue_amt - cogs_amt) / revenue_amt summed over the Current rows; the change in bps compares it with the Prior rows.
- [ ] Budget or Forecast rows (comp_period blank) change no number on the dashboard.
- [ ] Clicking a segment re-colours the months by that segment's margin vs its own prior year and leaves the four KPI cards unchanged.
- [ ] Hovering a sparkline shows the month and the card's value for that month; clicking a breakdown bar leaves the sparklines unchanged.
- [ ] Expected values from the CSV: Revenue: $47,542,174.84; Gross margin: 42.8%; Operating margin: 15.3%; Operating income: $7,259,060.59

**Filter actions**

- [ ] Clicking a bar filters the charts the action targets; clicking it again (or a blank area) restores all rows
- [ ] The KPI cards do not change when a bar is selected

**Layout**

- [ ] Workbook opens without data-source errors (no prompt to locate the CSV)
- [ ] Every card sits inside the fixed canvas with no clipped axis labels or overlapping zones
- [ ] Accent colour appears only on the marks named under Colour above
- [ ] After publishing to Tableau Public: accent colours and mark labels look the same as in Desktop
- [ ] Then run `tdb mark-verified <job> --notes "..."`

## Publish to Tableau Public (manual, optional)

1. Open the `.twb` in Tableau Desktop and confirm the dashboard looks right.
2. On the Data Source tab, switch the connection from Live to **Extract** (Tableau Public rejects live CSV connections).
3. File > Save As > **Tableau Packaged Workbook (.twbx)**; the extract is bundled under `Data/`.
4. Server > Tableau Public > Save to Tableau Public.
