# Generation benchmark, 2026-11-29

Machine time only. Excludes human mapping and confirm time, Tableau Desktop launch and render, review, and template design. Cells are median / min / max in seconds. See `benchmarks/PROCEDURE.md`.

| Task | Rows x cols | CSV size | Load + validate + derive | Auto job (end to end) | App inspect | App build |
|---|---|---|---|---|---|---|
| finance_variance | 336 x 7 | 23,393 B | 0.004 / 0.003 / 0.004 | 0.073 / 0.071 / 0.075 | 0.430 / 0.405 / 0.440 | 0.129 / 0.128 / 0.133 |
| sales_pipeline | 859 x 10 | 101,668 B | 0.023 / 0.023 / 0.025 | 0.115 / 0.107 / 0.126 | 0.480 / 0.471 / 0.556 | 0.193 / 0.191 / 0.205 |
| saas_retention | 10806 x 5 | 508,408 B | 0.121 / 0.120 / 0.132 | 0.293 / 0.288 / 0.323 | 0.574 / 0.572 / 0.644 | 0.503 / 0.479 / 0.523 |

## Auto job steps (from status.json timings, median / min / max seconds)

- **finance_variance**: references 0.013 / 0.013 / 0.016; data 0.003 / 0.003 / 0.004; total 0.043 / 0.043 / 0.046
- **sales_pipeline**: references 0.013 / 0.013 / 0.014; data 0.024 / 0.023 / 0.025; total 0.079 / 0.076 / 0.081
- **saas_retention**: references 0.013 / 0.013 / 0.014; data 0.120 / 0.119 / 0.132; total 0.254 / 0.252 / 0.280

N = 5 timed repeats after 1 discarded warm-up per stage.

## Environment

- Python 3.12.16
- macOS 26.6.2
- CPU Apple M5
- Git commit de01450 (dirty)
- Timestamp 2026-11-29T12:50:42
