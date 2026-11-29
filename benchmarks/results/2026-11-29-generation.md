# Generation benchmark, 2026-11-29

Machine time only. Excludes human mapping and confirm time, Tableau Desktop launch and render, review, and template design. Cells are median / min / max in seconds. See `benchmarks/PROCEDURE.md`.

| Task | Rows x cols | CSV size | Load + validate + derive | Auto job (end to end) | App inspect | App build |
|---|---|---|---|---|---|---|
| finance_variance | 336 x 7 | 23,393 B | 0.004 / 0.004 / 0.004 | 0.091 / 0.090 / 0.091 | 0.421 / 0.415 / 0.426 | 0.163 / 0.161 / 0.201 |
| sales_pipeline | 859 x 10 | 101,668 B | 0.026 / 0.026 / 0.031 | 0.132 / 0.128 / 0.135 | 0.475 / 0.468 / 0.491 | 0.280 / 0.276 / 0.282 |
| saas_retention | 10806 x 5 | 508,408 B | 0.125 / 0.125 / 0.158 | 0.343 / 0.317 / 0.356 | 0.598 / 0.591 / 0.733 | 0.757 / 0.745 / 0.779 |

## Auto job steps (from status.json timings, median / min / max seconds)

- **finance_variance**: references 0.013 / 0.012 / 0.013; data 0.004 / 0.004 / 0.004; total 0.044 / 0.042 / 0.046
- **sales_pipeline**: references 0.013 / 0.013 / 0.013; data 0.026 / 0.026 / 0.028; total 0.086 / 0.085 / 0.088
- **saas_retention**: references 0.013 / 0.012 / 0.013; data 0.133 / 0.128 / 0.138; total 0.288 / 0.270 / 0.300

N = 5 timed repeats after 1 discarded warm-up per stage.

## Environment

- Python 3.12.16
- macOS 26.6.2
- CPU Apple M5
- Git commit 057c9c6 (dirty)
- Timestamp 2026-11-29T15:15:12
