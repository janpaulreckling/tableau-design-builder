# TABLEAU WORKBOOK - template layout, rendering UNVERIFIED

**Template `ops_sla`** - Support SLA (ticket volume, resolution time, open backlog, SLA breaches) (chosen: auto).

> The template's own layout, with its data connection pointed at this dataset.
> Nothing has been rendered in Tableau. Status: **UNVERIFIED** until the workbook is
> opened and checked (`tdb inspect-tableau <job>`). Nothing is published.

## Why this template

- all 3 required columns present (ticket_id, created_at, resolved_at)
- 3/5 optional columns present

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

- **Why this template:** The data has a created and a resolved time per ticket, so the question is how fast tickets are closed, how many wait, and where the SLA is missed.
- **Chart:** KPI cards: tickets, median resolution hours (the median, because a few very long tickets distort an average), open backlog, and SLA breach rate against a 10% ceiling. Each card carries a slate sparkline by ticket creation month over the whole file; the backlog line counts the tickets created that month that are still open. Each line has its own scale and no axes: it shows the shape, the tooltip gives the month's value; compare levels on the cards, not line heights.
- **Chart:** SLA breach rate by month as columns on a zero baseline with the ceiling as a reference line, so the months above it are read against one line, not estimated.
- **Chart:** Breach rate by category and median resolution by priority as horizontal bars from a zero baseline; the priority bars carry the SLA target as a line on each bar.
- **Colour:** One accent (#D9531E) on muted slate. The accent marks only months and categories above the breach ceiling and priorities whose median exceeds their target; everything else is grey. There is no red/green.
- **Interaction:** Clicking a category or a priority bar filters the monthly chart and the other breakdown (dashboard filter actions); the KPI cards always show the full file.

## Verification checklist (Tableau Desktop)

**Numbers**

- [ ] Tickets card equals the number of rows in the CSV; Open backlog equals the rows with a blank resolved_at.
- [ ] Median resolution equals the median of resolution_hours over resolved tickets.
- [ ] SLA breach rate equals Breached / (Met + Breached) from the sla_status column; open tickets still within target are not counted.
- [ ] Clicking a category leaves the four KPI cards unchanged.
- [ ] Hovering a sparkline shows the month and the card's value for that month; clicking a breakdown bar leaves the sparklines unchanged.
- [ ] Expected values from the CSV: Tickets: 2,258; Median resolution: 97.6 h; Open backlog: 67; SLA breach rate: 69.8%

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
