# sales_growth on real data: UCI Online Retail II

**Status:** automated checks pass; Tableau Desktop rendering and interaction are **pending** (not yet checked by the
product owner; see `templates/verification.yaml`).

**Source:** UCI Machine Learning Repository #502, *Online Retail II* (Chen, D.),
<https://archive.ics.uci.edu/dataset/502>. Licence **CC BY 4.0** (attribution required; page read 2026-11-29). Invoice
lines of a UK online gift retailer, 2009-12-01 to 2011-12-09, 1,067,371 rows. Names are not personal data here:
customers appear only as numeric IDs, many lines have none.

**Not in git:** the raw xlsx (46 MB) and everything derived from it (about 38 MB CSV). Both live in the ignored
`work/retail/`. Only the script, its tests and this note are committed.

## Reproduce (one command)

```
.venv/bin/python scripts/make_retail_example.py <path/to/online_retail_II.xlsx>
```

It flattens the xlsx (standard library only), prepares the window, writes `work/retail/reconciliation.json`, builds the
workbook through the same `Api.inspect/build` path the app uses (template forced to `sales_growth`, the amount column
mapped by hand because `revenue_gbp` is not a known synonym) and compares the workbook's CSV copy with the
reconciliation. Output: `work/retail/out/<job>/sales_growth.twb`, `expected_kpis.json`. Exit code 1 if they disagree.

## Definitions

- **Window:** 2010-12-01 to 2011-11-30, twelve full months. The source's last month (Dec 2011) is partial, so it is out.
- **Gross sales:** quantity x unit price of sale lines (invoice without letter prefix, quantity > 0, price > 0, product
  stock code). **Credits:** cancellation lines (invoice prefix `C`, negative quantity). **Net sales = gross + credits**
  (credits are negative rows, dated when the cancellation was booked, not when the sale happened).
- **Orders** = distinct invoices with at least one sale line (credit rows carry no order id).
- **Currency:** sterling (GBP), as in the source. Whether prices include VAT is not stated by the source.

## Reconciliation (window, from `reconciliation.json`)

| | Lines | GBP |
|---|---:|---:|
| Source lines in window (sheet 2) | 516,384 | |
| Sale lines (gross sales) | 502,695 | 9,655,544.63 |
| Credit lines (cancellations) | 8,356 | -304,597.42 |
| **Net sales in the workbook** | 511,051 | **9,350,947.21** |
| Excluded: non-product stock codes (postage, fees, manual lines) | 2,901 | -36,867.29 |
| Excluded: price zero or negative | 2,432 | 0.00 |

Every window line is classified exactly once (a test and an assertion check it). Sheet 1 is not added: the two sheets
overlap on 2010-12-01 to 09 and the 22,202 distinct rows there are identical in both. Kept on purpose: 123,764 sale
and credit lines (GBP 1.40M) without a customer ID, because no metric here needs the customer; and 4,980 exact
duplicate lines (GBP 20,976), which may be real repeated scans, so they are reported, not removed.
The control total entered into the build is the preparation script's own figure, so the check proves the workbook copy
matches the preparation, not that the preparation matches an external ledger.

## What the dashboard shows (and what it cannot)

- **Who / decision:** sales leadership and merchandising, monthly: is net sales growing and which products carry it?
- **Observed:** net sales were GBP 9.35M over the twelve months. November 2011 was GBP 1.43M, +34.8% on October
  (GBP 1.06M), after a weak spring (April GBP 0.48M). The top 10 products make up only 8.2% of net sales across 3,785
  products, and 84.5% of net sales come from the United Kingdom.
- **Cannot conclude:** profitability (the source has no cost, so the margin formula returns NULL, never a zero; how Desktop shows that card is unchecked); category mix (no
  category in the source, so that chart has nothing to show; its Desktop appearance is unchecked); causes of the autumn rise (seasonality is plausible, but the window
  has one year, so a seasonal pattern cannot be told from growth); customer behaviour (customer IDs are missing on
  about a quarter of lines); anything about orders that were never invoiced.
- **Known display limit:** the sales_growth template prints a dollar glyph. The figures are pounds. The workbook's CSV
  column is named `revenue_usd` by the template. Read every "$" in this example as "GBP". A currency setting for the
  template is in the backlog (it changes the template, so its Desktop acceptance would have to be repeated).
