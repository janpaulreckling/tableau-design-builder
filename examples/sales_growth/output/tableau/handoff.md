# TABLEAU WORKBOOK - template layout, rendering UNVERIFIED

**Template `sales_growth`** - Sales and e-commerce growth (revenue, margin, month-over-month growth, top products) (chosen: auto).

> The template's own layout, with its data connection pointed at this dataset.
> Nothing has been rendered in Tableau. Status: **UNVERIFIED** until the workbook is
> opened and checked (`tdb inspect-tableau <job>`). Nothing is published.

## Why this template

- all 3 required columns present (order_date, revenue_usd, product)
- 5/5 optional columns present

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

- **Why this template:** The data has an order date, revenue and a product, so the questions are how revenue develops over time and which products drive it.
- **Chart:** KPI cards: four headline numbers with context (latest month, month vs prior month). The growth card shows a sign, not an arrow, because it compares two real periods. Each card carries a slate sparkline of the latest 12 months (the growth line is month-over-month growth). Each line has its own scale and no axes: it shows the shape, the tooltip gives the month's value; compare levels on the cards, not line heights.
- **Chart:** Monthly revenue as bars on a zero baseline: one value per month, the latest month in the accent colour.
- **Chart:** Top 10 products and revenue by category as horizontal bars: long names stay readable, length encodes the value on a common zero baseline, no stacking.
- **Colour:** One accent (#D9531E) on muted slate. The accent marks what to read first (latest month, top 3 products); there is no categorical palette and no red/green.
- **Interaction:** Clicking a product or category bar filters the monthly trend (dashboard filter action); hovering a product shows its monthly revenue in a tooltip chart.

## Verification checklist (Tableau Desktop)

**Numbers**

- [ ] Revenue card equals the sum of revenue_usd in the CSV.
- [ ] Orders card equals the number of distinct order_id values (rows when order_id is blank).
- [ ] Growth card equals (latest month revenue - prior month revenue) / prior month revenue, read from the trend bars.
- [ ] Hovering a sparkline shows the month and the card's value for that month; clicking a breakdown bar leaves the sparklines unchanged.
- [ ] Expected values from the CSV: Revenue: $163,554.92; Gross margin: 45.2%; Revenue growth vs prior month: 24.5%; Orders: 600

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
