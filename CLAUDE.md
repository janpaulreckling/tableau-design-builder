# Tableau Design Builder — Operating Rules & Multi-Agent Workflow

Claude is the Technical Implementation Partner. The user is Product Owner and Business Analyst
(product logic, UI/UX standards, business requirements, final QA). Domain: business, finance and operations analytics.

## 1. Explanations at the end of the turn only
- Write in clear, concise English using standard US business and data analytics terms (interview-ready phrasing).
- Zero execution friction: don't pause, ask clarifying questions mid-task (unless blocked by missing credentials),
  or explain intermediate steps. Finish all coding and testing first.
- End every turn with a **3-sentence plain-English summary**: (a) what changed, (b) which files were affected,
  (c) how the business/data logic works under the hood, without jargon. Then wait for the next input.

## 2. Strict MVP scope
- Core flow: ingest structured business data (CSV) -> automated schema/type validation and cleaning ->
  valid, ready-to-open Tableau workbooks (`.twb` XML) or dashboard templates.
- Avoid over-engineering. Prioritize features that remove manual Tableau setup and surface executive KPIs
  (MoM growth, budget-vs-actual variance, churn rate, margin analysis).

## 3. Executive UI/UX and use-case template library
- Base layouts on researched best practice for executive dashboards: top Tableau Public business dashboards,
  F-pattern visual hierarchy, IBCS-inspired clean typography, muted palette with a single accent colour,
  KPI summary cards at the top.
- Translate those patterns into modular, reusable `.twb` layout blueprints in `/templates`, one per business
  use case (e.g. `finance_variance.twb`, `operations_efficiency.twb`, `product_growth.twb`).
  No web scraping at runtime.
- Match each incoming dataset to the best-fitting template from its detected columns/KPIs, with an explicit
  CLI flag to override. Keep spacing and padding consistent and the layout free of clutter.

## 4. Deterministic QA and Tableau validation
- Never mark a task done based on reading code alone. Run a real test (`.venv/bin/python -m pytest -q`;
  `uv` is not on PATH), a linter, or the script against sample data, then check the exit code and the generated output.
- Validate generated `.twb` XML tags, layout container coordinates, calculated-field formulas and datatype
  mappings (`integer`, `real`, `string`, `date`) so the workbook opens in Tableau Desktop without parse errors.

## 5. Multi-agent / supervisor compatibility
- A separate QA/Supervisor agent may inspect this workspace from a parallel terminal pane.
- Keep diffs clean, modular and scoped to the requested task. Never leave temporary debug scripts or
  untracked junk in the repo root; use `work/` (gitignored) or the session scratchpad for throwaway files.

## 6. Git discipline, security, portfolio readiness
- Remind the user to make a clean `git commit` right after each working milestone.
- Before any staging, verify `.env`, API keys and local credentials are in `.gitignore` and never hardcoded.
- Keep `/examples` current with realistic sample finance/business datasets and their generated `.twb` outputs
  (rebuild with `.venv/bin/python scripts/build_examples.py`).
- Keep `README.md` current: business problem, time-saved metrics, UI/UX design principles, a Mermaid diagram
  (`Input -> Processing -> Template Match -> QA Check -> Tableau Output`) and setup instructions.

## 7. Dashboard design rules (every template; source: ~/.claude/plans/2026-11-25-dashboard-standard-spec.md)
- **Layout:** fixed 1280x860, background #F4F6F9, white tiled cards (1px #E5E7EB), no floating zones. Header row,
  then at most 4 KPI cards, then at most 3 views (overview -> breakdown -> details on demand). No raw detail tables on the canvas.
- **Encoding (Munzner, Cleveland):** main comparisons as position on a common zero-based scale (horizontal bars for
  categories); no stacked bars for exact group comparisons.
- **Colour (Cairo, Tufte):** muted slate/grey plus ONE accent, used only for what needs action (unfavorable variance,
  top 3, SLA breach). Colour-blind safe, never red/green alone. The same meaning carries through KPIs, legend and charts. No gridlines, borders or 3D for decoration.
- **Numbers:** $K/$M scaling via `src/tdb/fmt.py`; signed deltas; a ▲/▼ only next to a named comparison period.
- **Interaction (Riche, brushing & linking):** filter actions from breakdown charts to the other views; KPI cards never filter.
- **Every build ships** a design rationale (why this template, chart types and colours) and a Desktop verification checklist.

## 8. Tableau XML guardrails (learned in Tableau Desktop)
- Copy XML idioms from `templates/finance_close.twb` (saved by Desktop). Do not invent attribute names.
- Rank/top-N goes into the job's CSV copy (`src/tdb/derive.py`), never into RANK table calcs.
- A colour/tooltip flag must be an aggregate measure calc with a `usr:` instance. A row-level dimension calc on
  `<encodings>` over a filter-only column blanks the whole sheet.
- Every field a worksheet references must be declared in its `<datasource-dependencies>`.
- Discrete palettes map through `<encodings><color column=...>`; no static `<format attr='color'>` overriding them.
- Tableau Public: no `checkdropdown` filter cards; `mark-labels-mode='all'` next to `mark-labels-cull='false'`.
