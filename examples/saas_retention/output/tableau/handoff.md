# TABLEAU WORKBOOK - template layout, rendering UNVERIFIED

**Template `saas_retention`** - Subscription revenue retention (MRR growth, net revenue retention, churn, customers with the largest MRR loss) (chosen: auto).

> The template's own layout, with its data connection pointed at this dataset.
> Nothing has been rendered in Tableau. Status: **UNVERIFIED** until the workbook is
> opened and checked (`tdb inspect-tableau <job>`). Nothing is published.

## Why this template

- all 3 required columns present (customer_id, month, mrr)
- 2/2 optional columns present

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

- **Why this template:** The data is MRR per customer and month, so the question is whether recurring revenue grows on its own base: how much MRR was added or lost last month, how much of a year-old customer base is still paying (and expanding), which segments leak, and which customers took the most revenue away.
- **Chart:** KPI cards: ending MRR (growth vs last month), net new MRR (dollar change vs last month), net revenue retention of the customers paying 12 months ago with gross revenue retention next to it, and logo churn of the latest month with its counts. Ending MRR and net new MRR carry a slate sparkline of the 12-month window; NRR and logo churn have none, because they are cohort ratios, not a monthly series. Each line has its own scale and no axes: it shows the shape, the tooltip gives the month's value; compare levels on the cards, not line heights.
- **Chart:** MRR by month as columns on a zero baseline for the 12-month window, each labelled with its net new MRR (new + reactivation + expansion - contraction - churn), so growth and its direction read in one view.
- **Chart:** Net revenue retention by segment and the ten customers with the largest net MRR loss as horizontal bars on a common zero baseline. Retention is a ratio of sums (MRR now / MRR then of the same customers), never an average of customer percentages.
- **Colour:** One accent (#D9531E) on muted slate, only for what needs a retention play: months whose net new MRR is negative, segments below 100% net revenue retention, customers who left (customers who only downgraded stay grey). There is no red/green. The month and segment flags compare aggregates in the view, so they follow the filter actions.
- **Interaction:** Clicking a segment filters the months and the customer list to that segment; clicking a customer filters the months to that customer's MRR history (dashboard filter actions). The ten customers are ranked on the whole file, so a segment shows those of the ten that belong to it. The KPI cards always show the full file.

## Verification checklist (Tableau Desktop)

**Numbers**

- [ ] Ending MRR equals the sum of mrr over the rows with months_back 0; the delta compares it with months_back 1.
- [ ] Net revenue retention equals the sum of nrr_end divided by the sum of nrr_base; GRR uses grr_end.
- [ ] MRR by month shows 12 columns (in_window 1); Mar 26 and Jul 26 take the accent in the sample.
- [ ] Clicking a segment re-colours the months by that segment's own net new MRR and leaves the four KPI cards unchanged.
- [ ] Hovering a sparkline shows the month and the card's value for that month; clicking a breakdown bar leaves the sparklines unchanged.
- [ ] Expected values from the CSV: Ending MRR: $2,571,700.00; Net new MRR: $50,420.00; Net revenue retention: 104.1%; Logo churn: 0.6%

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
