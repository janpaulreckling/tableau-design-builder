# Tableau Design Builder

A local tool that turns a dashboard brief plus verified data into **three structurally
different dashboard designs**, previews them as HTML, recommends one, and writes a Tableau
handoff for the design you pick. It makes the structural decision (what question leads,
which view dominates, how drill-down works) *before* anyone touches the workbook, so the
builder stops nudging the same layout.

Demo: the November close of the sibling project `~/vibecode/cash-reconciliation-engine`
(58 payments, $210,423.98).

**See input vs. output without installing anything:** [`examples/`](examples/README.md) holds the brief,
the CSVs, the three HTML previews and the generated `.twb` from one real run.

## Time saved

Benchmark: the analyst review dashboard in [`examples/cash_close_review`](examples/README.md)
(Design A: KPI strip, review queue, exceptions by reason, cash aging, 2 filter actions and a detail tooltip).

| | By hand in Tableau | With this tool |
|---|---|---|
| Build the dashboard | **~3 hours** (practitioner estimate) | **< 1 second** (measured: 0.08–0.16 s wall-clock over 3 runs) |
| What that time covers | Sketch layout options, place and size every zone, write the severity sort, scope filter actions, tie the totals back to the close report | All of it: 3 design options, recommendation, layout rebuilt in a copy of the template, metrics reconciled to the cent |
| Still manual | — | Open the workbook in Tableau and check it (`tdb inspect-tableau`, then `tdb mark-verified`) |

The tool removes the setup work, not the review: rendering is marked UNVERIFIED until a person has
opened the workbook. Views with no matching sheet in the template, such as three of five in
Design B, are listed in `handoff.md` as new sheets to build by hand. That remaining work is not
counted above.

## Architecture

```mermaid
flowchart LR
    subgraph IN["1 · Input"]
        direction TB
        B["Dashboard brief<br/>briefs/*.yaml"]
        D["CSV export<br/>cash items + close totals"]
        C["Data contract<br/>datasets/*.yaml"]
        T["Owned Tableau template<br/>close.twb"]
    end

    subgraph PROC["2 · Processing"]
        direction TB
        P1["Read the brief<br/>audience + capability check"]
        P2["Load data, derive KPIs<br/>from the item rows"]
        P3["Generate 3 designs<br/>A queue · B status · C diagnostics"]
        P4["Recommend one<br/>or the user picks"]
        P1 --> P2 --> P3 --> P4
    end

    subgraph QA["3 · QA Check"]
        direction TB
        Q1["KPIs reconcile to<br/>control totals, to the cent"]
        Q2["Every chart total ties<br/>across all previews"]
        Q3["Designs structurally distinct<br/>no recoloured clones"]
        Q4["Headless .twb checks<br/>XML, zones, overlaps, bounds"]
        Q1 --> Q2 --> Q3 --> Q4
    end

    subgraph OUT["4 · Tableau Output"]
        direction TB
        O1["compare.html<br/>+ 3 HTML previews"]
        O2["Working copy .twb<br/>dashboard layout rebuilt"]
        O3["handoff.md<br/>sheet map, actions, checklist"]
        O1 --> O2 --> O3
    end

    IN --> PROC --> QA -->|pass| OUT
    QA -.->|reconciliation or<br/>distinctness fails| X["Job stops<br/>no output written"]
```

A failed reconciliation or distinctness check stops the job before any preview is written. The
headless `.twb` checks are reported as PASSED or FAILED at the top of `handoff.md`. If the real export is missing,
the run falls back to a synthetic fixture and every page is labelled **DEMO FIXTURE**.

## Quickstart

```bash
uv sync
uv run tdb run briefs/cash_recon_review_analyst.yaml          # background job, prints a job id
uv run tdb status <job>                                        # state, timings, cache hits, recommendation
uv run tdb open <job>                                          # opens compare.html (only when you ask)
uv run tdb choose <job>                                        # numbered prompt, recommendation first
uv run tdb choose <job> B                                      # or pick directly -> Tableau handoff
uv run tdb inspect-tableau <job>                               # EXPLICIT: open the working copy in Tableau
uv run tdb mark-verified <job> --notes "checked zones + actions"
uv run tdb run briefs/cash_recon_executive.yaml --mode auto    # auto: pick the best fit, build handoff
uv run tdb cancel <job> ; uv run tdb log <job> ; uv run tdb jobs
uv run tdb ref list | add --url URL --meta notes.yaml | add --screenshot x.png | add --workbook mine.twb
```

Everything a job produces is in `work/jobs/<id>/`: `compare.html`, `preview_A|B|C.html`,
`analysis.json`, `designs.json`, `verification.json` and `job.log`. After you choose a
design, it also holds `tableau/handoff.md|json` and a working copy of the template.

## How it works

| Stage | What happens |
|---|---|
| References | `library/references.yaml` holds annotated, attributable examples. Each records source, creator, audience, decision, focal point, layout, charts, colour semantics, interaction, why it is useful, where it fits poorly, reuse terms, and whether it was actually inspected. Processed notes are cached in `work/cache/references/`, keyed by the entry's content, its file bytes and the extractor version. For each design, the best-matching inspected references are retrieved with the reasons they were chosen. |
| Data | `datasets/cash_recon.yaml` is the data contract: it maps roles to columns and defines the metrics. Data is read in place, never copied or uploaded. Metrics are recomputed from the item rows and reconciled to the pipeline summary to the cent; anything that cannot be re-derived is labelled *source-reported*. If the export is missing, a synthetic fixture is used and every page says **DEMO FIXTURE**. |
| Brief | The audience profile (operator, executive or diagnostic) comes from keyword cues, and the cues are shown. Each requested capability is checked against the data. Requests the data cannot support are flagged, and the matching interactions are dropped rather than faked. Examples: *trend vs prior month* with only one period, or *drill to ERP invoice* without an invoice ID. |
| Designs | A *Review queue first*, B *Close status brief*, C *Matching diagnostics*. A design is pure structure: question, reading order, dominant view, drill model, and zones in px on the template's 1200x820 canvas. A gate requires every pair to differ in question or reading order, **and** in dominant view, **and** in drill model. A structural fingerprint that excludes colour rejects recoloured clones. |
| Previews | Self-contained HTML (inline CSS/SVG/JS, no external requests). Every number carries `data-metric`. The job fails if a metric differs across previews or a chart total does not tie to its metric. |
| Handoff | Copies the owned template to a separate working copy; tests hash the original before and after. Rebuilds the chosen design's dashboard layout in that copy (see below) and writes the sheet mapping (reuse or new), chart types, zone geometry and moves, dashboard actions, dropped interactions, preserved calculations, and a runtime checklist. Tableau rendering stays **UNVERIFIED** until `mark-verified`, and nothing is published. |
| Background | `tdb run` starts a detached headless worker (its own session, no TTY, stdin closed) and returns immediately. The worker never calls `open`, osascript or Tableau. When it finishes, it sends a short `cmux notify` if cmux is installed. |

## Layout build into the working copy (`src/tdb/twb_build.py`)

The builder edits only these parts of the copy. Every other byte stays identical to the
template.

1. **Dashboard zones.** Each design view is placed on an existing sheet: the design's
   preferred sheet first, then its `sheet_candidates`. The px geometry is converted to
   Tableau's 1/100000 units. A hidden pop-up panel is promoted as a whole, with its
   header, and a two-line fixed header gets 64 px. Unused zones, floating objects and
   their viewpoints are removed; the sheets themselves stay in the workbook.
2. **Row scope.** A view with `row_scope="review"` gets the same status `union` filter
   as the template's exception sheet. Its title is renamed so it stays truthful.
3. **Sort.** `sort_by="severity_then_age"` adds one calculated field, *Severity*
   (`CASE [severity] … "1 critical" … END`). Every row level is sorted by
   `MAX(age_days)` desc, so the group holding the oldest item comes first. The verified
   `Calc_age` (MIN) is left untouched.
4. **Filter actions.** "All fields" filter actions are narrowed to the source chart's own
   dimension, using the `<link expression='tsl:…'>` form the template already uses.
5. **Data path.** A relative text-file `directory` is made absolute, so the copy finds its
   CSVs.

Headless checks after the build cover well-formed XML, unique zone ids, zones that
reference real sheets, no hidden zones, in-bounds geometry and no overlaps. Views without
a matching sheet are listed as "needs a NEW sheet" in the handoff.

### What Tableau showed (Design A, Tableau Desktop 2026.2, 2026-11-19)

Checked on window screenshots of the opened copy:
- Layout, data, sort order and numbers match the HTML preview (14 payments, $35,165.25).
- Clicking a reason bar filters the queue, headline and aging.
- Clearing the selection restores the start state. This only held after fix 4: with
  "all fields", Tableau also passed `status`, which replaced the target sheets' own
  status filter, and clearing then showed all 58 payments.
- Lessons kept in code: `fit-width` on a text table inside a dashboard rendered a short
  scrolling viewport, so table views keep `entire-view` (filtered rows stretch, which is
  cosmetic). A 120 px context strip was too cramped for the waterfall; it is now 180 px.

## Verification

Run `uv run python scripts/verify_mvp.py`. It clears the cache, runs the real CLI as
background jobs, and checks focus with read-only probes (`lsappinfo front`, `cmux identify`,
`pgrep`). The report goes to `work/verification/`.

`uv run pytest` covers:
- distinctness and recolour rejection
- cross-preview reconciliation and summary-mismatch detection
- the recommendation for each audience, and flagged requests
- cache reuse and fixture labelling
- cancel, detached completion, and template immutability

## Limits

- Brief understanding is a keyword lexicon: deterministic and explainable, but not language
  understanding. A brief with no matching cues falls back to the operator profile.
- The three designs are templates parameterised by data roles. A new domain needs its own
  roles and its own design set.
- The layout build reuses existing sheets only; it never creates worksheets. It is tuned
  to one template family (text-file connection `federated.cash`, a status column).
- Tableau runtime behaviour is checked by opening the copy (`tdb inspect-tableau`), never
  in the background. Headless checks cannot prove rendering.
- The reference library stores notes, not images. Seed entries record exactly what was
  inspected; several chapter texts were unreachable (see `inspection_note`).
