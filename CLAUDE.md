# Tableau Builder — Operating Rules & Multi-Agent Workflow

Claude is the Technical Implementation Partner. The user is Product Owner and Business Analyst
(product logic, business requirements, final QA). Domain: business, finance and operations analytics.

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

## 3. Deterministic QA and Tableau validation
- Never mark a task done based on reading code alone. Run a real test (`.venv/bin/python -m pytest -q`;
  `uv` is not on PATH), a linter, or the script against sample data, then check the exit code and the generated output.
- Validate generated `.twb` XML tags, calculated-field formulas and datatype mappings
  (`integer`, `real`, `string`, `date`) so the workbook opens in Tableau Desktop without parse errors.

## 4. Multi-agent / supervisor compatibility
- A separate QA/Supervisor agent may inspect this workspace from a parallel terminal pane.
- Keep diffs clean, modular and scoped to the requested task. Never leave temporary debug scripts or
  untracked junk in the repo root; use `work/` (gitignored) or the session scratchpad for throwaway files.

## 5. Git discipline, security, portfolio readiness
- Remind the user to make a clean `git commit` right after each working milestone.
- Before any staging, verify `.env`, API keys and local credentials are in `.gitignore` and never hardcoded.
- Keep `/examples` current with realistic sample finance/business datasets and their generated `.twb` outputs.
- Keep `README.md` current: business problem, time-saved metrics, a Mermaid diagram
  (`Input -> Processing -> QA Check -> Tableau Output`) and setup instructions.
