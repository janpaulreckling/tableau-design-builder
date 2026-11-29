"use strict";

// Dev-only: opening index.html straight from disk in a browser installs a fake backend.
// Inside the app the page is served over http(s), so the mock is never loaded.
if (!window.pywebview && window.location.protocol === "file:") {
  const s = document.createElement("script");
  s.src = "dev_mock.js";
  s.onload = () => init();
  document.head.appendChild(s);
} else {
  document.addEventListener("DOMContentLoaded", () => init());
}

const $ = (id) => document.getElementById(id);
const api = () => window.pywebview.api;

const state = { csvPath: null, info: null, confirmed: new Set(), chosen: {}, busy: false, result: null,
  assessed: false, answers: {} };
let started = false;

function init() {
  if (started) return;
  started = true;
  $("dropzone").addEventListener("click", pickCsv);
  $("btn-other-file").addEventListener("click", () => show("drop"));
  $("btn-back").addEventListener("click", () => show("drop"));
  $("btn-folder").addEventListener("click", pickFolder);
  $("form").addEventListener("submit", (e) => { e.preventDefault(); build(); });
  for (const id of ["audience", "decision", "control", "outdir"]) $(id).addEventListener("input", updateBuildEnabled);
  for (const id of ["control", "outdir", "asof"]) $(id).addEventListener("input", invalidateAssess);
  $("btn-open").addEventListener("click", () => openIn("open_in_tableau", state.result && state.result.workbook));
  $("btn-reveal").addEventListener("click", () => openIn("reveal", state.result && state.result.workbook));
  $("btn-again").addEventListener("click", reset);

  // Browser-side drag styling. The full path of a dropped file is delivered by window.py -> tdbDropped.
  const dz = $("dropzone");
  for (const ev of ["dragenter", "dragover"]) dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("over"); });
  for (const ev of ["dragleave", "drop"]) dz.addEventListener(ev, () => dz.classList.remove("over"));
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());
  show("drop");
}

function whenApiReady(fn) {
  if (window.pywebview && window.pywebview.api) return fn();
  window.addEventListener("pywebviewready", () => fn(), { once: true });
}

// Called by window.py with the full path of a dropped file (or null when the path is unavailable).
window.tdbDropped = function (path) {
  dz_clear();
  if (state.busy) return;
  if (!path) return fail("drop-error", "Could not read the dropped file's location. Use “press to choose a file” instead.");
  if (!/\.csv$/i.test(path)) return fail("drop-error", "That is not a CSV file. Please drop a .csv export.");
  whenApiReady(() => loadCsv(path));
};
function dz_clear() { $("dropzone").classList.remove("over"); }

function show(name) {
  for (const n of ["drop", "confirm", "result"]) $("screen-" + n).hidden = n !== name;
  const idx = { drop: 1, confirm: 2, result: 3 }[name];
  for (let i = 1; i <= 3; i++) {
    const li = $("step-" + i);
    if (i === idx) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
  }
  const h = $({ drop: "h-drop", confirm: "h-confirm", result: "h-result" }[name]);
  h.focus();
  window.scrollTo(0, 0);
}

function fail(id, msg) {
  const el = $(id);
  el.textContent = msg;
  el.hidden = false;
}
function clearMsg(id) { $(id).hidden = true; $(id).textContent = ""; }
function announce(msg) { $("live").textContent = msg; }

function setBusy(on) {
  state.busy = on;
  $("btn-build").disabled = on || !buildReady();
  $("build-status").hidden = !on;
  $("btn-build").setAttribute("aria-busy", on ? "true" : "false");
  for (const id of ["btn-back", "btn-folder", "audience", "decision", "control", "outdir"]) $(id).disabled = on;
  for (const sel of document.querySelectorAll("#roles select, #roles button")) sel.disabled = on;
}

// ---- Screen 1 ----
async function pickCsv() {
  if (state.busy) return;
  clearMsg("drop-error");
  const r = await api().pick_csv();
  if (!r.ok) {
    if (r.error !== "cancelled") fail("drop-error", r.error);
    return;
  }
  await loadCsv(r.path);
}

async function loadCsv(path) {
  clearMsg("drop-error");
  $("drop-busy").hidden = false;
  state.busy = true;
  let r;
  try { r = await api().inspect(path); } finally { $("drop-busy").hidden = true; state.busy = false; }
  if (!r.ok) return fail("drop-error", r.error);
  state.csvPath = path;
  state.info = r;
  renderConfirm();
  show("confirm");
}

// ---- Screen 2 ----
function baseName(p) { return p.split(/[\\/]/).pop(); }

function renderConfirm() {
  const info = state.info;
  $("file-line").textContent = `${baseName(state.csvPath)} · ${info.rows.toLocaleString()} rows · ${info.columns.length} columns`;
  clearMsg("build-error");
  const fits = !!info.template;
  $("template-card").hidden = !fits;
  $("nofit-card").hidden = fits;
  $("confirm-body").hidden = !fits;
  if (!fits) {
    $("nofit-reason").textContent = info.no_fit_reason || "None of the available templates matches the columns in this file.";
    return;
  }
  const t = info.template;
  $("tpl-name").textContent = t.name;
  $("tpl-usecase").textContent = t.use_case ? `· ${t.use_case}` : "";
  $("tpl-dashboard").textContent = t.dashboard || "";
  fillList("tpl-reasons", t.reasons);
  fillList("tpl-warnings", t.warnings);
  $("tpl-warnings-wrap").hidden = !(t.warnings && t.warnings.length);

  state.confirmed = new Set();
  state.chosen = {};
  const ul = $("roles");
  ul.textContent = "";
  for (const role of info.roles) ul.appendChild(roleRow(role));

  $("audience").value = "";
  $("decision").value = "";
  $("control").value = "";
  clearMsg("control-error");
  if (info.control_hint) $("control-hint").textContent = info.control_hint;
  $("outdir").value = info.default_out_dir || "";
  setBusy(false);
  updateBuildEnabled();
}

function fillList(id, items) {
  const ul = $(id);
  ul.textContent = "";
  for (const it of items || []) {
    const li = document.createElement("li");
    li.textContent = it;
    ul.appendChild(li);
  }
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function roleRow(role) {
  const li = el("li", "role");
  const left = el("div");
  const label = el("div", "role-label", role.label);
  label.appendChild(el("span", "role-req", role.required ? " · required" : " · optional"));
  const stateEl = el("div", "role-state");
  left.append(label, stateEl);
  const right = el("div");
  li.append(left, right);

  state.chosen[role.role] = role.column || "";
  if (role.confidence === "exact" && role.column) {
    state.confirmed.add(role.role);
    stateEl.textContent = "Confirmed";
    const c = el("div", "role-confirmed");
    c.append(el("span", "check", "✓"), document.createTextNode(role.column));
    right.appendChild(c);
    return li;
  }

  const id = "sel-" + role.role;
  const sel = el("select");
  sel.id = id;
  sel.setAttribute("aria-label", `${role.label}: column`);
  const options = role.candidates && role.candidates.length ? role.candidates : state.info.columns;
  const blank = el("option", "", role.required ? "Choose a column…" : "None (skip)");
  blank.value = "";
  sel.appendChild(blank);
  for (const c of options) {
    const o = el("option", "", c);
    o.value = c;
    sel.appendChild(o);
  }
  sel.value = role.column && options.includes(role.column) ? role.column : "";
  state.chosen[role.role] = sel.value;

  const confirmBtn = el("button", "secondary", "Confirm");
  confirmBtn.type = "button";
  const refresh = () => {
    const chosen = state.chosen[role.role];
    const ok = state.confirmed.has(role.role);
    sel.setAttribute("aria-invalid", role.required && !chosen ? "true" : "false");
    if (!chosen) {
      stateEl.className = role.required ? "role-state action" : "role-state";
      stateEl.textContent = role.required ? "Missing: choose the matching column" : "Not mapped (optional)";
      confirmBtn.hidden = true;
    } else if (ok) {
      stateEl.className = "role-state";
      stateEl.textContent = "Confirmed";
      confirmBtn.hidden = true;
    } else {
      stateEl.className = role.required ? "role-state action" : "role-state";
      stateEl.textContent = "Needs your confirmation";
      confirmBtn.hidden = false;
    }
    updateBuildEnabled();
  };
  sel.addEventListener("change", () => {
    invalidateAssess();
    state.chosen[role.role] = sel.value;
    if (sel.value) state.confirmed.add(role.role); else state.confirmed.delete(role.role);
    refresh();
  });
  confirmBtn.addEventListener("click", () => { state.confirmed.add(role.role); refresh(); sel.focus(); });
  right.append(sel, confirmBtn);
  li.refresh = refresh;
  refresh();
  return li;
}

function missingRequired() {
  return (state.info ? state.info.roles : []).filter(
    (r) => r.required && !(state.chosen[r.role] && state.confirmed.has(r.role))
  );
}

function parseControl() {
  const raw = $("control").value.trim();
  if (!raw) return { value: null };
  const n = Number(raw.replace(/[,\s$]/g, ""));
  if (!Number.isFinite(n)) return { error: "Enter the control total as a number, for example 1250000.00." };
  return { value: n };
}

function buildReady() {
  if (!state.info || !state.info.template) return false;
  return !missingRequired().length && $("audience").value.trim() !== "" && $("decision").value.trim() !== "" &&
    $("outdir").value.trim() !== "" && !parseControl().error;
}

function updateBuildEnabled() {
  const c = parseControl();
  if (c.error) { fail("control-error", c.error); $("control").setAttribute("aria-invalid", "true"); }
  else { clearMsg("control-error"); $("control").setAttribute("aria-invalid", "false"); }
  const ready = buildReady();
  $("btn-build").disabled = state.busy || !ready;
  const why = [];
  const miss = missingRequired();
  if (miss.length) why.push("Confirm required columns: " + miss.map((r) => r.label).join(", "));
  if (!$("audience").value.trim()) why.push("enter an audience");
  if (!$("decision").value.trim()) why.push("enter the decision");
  $("build-why").textContent = ready ? "" : why.join("; ").replace(/^./, (m) => m.toUpperCase()) + ".";
}

async function pickFolder() {
  const r = await api().pick_folder();
  if (r.ok) { $("outdir").value = r.path; updateBuildEnabled(); }
  else if (r.error !== "cancelled") fail("build-error", r.error);
}

function chosenRoles() {
  const roles = {};
  for (const r of state.info.roles) {
    if (state.chosen[r.role] && state.confirmed.has(r.role)) roles[r.role] = state.chosen[r.role];
  }
  return roles;
}

function collectForm() {
  const form = {
    audience: $("audience").value.trim(),
    decision: $("decision").value.trim(),
    control_total: parseControl().value,
    out_dir: $("outdir").value.trim(),
    template: state.info.template ? state.info.template.name : null,
  };
  const asof = $("asof").value.trim();
  if (asof) form.as_of = asof;
  for (const [k, v] of Object.entries(state.answers || {})) form[k] = v;
  return form;
}

// Any change to the mapping or the form means the assumptions must be shown again before a build.
function invalidateAssess() {
  state.assessed = false;
  $("btn-build").textContent = "Build workbook";
}

function renderAssess(a) {
  const card = $("assess-card");
  card.hidden = false;
  const rep = a.reporting || {};
  $("assess-date").textContent = rep.date ? `Reporting date: ${rep.date} (${rep.source})` : "Reporting date: not found in the file.";
  $("asof-field").hidden = !rep.overridable;
  fillList("assess-assumptions", (a.assumptions || []).length ? a.assumptions : ["None beyond the template's stated rules."]);
  const box = $("assess-choices");
  box.textContent = "";
  for (const c of a.choices || []) {
    const fs = el("fieldset", "field");
    fs.append(el("legend", "", c.label));
    if (c.detail) fs.append(el("p", "hint", c.detail));
    for (const o of c.options) {
      const lab = el("label", "radio");
      const inp = document.createElement("input");
      inp.type = "radio"; inp.name = "choice-" + c.key; inp.value = o.value;
      inp.checked = (state.answers || {})[c.key] === o.value;
      inp.addEventListener("change", () => { state.answers[c.key] = o.value; invalidateAssess(); });
      lab.append(inp, document.createTextNode(" " + o.label));
      fs.append(lab);
    }
    box.append(fs);
  }
}

async function build() {
  if (state.busy || !buildReady()) return;
  clearMsg("build-error");
  state.answers = state.answers || {};
  const roles = chosenRoles();
  const form = collectForm();
  if (!state.assessed) {
    setBusy(true);
    announce("Checking the data before the build.");
    let a;
    try { a = await api().assess(state.csvPath, roles, form); } finally { setBusy(false); }
    if (a.ok === false) return fail("build-error", a.error);
    renderAssess(a);
    const open = (a.choices || []).filter((c) => !(c.key in state.answers));
    if (open.length) return fail("build-error", "Answer the question(s) under Before you build, then build.");
    state.assessed = true;
    $("btn-build").textContent = "Confirm and build";
    announce("Review the reporting date and assumptions, then confirm.");
    return;
  }
  setBusy(true);
  announce("Building and validating the workbook.");
  let r;
  try { r = await api().build(state.csvPath, roles, form); } finally { setBusy(false); }
  if (r.ok === false) return fail("build-error", r.error);
  state.result = r;
  renderResult(r);
  show("result");
}

// ---- Screen 3 ----
const STATE_TEXT = { passed: "Passed", passed_with_warnings: "Passed with warnings", failed: "Failed",
  not_run: "Not run", verified: "Verified for this template revision", stale: "Stale (template changed since)",
  not_verified: "Not verified" };

function renderResult(r) {
  $("result-path").textContent = `${r.template} · saved in a new folder: ${r.out_dir}`;
  clearMsg("result-error");
  const rep = r.reporting || {};
  $("result-asof").textContent = rep.date ? `Reporting date ${rep.date} (${rep.source})` : "";
  $("result-action").hidden = !r.action_summary;
  $("result-action").textContent = r.action_summary ? `Needs action: ${r.action_summary}` : "";
  const sl = $("status-list");
  sl.textContent = "";
  for (const s of Object.values(r.status || {})) {
    const li = el("li");
    li.append(el("strong", "", `${s.label}${s.what ? " (" + s.what + ")" : ""}: ${STATE_TEXT[s.state] || s.state}. `),
      document.createTextNode(s.detail || ""));
    if (s.state === "failed") { li.style.borderLeft = "3px solid var(--accent)"; li.style.paddingLeft = "8px"; }
    sl.appendChild(li);
  }
  $("assumptions-card").hidden = !(r.assumptions && r.assumptions.length);
  fillList("result-assumptions", r.assumptions || []);

  const v = r.validation;
  $("validation-summary").textContent = (v.ok ? "Passed. " : "Failed. ") + v.summary;
  $("validation-summary").className = "status-line" + (v.ok ? "" : " alert");
  const checks = $("validation-checks");
  checks.textContent = "";
  for (const [name, res] of Object.entries(v.checks || {})) {
    const li = el("li");
    if (res === true) li.textContent = `✓ ${name}`;
    else { li.textContent = `Needs attention: ${name}: ${[].concat(res).join("; ")}`; li.style.borderLeft = "3px solid var(--accent)"; li.style.paddingLeft = "8px"; li.style.listStyle = "none"; }
    checks.appendChild(li);
  }

  const rec = r.reconciliation;
  const label = { verified: "Verified: the dashboard total ties to your control total.",
    not_reconciled: "Not reconciled: no control total was given, so the total was not checked.",
    failed: "Reconciliation failed: the dashboard total does not tie to your control total." }[rec.status] || rec.status;
  $("recon-status").textContent = label;
  $("recon-status").className = "status-line" + (rec.status === "failed" ? " alert" : "");
  fillList("recon-detail", rec.detail);

  $("kpi-card").hidden = !(r.kpis && r.kpis.length);
  const dl = $("kpis");
  dl.textContent = "";
  for (const k of r.kpis || []) {
    const box = el("div", "kpi");
    box.append(el("dt", "", k.label), el("dd", "", k.value));
    if (k.delta) box.append(el("dd", "kpi-delta", k.delta)); // arrow only when a comparison period is named
    dl.appendChild(box);
  }
  $("warnings-card").hidden = !(r.warnings && r.warnings.length);
  fillList("warnings", r.warnings);
  $("preview-card").hidden = !r.preview;
  $("preview").textContent = r.preview || "";

  $("btn-open").disabled = !v.ok;
  if (!v.ok) fail("result-error", "The workbook did not pass validation, so Open in Tableau is disabled. Fix the items above and build again.");
  announce("Build finished.");
  $("btn-open").focus();
}

async function openIn(method, path) {
  if (!path) return;
  clearMsg("result-error");
  const r = method === "reveal" ? await api().reveal(path) : await api().open_in_tableau(path);
  if (r.ok === false) fail("result-error", r.error);
}

function reset() {
  state.csvPath = null; state.info = null; state.result = null; state.assessed = false; state.answers = {};
  $("assess-card").hidden = true; $("asof").value = ""; $("btn-build").textContent = "Build workbook";
  show("drop");
}
