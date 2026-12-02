# Backlog and decisions not taken (2026-12-01)

Each item names what it needs before it is worth building. Nothing here is implemented.

## Bullet chart (deferred)
A bullet chart (actual against a target band) would help only where a target exists per row: SLA hours per priority in
`ops_sla` (median against target, now drawn as a line on each bar) or budget in `finance_variance`. Prerequisite: a
bullet worksheet saved by Tableau Desktop (a reference band plus a distribution band on a bar) to copy the XML from;
none is in `templates/`, and the project rule is not to invent attributes. Until then the bar-plus-reference-line
design stays. Next step: the product owner saves a minimal bullet chart from Desktop into `library/`.

## Metric direction (favourable vs. unfavourable)
Already explicit where it matters: `higher_is_better` account types in `finance_variance` (`budget_actuals.yaml`, the only contract with the field) decide the sign of
"unfavorable" (`data.adverse_variance`), growth and variance keep their numeric sign, and the accent marks only what needs
action (breach rate above the ceiling, overdue share, top losses). Open: a per-metric `direction` field in the
contracts (`higher | lower | neutral`) so that the KPI delta text could say "favourable" in words, not only by colour.
That touches every template's delta text, so it must be done together with a Desktop re-acceptance of those templates.

## Currency setting (decided: stay in dollars)
Decision (2026-12-02, product owner): templates keep the dollar glyph. No `currency` field is planned.
Online Retail II is in sterling, so its example says so in text. If a sterling deployment is ever needed, the
fix is a `currency` field in the contract replacing the glyph (Python formats and the 41 `$` format strings in
`sales_growth.twb`); that would change the template revision and need a new Desktop check.

## Cohort hygiene (saas_retention): done and open
Done: the grain is one row per customer and month (duplicates summed), NRR/GRR use the base-month payers as a fixed
denominator, short files say they cover fewer than 12 months, and (new) a calendar month with no rows at all now warns
instead of reading as mass churn. Open, needs real data to judge: right-censoring of the newest month (a partial export
month looks like churn), and a missing row versus a genuine zero (the app treats both as 0 MRR and counts a churn
inferred only from a missing row; no open per-customer MRR dataset exists to test this on).

## Ninth template
HR (headcount, attrition, time to fill) would reuse the same cohort/rate logic as saas_retention. Supply chain (on-time
in full, stock cover) would be a genuinely different decision (stock against demand). Neither adds value before the
eight existing templates pass Desktop acceptance. Prerequisite for either: a real, licensed dataset with a stable grain.
