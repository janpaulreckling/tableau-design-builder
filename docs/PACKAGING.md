# Packaging check (macOS app)

`scripts/build_app.py` bundles the app with PyInstaller into `dist/Tableau Design Builder.app`. The unit tests run
against the source checkout, so they cannot catch a bundle that is missing a module, codec or data file (the
`unknown encoding: utf-8-sig` report was that kind of bug). The packaging check runs the **bundled** runtime.

## Run it

```bash
.venv/bin/python scripts/smoke_app.py               # build the app, then smoke the bundle
.venv/bin/python scripts/smoke_app.py --skip-build  # smoke the existing dist/ bundle
```

Exit code 0 means every case passed. The JSON report is copied to `work/smoke/smoke-report.json`
(`--report PATH` to change it, `--keep` to keep the temp inputs and outputs). CI runs the same script in the
`macos-app` job (`macos-14`) and uploads the report as the `macos-app-smoke-report` artifact. GitHub does not provide
that runner for private repositories, so the job is skipped there and runs once the repository is public.

## How it works

- The bundle's launcher dispatches to `tdb.app.smoke` when its arguments contain `--smoke`; without it the app
  opens its window as before.
- `scripts/smoke_app.py` copies `tests/fixtures/smoke/` to a temp folder whose path contains spaces and runs
  `Contents/MacOS/Tableau Design Builder --smoke --require-frozen ...` with a minimal environment (no
  `PYTHONPATH`, no virtualenv, cwd outside the repo).
- For each case in `tests/fixtures/smoke/cases.json` the smoke calls the app's own `Api.inspect`, then `Api.build`
  with the roles inspect proposed and the expected template, into an output folder with spaces in its name.
- `tests/test_app_smoke.py` runs the same module from source on every `pytest` run, so it keeps working
  between app builds.

## What it verifies

| Check | Meaning |
| --- | --- |
| `frozen`, `meipass`, `tdb_file` | The run happened inside the PyInstaller bundle and imported `tdb` from it, not from the repo |
| `inspect_ok`, `inspect_template` | The CSV is read (BOM, Unicode) and matched to the expected template |
| `build_ok`, `build_template`, `build_validation` | The full build pipeline runs on bundled templates and contracts |
| `workbook_exists`, `data_csv_exists` | The `.twb` from `result["workbook"]` exists, and so does the CSV its `textscan` connection points at |
| `twb_validate` | `tdb.twb_validate.validate` passes against that CSV folder |
| `data_csv_parses`, `amounts_plain` | The data CSV has rows, and `$1,234.50` / `(150.00)` were cleaned to plain numbers |
| `unicode_preserved` | Non-ASCII names (`Café Müller GmbH`, `Zoë Ångström`) survive into the data CSV |

Fixtures: `sales orders bom.csv` (UTF-8 with BOM, `sales_growth`), `budget actuals unicode.csv`
(`finance_variance`, a `(150.00)` credit), `pipeline opps.csv` (`sales_pipeline`, unique IDs, probability
as 0-100 or blank). All synthetic.

## What it does not verify

- **The window.** The smoke is headless: pywebview, the WebKit view, the HTML UI, drag-and-drop and the native
  file dialogs are not exercised. Open the app once by hand after packaging changes.
- **Tableau rendering.** `twb_validate` checks the XML statically; opening the workbook still needs Tableau Desktop.
- **Signing and Gatekeeper.** The build is ad-hoc signed (`codesign -dv` shows `Signature=adhoc`). That runs on
  the machine that built it; a copy downloaded on another Mac is quarantined and Gatekeeper blocks it. Distribution
  needs a Developer ID Application certificate, `codesign --deep --options runtime --timestamp`, notarization
  (`xcrun notarytool submit --wait`) and `xcrun stapler staple`. None of that is automated here.
- **Other architectures.** The bundle is built for the build machine's architecture (arm64 on `macos-14`); there
  is no universal2 or Intel build.
- **Windows.** `build_app.py` can target Windows, but this check runs only on macOS.
- **Work folder inside the bundle (fixed).** `src/tdb/paths.py` takes `ROOT` from the file location, so a frozen app
  would write `work/` into `Contents/` of the `.app`. `prepare_frozen_env()` in `src/tdb/app/window.py` now sets
  `TDB_WORK` to `~/Library/Application Support/Tableau Design Builder/work` before `tdb.paths` is imported.
  `tests/test_frozen_env.py` covers it.
