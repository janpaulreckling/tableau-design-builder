# Timing procedure: generation benchmark

Measures what the machine does, nothing else. No manual completion time is assumed anywhere.

## Run

```
.venv/bin/python scripts/benchmark.py            # N=5 timed repeats + 1 discarded warm-up per stage
.venv/bin/python scripts/benchmark.py --repeats 10
```

Writes `benchmarks/results/<date>-generation.json` and `.md` (median, min, max per stage, row/column counts, file
size, Python, macOS, CPU, git commit and dirty flag, timestamp). Job folders the run creates in `work/jobs/` (and
`work/app/`) are deleted afterwards. Sample inputs are the synthetic examples (`finance_variance`, `sales_pipeline`,
`saas_retention`), so the file sizes are small; real exports will be slower.

## Timing boundaries (`time.perf_counter`)

| Stage | Includes | Excludes |
|---|---|---|
| Load + validate + derive (`tdb.data.load`) | CSV read, contract/role validation, control-total checks, metric derivation | template match, workbook write |
| Auto job (`jobs.submit(..., mode="auto", foreground=True, template=...)`) | reference load, data load, template match, derived CSV, workbook copy, headless XML validation, previews; `status.json` `timings` give per-step values | human mapping and confirm, Tableau Desktop launch and render |
| App inspect (`Api().inspect`) | header read, trying every template contract, role proposal | the user reviewing the proposal |
| App build (`Api().build`) | type checks, template match, renamed data copy, workbook write and validation | folder picking, typing audience/decision, opening the workbook |

The app build form answers the two questions the samples document (`duplicate_policy: last_row` for the pipeline
sample, which re-exports one ID oldest first; `snapshot_complete: true` for the MRR sample); the analyst's clicks are
not timed. If `build` still asks for a choice, the cell reads "skipped: needs user choice" with the message.

Not measured by any stage: human mapping/confirm time, Tableau Desktop launch and render time, review time, and the
one-time effort of designing each template.

## Manual baseline study (template; to be filled in by a person)

All fields are intentionally empty. Status of every number below: **not measured**.

- Participant (role, Tableau experience): ____ 
- Date, Tableau version: ____
- Timed by (stopwatch / screen recording): ____
- Same CSV inputs as the benchmark; target: the same dashboard (KPIs, three views, filters).

| Task | Import / mapping | Correction (types, nulls, fixes) | Building views in Tableau | Review / QA | Total | Status |
|---|---|---|---|---|---|---|
| finance_variance | | | | | | not measured |
| sales_pipeline | | | | | | not measured |
| saas_retention | | | | | | not measured |

Stopwatch boundaries: **Import/mapping** starts when the CSV is handed over and ends when every field is connected in
Tableau. **Correction** covers fixing data types and bad values until the data is usable. **Building views** starts at the
first worksheet and ends when the dashboard is laid out. **Review** ends when the person signs off. Record breaks
separately and exclude them. Report each participant individually (median across at least 3 people if possible), never
one estimate.
