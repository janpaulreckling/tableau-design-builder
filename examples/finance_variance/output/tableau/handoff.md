# TABLEAU WORKBOOK - template layout, rendering UNVERIFIED

**Template `finance_variance`** - Budget vs actual variance (operating expenses by department and account) (chosen: auto).

> The template's own layout, with its data connection pointed at this dataset.
> Nothing has been rendered in Tableau. Status: **UNVERIFIED** until the workbook is
> opened and checked (`tdb inspect-tableau <job>`). Nothing is published.

## Why this template

- all 4 required columns present (period, department, actual_usd, budget_usd)
- 3/3 optional columns present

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

- **Why this template:** The data has a period, a department, an actual and a budget, so the question is where spend runs ahead of plan and how it develops over the year.
- **Chart:** KPI cards: actual, budget, variance in dollars and in percent, all signed as actual minus budget, with the comparison base as context. Each card carries a slate sparkline over every month in the file, because the cards total all months. Each line has its own scale and no axes: it shows the shape, the tooltip gives the month's value; compare levels on the cards, not line heights.
- **Chart:** Monthly actual as columns on a zero baseline; each column is labelled with its variance to budget, so the budget comparison is read as a number, not estimated from two bar heights.
- **Chart:** Variance by department and top 10 accounts as horizontal bars from a zero baseline, sorted by unfavorable variance: length encodes the size of the miss, and the sort puts the biggest one first.
- **Colour:** One accent (#D9531E) on muted slate. The accent marks unfavorable variance only (over budget for expenses, under budget for revenue); favorable bars are light grey. There is no red/green.
- **Interaction:** Clicking a department bar filters the monthly chart and the account ranking (dashboard filter action); the KPI cards always show the full file.

## Verification checklist (Tableau Desktop)

**Numbers**

- [ ] Actual card equals the sum of actual_usd in the CSV; Budget card equals the sum of budget_usd.
- [ ] Variance card equals Actual minus Budget; Variance % equals that difference divided by Budget.
- [ ] A department bar equals the sum over its rows of (actual - budget) for expense rows and (budget - actual) for revenue rows.
- [ ] Clicking a department leaves the four KPI cards unchanged.
- [ ] Hovering a sparkline shows the month and the card's value for that month; clicking a breakdown bar leaves the sparklines unchanged.
- [ ] Expected values from the CSV: Actual (net cost): $17,156,438.56; Budget (net cost): $16,711,530.00; Variance vs budget: $444,908.56; Variance % vs budget: 2.7%; Net unfavorable variance: $444,908.56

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
