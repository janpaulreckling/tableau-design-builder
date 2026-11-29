# TABLEAU WORKBOOK - template layout, rendering UNVERIFIED

**Template `finance_close`** - Month-end cash reconciliation close (finance operations) (chosen: auto).

> The template's own layout, with its data connection pointed at this dataset.
> Nothing has been rendered in Tableau. Status: **UNVERIFIED** until the workbook is
> opened and checked (`tdb inspect-tableau <job>`). Nothing is published.

## Why this template

- all 8 required columns present (source_id, amount_usd, customer, status, match_tier, exception_reason, age_days, aging_bucket)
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
- no_hidden_zones (info): False - hidden pop-up panels are shown by a toggle button on the dashboard
- floating_zones (info): 2 - floating objects on the dashboard
- canvas_px (info): [1280, 860] - fixed dashboard size

## Design rationale

- **Why this template:** The data is a list of payments with a match status, an exception reason and an aging bucket, so the question is what blocks the close and how old it is.
- **Chart:** KPI cards: auto-match rate against its 85% target, cash received, items and cash awaiting review. No sparklines: the file is one close period with one as-of date, so there is no monthly series; the match-rate card keeps its progress bar to the 85% target.
- **Chart:** Match rate by tier, exception queue by reason and unmatched-cash aging as horizontal bars: categories compare by length on a zero baseline.
- **Colour:** One accent (#D9531E) on muted slate. The accent marks unmatched, blocked and aged cash, the items that need action; there is no categorical palette.
- **Interaction:** Clicking a bar filters the other charts; the toggle button opens the open-items table.

## Other layouts

- compare.html (designs A/B/C); `tdb choose <job> A|B|C` rebuilds one inside this template

## Verification checklist (Tableau Desktop)

**Numbers**

- [ ] Cash received equals the sum of amount_usd in the CSV.
- [ ] Auto-match rate equals auto-matched payments divided by all payments.
- [ ] Cash and items awaiting review equal the sums over Matched-needs-review and Unmatched rows.
- [ ] Expected values from the CSV: Auto-match rate: 75.9%; Auto-matched payments: 44; Payments in period: 58; Cash received: $210,423.98; Open AR: $234,775.85; Open exceptions: 14; Payments awaiting review: 14; Cash awaiting review: $35,165.25; Unapplied cash: $23,746.94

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
