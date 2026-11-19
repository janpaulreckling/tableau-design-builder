# Tableau Design Builder

A local tool that turns a dashboard brief plus verified data into **three structurally
different dashboard designs**, previews them as HTML, recommends one, and writes a Tableau
handoff for the design you pick. It makes the structural decision (what question leads,
which view dominates, how drill-down works) *before* anyone touches the workbook, so the
builder stops nudging the same layout.

Demo: the November close of the sibling project `~/vibecode/cash-reconciliation-engine`
(58 payments, $210,423.98).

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
| Handoff | Copies the owned template to a separate working copy; tests hash the original before and after. Writes the sheet mapping (reuse or new), chart types, zone geometry and moves, dashboard actions, dropped interactions, preserved calculations, and a runtime checklist. Automatic .twb rewriting is not attempted. Tableau rendering stays **UNVERIFIED** until `mark-verified`, and nothing is published. |
| Background | `tdb run` starts a detached headless worker (its own session, no TTY, stdin closed) and returns immediately. The worker never calls `open`, osascript or Tableau. When it finishes, it sends a short `cmux notify` if cmux is installed. |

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
- No `.twb` is generated. Tableau runtime behaviour is checked only by a person, using the
  handoff checklist.
- The reference library stores notes, not images. Seed entries record exactly what was
  inspected; several chapter texts were unreachable (see `inspection_note`).
