# TABLEAU HANDOFF (spec) - workbook rendering UNVERIFIED

**Design A - Review queue first** (auto (recommended)). Question: Which payments do I review first, and why are they stuck?

> Working copy built from the owned template (layout rebuilt automatically where sheets exist) plus a written spec.
> Nothing has been rendered in Tableau. Status: **UNVERIFIED** until the working copy is
> opened, rebuilt per this spec and checked (`tdb inspect-tableau <job>`). Nothing is published.

- Template: Template examples/cash_close_review/input/close.twb (Owned by the user (built for their own cash-reconciliation-engine project).); working copy close__design-A.twb, sha256 370a817d1165843f (template sha256 d1e1ccc320c77f2f, unchanged). 34 lines differ from the template.
- Automatic workbook generation: dashboard layout rebuilt in the working copy; headless checks PASSED
- Dashboard: fixed 1280 x 860 px. Drill model: `filter-to-list` - Click an exception reason or aging bucket to filter the review queue to those payments.

## Automatic layout build (working copy)

| View | Sheet | Zone id | x,y,w,h px |
|---|---|---|---|
| kpi_review | `KPI review` | 5 | 8, 60, 1184, 50 |
| queue | `Action_Table` (pop-up panel promoted) | 40 | 8, 118, 744, 698 |
| by_reason | `Exception queue by reason` | 9 | 768, 118, 424, 362 |
| by_aging | `Unmatched cash aging` | 10 | 768, 488, 424, 328 |

Still manual (no matching sheet in the template):
- none

Patches:
- textscan connection directory '.' -> 'examples/cash_close_review/input'
- viewpoint 'KPI rate' removed from dashboard window
- viewpoint 'KPI payments' removed from dashboard window
- viewpoint 'KPI cash' removed from dashboard window
- viewpoint 'Spark rate' removed from dashboard window
- viewpoint 'Spark cash' removed from dashboard window
- viewpoint 'Spark review' removed from dashboard window
- viewpoint 'Spark review cash' removed from dashboard window
- viewpoint 'Status panel' removed from dashboard window
- viewpoint 'Tier spark' removed from dashboard window
- viewpoint 'Tier bars' removed from dashboard window
- viewpoint 'Open items bars' removed from dashboard window
- datasource: added calculated field 'Severity' = CASE [severity] WHEN "critical" THEN "1 critical" WHEN "serious" THEN "2 serious" WHEN "warning" THEN "3 warning" ELSE "4 none" END
- Action_Table: status shown as 'Review'/'Unmatched', id as last 6 characters (full id kept on Detail for the review-app link); table font 9 -> 10 pt
- Action_Table: rows start with Severity (ranked critical, serious, warning); 4 row levels sorted by MAX(age_days) desc, i.e. the group holding the oldest item first
- queue header text: 'Sorted by severity, then oldest first'
- action 'Filter from Tier bars' removed: source sheet 'Tier bars' is no longer on the dashboard
- action 'Filter from Exception queue by reason': filters only ['Action_Table']
- action 'Filter from Unmatched cash aging': filters only ['Action_Table']

Removed from the dashboard (sheets stay in the workbook): bitmap#200, KPI rate#3, Spark rate#120, KPI payments#4, Spark cash#121, Spark review#122, KPI cash#6, Spark review cash#123, Status panel#131, Open items bars#153, Tier bars#152, dashboard-object#43

Headless checks: well_formed_xml=True, zone_ids_unique=True, zones_reference_existing_sheets=True, no_hidden_zones=True, in_bounds=True, no_overlaps=True, floating_zones=0, canvas_px=[1280, 860]

## Sheet mapping (reading order)

| # | View | Sheet | Action | Chart type | Fields | Zone x,y,w,h px | Zone change |
|---|---|---|---|---|---|---|---|
| 1 | Today's work | `KPI review` | reuse sheet, adjust as listed | Text (BANs: one measure per sheet or Measure Names on Columns) | metrics: cash_usd, auto_match_rate, review_items, review_usd | 0, 56, 1200, 58 | (756, 146, 154, 62) -> (0, 56, 1200, 58) |
| 2 | Review queue (severity, then oldest) **(dominant)** | `Action_Table` | reuse sheet, adjust as listed | Text table, sorted by severity rank then age desc | rows: severity, status, exception, customer, ref; columns: age_days, amount | 0, 114, 760, 706 | (224, 172, 1032, 668) -> (0, 114, 760, 706) |
| 3 | Cash awaiting review by exception reason | `Exception queue by reason` | reuse sheet, adjust as listed | Bar, horizontal, sorted descending, value labels on | rows: exception; columns: SUM(amount) [review rows] | 760, 114, 440, 370 | (650, 286, 276, 232) -> (760, 114, 440, 370) |
| 4 | Cash awaiting review by age | `Unmatched cash aging` | reuse sheet, adjust as listed | Bar, vertical, aging buckets in canonical order | columns: aging; rows: SUM(amount) [review rows] | 760, 484, 440, 336 | (962, 286, 284, 232) -> (760, 484, 440, 336) |

## Remove from the dashboard (keep the sheets in the workbook)

- `KPI rate`
- `Spark rate`
- `KPI payments`
- `Spark cash`
- `Spark review`
- `KPI cash`
- `Spark review cash`
- `Status panel`
- `Open items bars`
- `Tier bars`

## Interaction rules

- Filter action: source `Exception queue by reason` -> target `Action_Table`, run on Select, fields exception, on clear: Show all values - Select reason -> queue shows only it
- Filter action: source `Unmatched cash aging` -> target `Action_Table`, run on Select, fields aging, on clear: Show all values - Select bucket -> queue shows only it
- Tooltip on `Action_Table`: id, customer, source - Payment detail on hover

Not built (data does not support it):
- Open the ERP invoice for a payment: not offered, data has no invoice_id field

## Preserved calculations (do not edit; verified in the source project)

| Caption | Formula |
|---|---|
| Metric view | `"Cash at stake (USD)"` |
| Payments | `1` |
| Auto-matched | `SUM(IIF([status]="Auto-matched",1,0))` |
| Auto-match rate | `[Calc_auto] / SUM([Number of Records])` |
| To review | `SUM([Number of Records]) - [Calc_auto]` |
| Cash to review | `SUM(IIF(NOT [status]="Auto-matched",[amount_usd],0))` |
| Share of all payments | `SUM([Number of Records]) / MIN({FIXED : SUM([Number of Records])})` |
| Selected metric | `IF [Parameters].[p_Metric_View] = "Payment count (#)" THEN SUM([Number of Records]) ELSE SUM([amount_usd]) END` |
| Metric prefix | `IF [Parameters].[p_Metric_View] = "Payment count (#)" THEN "" ELSE "$" END` |
| SLA note | `IF [age_days] > 7 THEN "   Past 7d SLA" ELSE "" END` |
| Gap to target (pp) | `ROUND(([Calc_rate] - 0.85) * 100, 0)` |
| Target auto-match rate | `MIN(0.85)` |
| No-select source | `TRUE` |
| No-select target | `FALSE` |
| Customer / payer | `IF ISNULL([customer]) OR [customer] = "" THEN "Unknown payer" ELSE [customer] END` |
| Close state | `IF [Calc_review] > 0 THEN "Blocked" ELSE "Ready" END` |
| Close status | `IF [Calc_review] > 0 THEN "●  Close blocked · " + STR([Calc_review]) + " items · $" + STR(ROUND([Calc_review_usd] / 1000, 1)) + "k to clear" ELSE "●  Ready to close" END` |
| Cumulative cash | `RUNNING_SUM(SUM([amount_usd]))` |
| Cash received (month) | `MIN({FIXED : SUM([amount_usd])})` |
| Step | `-SUM([amount_usd])` |
| Age (days) | `MIN([age_days])` |
| Column 1 | `MIN(0.0)` |
| Column 2 | `MIN(0.0)` |
| Column 3 | `MIN(0.0)` |
| Column 4 | `MIN(0.0)` |
| Column 5 | `MIN(0.0)` |
| Column 6 | `MIN(0.0)` |
| Column 7 | `MIN(0.0)` |
| Column 8 | `MIN(0.0)` |
| Column 9 | `MIN(0.0)` |
| Column 10 | `MIN(0.0)` |
| Column 11 | `MIN(0.0)` |
| Rest of payments | `1 - [Calc_share]` |
| Share of cash at stake | `SUM([amount_usd]) / MIN({FIXED : SUM(IIF([status]<>"Auto-matched",[amount_usd],0))})` |
| Cash (K) | `"$" + STR(ROUND(SUM([amount_usd]) / 1000, 1)) + "K"` |
| Status label | `IF [status] = "Matched, needs review" THEN "Needs review" ELSE [status] END` |
| Tier label | `STR(SUM([Number of Records])) + IIF(SUM([Number of Records]) = 1, " payment  ·  $", " payments  ·  $") + STR(ROUND(SUM([amount_usd]) / 1000, 1)) + "K"` |
| Age tag | `"· " + STR(MAX([age_days])) + " d"` |
| SLA flag | `IF MAX([age_days]) > 7 THEN " !" ELSE "" END` |
| SLA days | `MIN(7)` |
| Share of cash awaiting review | `MIN({FIXED : SUM(IIF([status]<>"Auto-matched",[amount_usd],0))}) / MIN({FIXED : SUM([amount_usd])})` |
| Auto-match rate (whole close) | `MIN({FIXED : SUM(IIF([status]="Auto-matched",1,0))}) / MIN({FIXED : SUM([Number of Records])})` |
| Gap to target (whole close) | `ROUND(([Calc_k_rate] - 0.85) * 100, 0)` |
| Payments (whole close) | `MIN({FIXED : SUM([Number of Records])})` |
| To review (whole close) | `MIN({FIXED : SUM(IIF([status]<>"Auto-matched",1,0))})` |
| Cash to review (whole close) | `MIN({FIXED : SUM(IIF([status]<>"Auto-matched",[amount_usd],0))})` |
| Cash received (K) | `"$" + STR(INT(ROUND(MIN({FIXED : SUM([amount_usd])}) / 1000, 0))) + "K"` |
| Unmatched payments | `MIN({FIXED : SUM(IIF([status]="Unmatched",1,0))})` |
| Needs-review payments | `MIN({FIXED : SUM(IIF([status]="Matched, needs review",1,0))})` |
| Unmatched cash (K) | `"$" + STR(ROUND(MIN({FIXED : SUM(IIF([status]="Unmatched",[amount_usd],0))}) / 1000, 1)) + "K"` |
| Needs-review cash (K) | `"$" + STR(ROUND(MIN({FIXED : SUM(IIF([status]="Matched, needs review",[amount_usd],0))}) / 1000, 1)) + "K"` |
| Status | `IF [status] = "Matched, needs review" THEN "Review" ELSE [status] END` |
| Ref | `"…" + RIGHT([source_id], 6)` |
| SLA tag | `IF [age_days] > 7 THEN " · Past 7d SLA" ELSE "" END` |
| Rank by amount | `RANK_UNIQUE(SUM([amount_usd]))` |
| Open item | `[exception_reason] + " · " + LEFT(IIF(ISNULL([customer]) OR [customer] = "", "unknown payer", [customer]), 16) + " · …" + RIGHT([source_id], 4)` |

## Runtime verification checklist (Tableau Desktop)

- [ ] Working copy opens without data-source errors (CSV paths resolve)
- [ ] Every mapped sheet exists and shows the chart type above
- [ ] Zone geometry matches the table (Layout pane x/y/w/h)
- [ ] KPI values equal the HTML preview's verified metrics
- [ ] Each action filters/highlights as described; clearing restores all rows
- [ ] Then run `tdb mark-verified <job> --notes "..."`
