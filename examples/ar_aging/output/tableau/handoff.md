# TABLEAU WORKBOOK - template layout, rendering UNVERIFIED

**Template `ar_aging`** - Accounts receivable aging (open AR, overdue share, 61+ exposure, DSO, who to call) (chosen: auto).

> The template's own layout, with its data connection pointed at this dataset.
> Nothing has been rendered in Tableau. Status: **UNVERIFIED** until the workbook is
> opened and checked (`tdb inspect-tableau <job>`). Nothing is published.

## Why this template

- all 5 required columns present (invoice_id, customer, invoice_date, due_date, open_amount)
- 6/6 optional columns present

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

- **Why this template:** The data has an open amount and a due date per invoice, so the question is how much is owed, how late it is, and which customers to call first.
- **Chart:** KPI cards: open AR, the overdue share, the money over 60 days past due, and DSO (or the average days past due when the file has no paid invoices to measure sales against; the card says why). No sparklines: the file is one as-of snapshot, so there is no monthly history of open AR, and a line by invoice month would show invoice age, not a trend.
- **Chart:** Open AR by days past due as columns in bucket order on a zero baseline, so the shape of the ledger is read left (current) to right (oldest).
- **Chart:** Top 10 overdue customers as horizontal bars sorted by overdue amount, and the money not yet due by days to due date as columns, for the cash forecast.
- **Colour:** One accent (#D9531E) on muted slate. The accent marks only the buckets 61+ days past due and the three largest overdue customers; everything else is grey. There is no red/green. Credit notes and paid invoices are never netted into a bucket.
- **Interaction:** Clicking a bucket filters the customer list; clicking a customer filters the buckets and the coming-due view (dashboard filter actions); the KPI cards always show the full file.

## Verification checklist (Tableau Desktop)

**Numbers**

- [ ] Open AR equals the sum of open_amount over unpaid rows with a positive amount; the bucket columns add up to it.
- [ ] Overdue share equals the open amount past its due date (as of the as-of date) divided by Open AR.
- [ ] The fourth card reads DSO when the file holds paid invoices, else Avg days past due with the reason in grey.
- [ ] Clicking a customer leaves the four KPI cards unchanged.
- [ ] Expected values from the CSV: Open AR: $3,385,376.06; Overdue share: 51.1%; Over 60 days past due: $674,795.53; DSO: 77 days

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
