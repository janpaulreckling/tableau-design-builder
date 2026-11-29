# TABLEAU WORKBOOK - template layout, rendering UNVERIFIED

**Template `sales_pipeline`** - Sales pipeline review (open and weighted pipeline, win rate, bookings, slipped deals) (chosen: auto).

> The template's own layout, with its data connection pointed at this dataset.
> Nothing has been rendered in Tableau. Status: **UNVERIFIED** until the workbook is
> opened and checked (`tdb inspect-tableau <job>`). Nothing is published.

## Why this template

- all 4 required columns present (opportunity_id, stage, amount, close_date)
- 6/7 optional columns present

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

- **Why this template:** The data is one row per CRM opportunity, so the questions are how much revenue is in play, how much of it is likely to close, whether the team is winning more or less often than last quarter, and which deals have already slipped past the date the forecast counts on.
- **Chart:** KPI cards: open pipeline with its coverage of the last 90 days' bookings, weighted pipeline (open amount x win probability) with its share of the open amount, win rate by deal count and bookings of the deals closed in the last 90 days, each against the 90 days before. Win rate and bookings carry a slate sparkline of the 12 full months before the as-of month (the incomplete current month is left out, so the line never ends on a false dip); the two pipeline cards are today's snapshot and have none. Each line has its own scale and no axes: it shows the shape, the tooltip gives the month's value; compare levels on the cards, not line heights.
- **Chart:** Open pipeline by expected close month as columns on a zero baseline: Past due first, then the as-of month and the five after it, then Later, each labelled with its amount and deal count, so the forecast's timing and its slippage read in one view.
- **Chart:** Open pipeline by stage and the ten largest open deals as horizontal bars on a common zero baseline. Stages follow the funnel order, not the bar length, so the shape of the funnel is visible; the stage bars stay neutral grey because a stage is not in itself a problem.
- **Colour:** One accent (#D9531E) on muted slate, only for what needs action: the Past due column and every top-10 deal whose expected close date has passed while it is still open. There is no red/green. The flags compare aggregates in the view, so they follow the filter actions.
- **Interaction:** Clicking a close month filters the stages and the deal list (click Past due to see which stages and deals slipped); clicking a stage filters the close months and the deal list; clicking a deal filters the close months to that deal (dashboard filter actions). The ten deals are ranked on the whole file, so a stage shows those of the ten that belong to it. The KPI cards always show the full file.

## Verification checklist (Tableau Desktop)

**Numbers**

- [ ] Open pipeline equals the sum of open_amt; weighted pipeline the sum of weighted_amt (open amount x prob).
- [ ] Win rate equals the won deals over the closed deals with closed_back 0; the delta compares it with closed_back 1 in basis points.
- [ ] Open pipeline by expected close shows Past due first in the accent, then Nov 26 to Apr 27 and Later in grey in the sample.
- [ ] Clicking Past due filters the stage bars and the deal list to the slipped deals and leaves the four KPI cards unchanged.
- [ ] The header line top right reads 'As of <as-of date> · N past-due deals · $X'; N and $X equal the deal count and amount of the Past due bar (sample: As of November 27, 2026 · 15 past-due deals · $1.28M) and stay unchanged when a bar is clicked.
- [ ] The first two KPI labels end in 'total portfolio': they never follow a filter action.
- [ ] Hovering a sparkline shows the month and the card's value for that month; clicking a breakdown bar leaves the sparklines unchanged.
- [ ] Expected values from the CSV: Open pipeline: $8,238,750.00; Weighted pipeline: $3,930,035.00; Win rate: 26.0%; Bookings: $1,392,000.00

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
