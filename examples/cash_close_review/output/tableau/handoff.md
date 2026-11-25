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
- fields_in_csv: True
- zone_ids_unique: True
- zones_reference_existing_sheets: True
- in_bounds: True
- no_overlaps: True
- no_hidden_zones (info): False - hidden pop-up panels are shown by a toggle button on the dashboard
- floating_zones (info): 2 - floating objects on the dashboard
- canvas_px (info): [1280, 860] - fixed dashboard size

## Other layouts

- compare.html (designs A/B/C); `tdb choose <job> A|B|C` rebuilds one inside this template

## Runtime verification checklist (Tableau Desktop)

- [ ] Workbook opens without data-source errors (no prompt to locate the CSV)
- [ ] KPI cards equal the verified metrics in verification.json
- [ ] Clicking a bar filters the other charts; clearing restores all rows
- [ ] Then run `tdb mark-verified <job> --notes "..."`
