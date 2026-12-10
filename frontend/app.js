"use strict";
/* ACRIS v6 front end, core: authentication, credit officer workspace, batch scoring, shared helpers and charts.
   Role dashboards (alerts, risk manager, data scientist, compliance, administration) live in dash.js. Plain JavaScript, no build step. */
const $ = id => document.getElementById(id);
const $$ = sel => Array.from(document.querySelectorAll(sel));
const TOKEN_KEY = "acris_token";
let mode = "login", me = null, cfg = {};
const S = { hPage: 0, batchText: "", batchName: "", lastRes: null, reviewId: null, forced: false, tab: "uw", dlgOk: null };
const VIEWS = {};            // filled by dash.js: tab name -> loader
const PAGE = 10;
const icon = (name, className = "icon") => `<svg class="${className}" aria-hidden="true" focusable="false"><use href="/icons.svg#${name}"></use></svg>`;

const LABEL = { LOW: "Low risk", MEDIUM: "Medium risk", HIGH: "High risk", VERY_HIGH: "Very high risk" };
const ACTIONS = { LOW: "Approve", MEDIUM: "Conditional Approve", HIGH: "Manual Review", VERY_HIGH: "Decline" };
const DECISION = { APPROVED: "Approved", MANUAL_REVIEW: "Manual review", DECLINED: "Declined" };
const COLOR = { LOW: "var(--LOW)", MEDIUM: "var(--MEDIUM)", HIGH: "var(--HIGH)", VERY_HIGH: "var(--VERY_HIGH)" };
const LEVEL_TIER = { NORMAL: "LOW", WATCH: "MEDIUM", WARNING: "HIGH", CRITICAL: "VERY_HIGH" };
const ROLE_LABEL = { officer: "Credit Officer", risk_manager: "Risk Manager", data_scientist: "Data Scientist", compliance: "Compliance Officer", admin: "IT / System Administrator" };
const NUMERIC = ["person_age", "person_income", "person_emp_length", "loan_amnt", "loan_int_rate", "cb_person_cred_hist_length"];
const FIELDS = [...NUMERIC, "person_home_ownership", "loan_intent", "loan_grade", "cb_person_default_on_file"];
const NAMES = { loan_percent_income: "Loan size vs income", person_home_ownership: "Home ownership", person_income: "Annual income", loan_grade: "Loan grade", loan_int_rate: "Interest rate",
  loan_intent: "Loan purpose", person_emp_length: "Employment length", cb_person_cred_hist_length: "Credit history length", cb_person_default_on_file: "Previous default", loan_amnt: "Loan amount",
  person_age: "Age", income_stability_proxy: "Income stability (proxy)", is_thin_file: "Thin credit file", applicant_ref: "Applicant reference", national_id: "National ID", loan_tenure_months: "Tenure" };
const TABS_BY_ROLE = { officer: ["uw", "batch", "alerts"], risk_manager: ["ews", "alerts", "mdl", "cmp"], data_scientist: ["mdl", "ews", "cmp"], compliance: ["cmp", "ews", "mdl", "adm"],
  admin: ["uw", "batch", "alerts", "ews", "mdl", "cmp", "adm"] };
const STRICT_ADMIN_TABS = ["adm", "ews", "alerts", "mdl", "cmp"];
const PRESETS = {
  prime:   { person_age: 42, person_income: 95000, person_home_ownership: "MORTGAGE", person_emp_length: 12, loan_intent: "HOMEIMPROVEMENT", loan_grade: "A", loan_amnt: 8000, loan_int_rate: 7.5, cb_person_default_on_file: "N", cb_person_cred_hist_length: 15 },
  average: { person_age: 30, person_income: 60000, person_home_ownership: "RENT", person_emp_length: 5, loan_intent: "PERSONAL", loan_grade: "B", loan_amnt: 10000, loan_int_rate: 11, cb_person_default_on_file: "N", cb_person_cred_hist_length: 4 },
  risky:   { person_age: 23, person_income: 24000, person_home_ownership: "RENT", person_emp_length: 1, loan_intent: "VENTURE", loan_grade: "E", loan_amnt: 11000, loan_int_rate: 18.5, cb_person_default_on_file: "Y", cb_person_cred_hist_length: 2 } };
const TEMPLATE_HEAD = "person_age,person_income,person_home_ownership,person_emp_length,loan_intent,loan_grade,loan_amnt,loan_int_rate,cb_person_default_on_file,cb_person_cred_hist_length,applicant_ref";
const TEMPLATE_ROWS = ["42,95000,MORTGAGE,12,HOMEIMPROVEMENT,A,8000,7.5,N,15,SAMPLE-001", "30,60000,RENT,5,PERSONAL,B,10000,11,N,4,SAMPLE-002", "23,24000,RENT,1,VENTURE,F,18000,21.5,Y,2,SAMPLE-003",
  "35,52000,OWN,8,EDUCATION,C,12000,13.2,N,9,SAMPLE-004", "27,31000,RENT,2,MEDICAL,D,15000,16.8,N,3,SAMPLE-005"];

const nice = f => {
  if (NAMES[f]) return NAMES[f];
  const base = Object.keys(NAMES).find(k => f.startsWith(k + "_"));
  return base ? `${NAMES[base]}: ${f.slice(base.length + 1)}` : f;
};
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (p, d = 1) => (p == null ? "–" : (p * 100).toFixed(d) + "%");
const num = n => Number(n).toLocaleString();
const when = t => String(t || "").slice(0, 16).replace("T", " ");
const tag = t => `<span class="tag ${t}">${LABEL[t]}</span>`;
const lvlTag = l => `<span class="tag ${LEVEL_TIER[l]}">${esc(l)}</span>`;
const csvCell = v => { let s = v == null ? "" : String(v); if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };
const can = (...roles) => me && roles.includes(me.role);

function toast(msg, kind = "ok") {
  const d = document.createElement("div");
  d.className = "toast " + kind; d.textContent = msg;
  $("toasts").appendChild(d);
  setTimeout(() => d.classList.add("out"), 3800);
  setTimeout(() => d.remove(), 4300);
}
function initTheme() {
  const saved = localStorage.getItem("acris_theme");
  const theme = saved || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  document.documentElement.setAttribute("data-theme", theme);
  $("themeColor").content = theme === "dark" ? "#18211b" : "#f2f0e9";
}
function toggleTheme() {
  const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  $("themeColor").content = next === "dark" ? "#18211b" : "#f2f0e9";
  localStorage.setItem("acris_theme", next);
}

// ── API ──
async function raw(path, opts = {}) {
  const token = localStorage.getItem(TOKEN_KEY);
  try {
    return await fetch("/api" + path, { ...opts, headers: { "Content-Type": "application/json", ...(token ? { Authorization: "Bearer " + token } : {}) } });
  } catch (e) {
    throw new Error(location.protocol === "file:" ? "Open the app at http://127.0.0.1:8000 (run run.bat first), not from the file." : "Cannot reach the server. Make sure it is running.");
  }
}
async function api(path, opts = {}) {
  const res = await raw(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && localStorage.getItem(TOKEN_KEY) && !["/login", "/change-password"].includes(path)) logout(true);
    if (res.status === 403 && /change your password/i.test(data.detail || "")) openPw(true);
    const d = data.detail;
    throw new Error(typeof d === "string" ? d : Array.isArray(d) ? d.map(x => `${nice(String(x.loc.slice(-1)))}: ${x.msg}`).join("; ")
      : res.status >= 500 ? `The server reported an error (HTTP ${res.status}). See the terminal window running ACRIS for details.` : "Please check the values you entered.");
  }
  return data;
}
const post = (p, b) => api(p, { method: "POST", body: JSON.stringify(b ?? {}) });
const put = (p, b) => api(p, { method: "PUT", body: JSON.stringify(b ?? {}) });
const patch = (p, b) => api(p, { method: "PATCH", body: JSON.stringify(b ?? {}) });
async function download(path, filename) {
  const res = await raw(path);
  if (!res.ok) throw new Error("Download failed");
  saveBlob(await res.blob(), filename);
}
function saveBlob(blob, filename) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = filename; document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}
const guard = (btn, fn) => async (...a) => { btn.disabled = true; try { await fn(...a); } finally { btn.disabled = false; } };

// Generic dialog used by dashboards: title, html body, optional confirm handler
function gdlg(title, body, ok, okLabel = "OK") {
  $("gTitle").textContent = title; $("gBody").innerHTML = body; $("gErr").textContent = "";
  $("gOk").classList.toggle("hide", !ok); $("gOk").textContent = okLabel; S.dlgOk = ok;
  if (!$("gDlg").open) $("gDlg").showModal();
}

// ── Auth ──
const PW_RULES = [["10+ characters", p => p.length >= 10], ["lowercase letter", p => /[a-z]/.test(p)], ["uppercase letter", p => /[A-Z]/.test(p)], ["number", p => /\d/.test(p)], ["symbol", p => /[^A-Za-z0-9]/.test(p)]];
const pwScore = p => PW_RULES.filter(([, f]) => f(p)).length;
function meter(bar, p) { const s = pwScore(p); bar.style.width = (s / 5 * 100) + "%"; bar.style.background = s < 3 ? "var(--VERY_HIGH)" : s < 5 ? "var(--MEDIUM)" : "var(--LOW)"; }
function ruleList(el, p) { el.innerHTML = PW_RULES.map(([t, f]) => `<li class="${f(p) ? "ok" : ""}">${icon(f(p) ? "check" : "circle")}<span>${t}</span></li>`).join(""); }

function setAuthMode(nextMode) {
  mode = nextMode;
  $("authTitle").textContent = mode === "login" ? "Log in" : "Register";
  $("authBtn").textContent = mode === "login" ? "Log in" : "Register";
  $("authSw").textContent = mode === "login" ? "No account? Register" : "Have an account? Log in";
  $("regMeter").classList.toggle("hide", mode === "login");
  $("regNotice").classList.toggle("hide", mode !== "register" || !!cfg.registration_open);
  $("p").autocomplete = mode === "login" ? "current-password" : "new-password";
  $("authErr").textContent = "";
  if (mode === "register") ruleList($("regRules"), $("p").value);
}
function toggleMode() { setAuthMode(mode === "login" ? "register" : "login"); }
function setScreen(screen) {
  document.body.dataset.screen = screen;
  $("skipLink").href = screen === "app" ? "#main" : screen === "auth" ? "#auth" : "#top";
  $("landing").classList.toggle("hide", screen !== "landing");
  $("authWrap").classList.toggle("hide", screen !== "auth");
  $("main").classList.toggle("hide", screen !== "app");
}
function openAuth(nextMode = "login") {
  setAuthMode(nextMode);
  setScreen("auth");
  $("u").focus();
}
async function submitAuth() {
  $("authErr").textContent = ""; $("authOk").textContent = "";
  if (mode === "register" && !cfg.registration_open) {
    $("authErr").textContent = "Account registration is closed. Ask your administrator to create an account.";
    return;
  }
  try {
    const d = await post("/" + mode, { username: $("u").value.trim(), password: $("p").value });
    localStorage.setItem(TOKEN_KEY, d.token);
    $("p").value = "";
    init();
  } catch (e) { $("authErr").textContent = e.message; }
}
async function forgot() {
  $("authErr").textContent = ""; $("authOk").textContent = "";
  if (!$("u").value.trim()) { $("authErr").textContent = "Enter your username first."; return; }
  try { const d = await post("/forgot-password", { username: $("u").value.trim() }); $("authOk").textContent = d.message; $("resetBox").classList.remove("hide"); $("rsCode").focus(); }
  catch (e) { $("authErr").textContent = e.message; }
}
async function doReset() {
  $("authErr").textContent = ""; $("authOk").textContent = "";
  try {
    const d = await post("/reset-password", { username: $("u").value.trim(), token: $("rsCode").value.trim(), new_password: $("rsPw").value });
    $("authOk").textContent = d.message; $("resetBox").classList.add("hide"); $("rsCode").value = ""; $("rsPw").value = "";
  } catch (e) { $("authErr").textContent = e.message; }
}
function logout(expired) {
  if (!expired && localStorage.getItem(TOKEN_KEY)) raw("/logout", { method: "POST" }).catch(() => {});
  localStorage.removeItem(TOKEN_KEY);
  me = null;
  setScreen("auth"); setAuthMode("login"); $("who").classList.add("hide");
  ["pwDlg", "rvDlg", "gDlg"].forEach(d => { if ($(d).open) $(d).close(); });
  if (expired) $("authErr").textContent = "Your session ended. Please log in again.";
}
async function loadPublic() {
  try {
    cfg = await api("/public-config");
    setAuthMode(mode);
    $("ver").textContent = "App " + cfg.app_version + " · Model " + cfg.model_version;
  } catch (e) { /* server may be offline */ }
}

async function init() {
  try {
    me = await api("/me");
    setScreen("app"); $("who").classList.remove("hide");
    $("whoTxt").textContent = `${me.username} · ${me.role_label}`;
    const allowed = me.role === "admin" && me.strict_rbac ? STRICT_ADMIN_TABS : TABS_BY_ROLE[me.role];
    $$(".tab").forEach(b => b.classList.toggle("hide", !allowed.includes(b.dataset.tab)));
    showTab(allowed.includes(S.tab) ? S.tab : allowed[0]);
    idleReset();
    if (me.must_change_password) openPw(true); else refreshBadge();
  } catch (e) { /* not logged in */ }
}
async function refreshBadge() {
  if (!me || !$$(".tab[data-tab=alerts]:not(.hide)").length) return;
  try {
    const d = await api("/alerts?status=Open&limit=1");
    $("alertBadge").textContent = d.total; $("alertBadge").classList.toggle("hide", !d.total);
  } catch (e) { /* ignore */ }
}

// ── Change password dialog ──
function openPw(forced) {
  S.forced = !!forced;
  $("pwForced").textContent = forced ? "For security you must choose a new password before using ACRIS." : "";
  $("pwForced").classList.toggle("hide", !forced);
  $("pwCancel").classList.toggle("hide", !!forced);
  ["pwCur", "pwNew", "pwNew2"].forEach(i => { $(i).value = ""; $(i).type = "password"; });
  $$("[data-eye]").forEach(b => { b.innerHTML = icon("eye"); b.setAttribute("aria-label", "Show password"); });
  $("pwErr").textContent = ""; meter($("pwBar"), ""); ruleList($("pwRules"), "");
  if (!$("pwDlg").open) $("pwDlg").showModal();
  $("pwCur").focus();
}
async function savePw() {
  $("pwErr").textContent = "";
  if ($("pwNew").value !== $("pwNew2").value) { $("pwErr").textContent = "The new passwords do not match."; return; }
  if (pwScore($("pwNew").value) < 5) { $("pwErr").textContent = "Please meet all the password requirements."; return; }
  try {
    const d = await post("/change-password", { current_password: $("pwCur").value, new_password: $("pwNew").value });
    localStorage.setItem(TOKEN_KEY, d.token);
    S.forced = false; $("pwDlg").close(); toast("Password changed. Other sessions were signed out.");
    me = await api("/me"); showTab(S.tab);
  } catch (e) { $("pwErr").textContent = e.message; }
}

// ── Tabs ──
function showTab(name) {
  S.tab = name;
  $$("main > section").forEach(s => s.classList.toggle("hide", s.id !== name));
  $$(".tab").forEach(b => b.classList.toggle("active", b.dataset.tab === name));
  if (me && me.must_change_password) return;
  if (name === "uw") { loadHistory().catch(() => {}); return; }
  const el = $(name);
  if (!VIEWS[name]) return;
  if (!el.innerHTML.trim()) el.innerHTML = '<div class="card"><p class="note" role="status">Loading…</p></div>';
  VIEWS[name]().catch(e => {
    toast(e.message, "err");
    if (el.querySelector('p[role="status"]')) el.innerHTML = `<div class="card"><p class="err">Could not load this screen: ${esc(e.message)}</p><button class="ghost" id="retry_${name}">Try again</button></div>`, $("retry_" + name).addEventListener("click", () => showTab(name));
  });
}

// ── Credit officer workspace ──
function formBody() {
  const body = {};
  FIELDS.forEach(f => { body[f] = NUMERIC.includes(f) ? Number($(f).value) : $(f).value; });
  const ref = $("applicant_ref").value.trim(), nid = $("national_id").value.trim(), ten = $("loan_tenure_months").value.trim();
  if (ref) body.applicant_ref = ref;
  if (nid) body.national_id = nid;
  if (ten) body.loan_tenure_months = Number(ten);
  body.consent_alt_data = $("consentAlt").checked;
  return body;
}
function validateForm() {
  let ok = true;
  $$(".fe").forEach(e => e.textContent = "");
  const bad = (id, msg) => { const el = document.querySelector(`.fe[data-for="${id}"]`); if (el) el.textContent = msg; $(id).classList.add("invalid"); ok = false; };
  [...FIELDS, "applicant_ref", "national_id", "loan_tenure_months"].forEach(id => $(id).classList.remove("invalid"));
  NUMERIC.forEach(id => {
    const el = $(id), v = el.value.trim();
    if (v === "" || Number.isNaN(Number(v))) return bad(id, "Enter a number");
    const n = Number(v), min = el.min !== "" ? Number(el.min) : null, max = el.max !== "" ? Number(el.max) : null;
    if (min !== null && n < min) bad(id, `Minimum ${min}`);
    else if (max !== null && n > max) bad(id, `Maximum ${max}`);
    else if (el.step === "1" && !Number.isInteger(n)) bad(id, "Whole number");
  });
  const ref = $("applicant_ref").value.trim(), nid = $("national_id").value.trim(), ten = $("loan_tenure_months").value.trim();
  if (ref && !/^[A-Za-z0-9._-]{1,40}$/.test(ref)) bad("applicant_ref", "Letters, numbers, . _ - only");
  if (nid && !/^[A-Za-z0-9]{6,12}$/.test(nid)) bad("national_id", "6 to 12 letters or digits");
  if (ten && (!Number.isInteger(Number(ten)) || Number(ten) < 1 || Number(ten) > 480)) bad("loan_tenure_months", "1 to 480 months");
  return ok;
}
function updateLpi() {
  const a = Number($("loan_amnt").value), i = Number($("person_income").value);
  if (!(a > 0 && i > 0)) { $("lpi").textContent = ""; return; }
  const r = a / i, cls = r > 0.4 ? "VERY_HIGH" : r > 0.3 ? "HIGH" : r > 0.2 ? "MEDIUM" : "LOW";
  $("lpi").innerHTML = `Loan is <b style="color:${COLOR[cls]}">${pct(r, 0)}</b> of annual income${r > 0.3 ? " (above the 30% caution level)" : ""}`;
}
function applyPreset(name) {
  Object.entries(PRESETS[name]).forEach(([k, v]) => { $(k).value = v; });
  ["applicant_ref", "national_id", "loan_tenure_months"].forEach(i => $(i).value = ""); updateLpi(); validateForm();
}
function resetForm() { applyPreset("average"); $("scErr").textContent = ""; $("res").innerHTML = "<h2>Risk assessment</h2><p class=\"note\">Submit a borrower to see the result.</p>"; }

function gauge(score) {
  const f = Math.max(0, Math.min(1, score / 1000)), a = Math.PI * (1 - f), cx = 100, cy = 100, r = 80;
  const x = cx + r * Math.cos(a), y = cy - r * Math.sin(a);
  return `<svg viewBox="0 0 200 118" class="gauge" role="img" aria-label="Credit score ${score} on a scale of 0 to 1000">
    <defs><linearGradient id="gg" x1="0" x2="1"><stop offset="0" stop-color="var(--VERY_HIGH)"/><stop offset=".5" stop-color="var(--MEDIUM)"/><stop offset="1" stop-color="var(--LOW)"/></linearGradient></defs>
    <path d="M20 100 A80 80 0 0 1 180 100" fill="none" stroke="var(--line-strong)" stroke-width="14" stroke-linecap="round"/>
    <path d="M20 100 A80 80 0 0 1 180 100" fill="none" stroke="url(#gg)" stroke-width="14" stroke-linecap="round" opacity=".9"/>
    <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="9" fill="var(--card-solid)" stroke="var(--ink)" stroke-width="3"/>
    <text x="20" y="116" class="gt">0</text><text x="180" y="116" class="gt" text-anchor="end">1000</text></svg>`;
}
function driversHtml(d) {
  const max = Math.max(...d.map(x => Math.abs(x.impact)), 0.001);
  return d.map(x => `<div class="drv"><span>${esc(nice(x.feature))}</span><div class="drv-bar"><i class="${x.impact > 0 ? "up" : "down"}" style="width:${Math.abs(x.impact) / max * 100}%"></i></div><em>${icon(x.impact > 0 ? "trending-up" : "trending-down")}${x.impact > 0 ? "Raises risk" : "Lowers risk"}</em></div>`).join("");
}
const listOr = (items, empty) => items.length ? `<ul>${items.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="note">${empty}</p>`;

async function score(save) {
  $("scErr").textContent = "";
  if (!validateForm()) { $("scErr").textContent = "Please correct the highlighted fields."; return; }
  if (save && !$("consent").checked) { $("scErr").textContent = "Please confirm the privacy notice has been given before saving an assessment."; $("consent").focus(); return; }
  try {
    const body = formBody();
    const r = await post("/predict?save=" + (save ? "true" : "false"), body);
    S.lastRes = { r, body };
    const warn = r.warnings.map(w => `<div class="banner warn" role="status">${icon("triangle-alert")}<span>${esc(w)}</span></div>`).join("");
    const src = r.data_sources.length ? `<details class="src"><summary>External data sources (simulated, not used by the model)</summary>${r.data_sources.map(s => `<p class="note"><b>${esc(s.provider)}</b>: ${Object.entries(s).filter(([k]) => !["source", "provider", "simulated", "used_by_model"].includes(k)).map(([k, v]) => `${esc(k.replace(/_/g, " "))}: ${esc(v ?? "n/a")}`).join(" · ")}</p>`).join("")}</details>` : "";
    $("res").innerHTML = `<div class="card-head"><h2>Risk assessment ${r.saved ? `<span class="note">#${r.id}</span>` : '<span class="pill">Simulation, not saved</span>'}</h2>
        <button class="ghost sm" id="printBtn">Print decision notice</button></div>${warn}
      <div class="gauge-wrap">${gauge(r.credit_score)}<div class="gauge-num"><div class="big" id="scoreValue">${r.credit_score}</div><span class="note">Credit score (0–1000)</span></div></div>
      <div class="metrics"><div><div class="big sm" id="pdValue">${pct(r.probability)}</div><span class="note">Probability of default</span></div>
        <div>${tag(r.tier)}<div class="note" style="margin-top:6px">Recommended action</div><b class="act">${esc(r.action)}</b></div></div>
      <div class="bar"><i style="width:${Math.min(r.probability * 100, 100)}%;background:${COLOR[r.tier]}"></i></div>
      <div class="split"><div><b class="sec">Top factors raising risk</b>${listOr(r.reasons.adverse, "No major adverse factors.")}</div>
        <div><b class="sec">Top factors lowering risk</b>${listOr(r.reasons.favourable, "None stood out.")}</div></div>
      <b class="sec">Rule-based flags</b>${listOr(r.risk_factors, "No major red flags")}
      <b class="sec">Why this score (SHAP, model-based)</b>${driversHtml(r.drivers)}
      <p class="note">Bars show how much each factor moved the model's raw risk score (SHAP TreeExplainer). The probability is calibrated. Scored in ${r.latency_ms} ms by model ${esc(r.model_version)}. Tiers: Low &lt; ${pct(r.thresholds[0], 0)}, Medium &lt; ${pct(r.thresholds[1], 0)}, High &lt; ${pct(r.thresholds[2], 0)}, Very high above.</p>
      ${src}<div class="btns"><button class="ghost sm" id="cfBtn">What would improve this result?</button></div><div id="cfOut"></div>
      ${r.saved ? `<div class="review-box" id="rvBox">${r.decision === "APPROVED" ? "" : "<b>Human review required.</b> "}This is a recommendation only. <button class="btn-primary sm" id="rvOpen">Record final decision</button></div>` : ""}`;
    $("printBtn").addEventListener("click", () => printNotice(r));
    $("cfBtn").addEventListener("click", counterfactual);
    if (r.saved) { $("rvOpen").addEventListener("click", () => openReview({ id: r.id, tier: r.tier, action: r.action, probability: r.probability, applicant_ref: r.applicant_ref })); loadHistory(); toast("Assessment saved"); }
    $("res").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "nearest" });
  } catch (e) { $("scErr").textContent = e.message; }
}
async function counterfactual() {
  const el = $("cfOut"); el.innerHTML = '<p class="note">Searching for the smallest changes…</p>';
  try {
    const c = await post("/counterfactual", S.lastRes.body);
    el.innerHTML = c.suggestions.length ? `<div class="cf"><b>Counterfactual suggestions</b> <span class="note">(smallest changes that reach ${LABEL[c.target_tier]})</span>${c.suggestions.map(s =>
      `<div class="cf-item"><ul>${s.changes.map(x => `<li>${esc(x)}</li>`).join("")}</ul><span class="note">${icon("arrow-right")} PD ${pct(s.new_pd)} · score ${s.new_score} · ${tag(s.new_tier)}</span></div>`).join("")}</div>` : `<p class="note">${esc(c.note || "No suggestion available.")}</p>`;
  } catch (e) { el.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
function printNotice(r) {
  $("notice").innerHTML = `<h1>ACRIS credit assessment notice</h1>
    <p>Reference: ${r.id ? "#" + r.id : "simulation"}${r.applicant_ref ? " · Applicant ref " + esc(r.applicant_ref) : ""} · ${esc(when(r.created))} UTC · Model ${esc(r.model_version)}</p>
    <p><b>Credit score:</b> ${r.credit_score} (0–1000) · <b>Probability of default:</b> ${pct(r.probability)} · <b>Risk tier:</b> ${LABEL[r.tier]}</p>
    <p><b>System recommendation:</b> ${esc(r.action)}</p>
    <h3>Main factors that increased the assessed risk</h3>${listOr(r.reasons.adverse, "None.")}
    <h3>Factors in your favour</h3>${listOr(r.reasons.favourable, "None identified.")}
    <h3>Your rights</h3><p>This assessment was produced with the help of an automated model. It is a recommendation: a credit officer makes the final decision. You may ask for a human review of the decision, an explanation of how it was reached, and access to, correction or deletion of your personal data (Data Protection Act, 2019).</p>`;
  window.print();
}

// ── History ──
async function loadHistory() {
  const q = $("hq").value.trim(), t = $("ht").value;
  const d = await api(`/history?limit=${PAGE}&offset=${S.hPage * PAGE}${t ? "&tier=" + t : ""}${q ? "&q=" + encodeURIComponent(q) : ""}`);
  if (d.total && S.hPage * PAGE >= d.total) { S.hPage = Math.max(0, Math.ceil(d.total / PAGE) - 1); return loadHistory(); }
  $("hist").innerHTML = d.rows.map(x => `<tr><td>#${x.id}${x.batch_id ? ' <span class="pill sm" title="Batch upload">B</span>' : ""}</td><td>${when(x.created)}</td><td>${esc(x.user)}</td><td>${num(x.inputs.loan_amnt ?? 0)}</td>
    <td>${x.credit_score}</td><td>${tag(x.tier)}</td><td>${pct(x.probability)}</td><td>${decisionCell(x)}</td></tr>`).join("") || '<tr><td colspan="8" class="note">No assessments found</td></tr>';
  $("hPage").textContent = d.total ? `${S.hPage * PAGE + 1}–${Math.min((S.hPage + 1) * PAGE, d.total)} of ${d.total}` : "";
  $("hPrev").disabled = S.hPage === 0; $("hNext").disabled = (S.hPage + 1) * PAGE >= d.total;
  $$("#hist [data-review]").forEach(b => b.onclick = () => openReview(JSON.parse(b.dataset.review)));
  $$("#hist [data-outcome]").forEach(s => s.onchange = async () => { if (!s.value) return; if (!confirm(`Record this loan as ${s.value}? This closes any open alert.`)) { s.value = ""; return; } try { await post(`/predictions/${s.dataset.outcome}/outcome`, { outcome: s.value }); toast("Outcome recorded"); loadHistory(); refreshBadge(); } catch (e) { toast(e.message, "err"); } });
}
function decisionCell(x) {
  const rv = { id: x.id, tier: x.tier, action: x.action, probability: x.probability, applicant_ref: x.applicant_ref };
  if (x.final_decision) {
    const ov = x.final_decision !== x.decision && x.final_decision !== "MANUAL_REVIEW";
    const out = x.outcome ? ` <span class="pill ${x.outcome === "DEFAULTED" ? "warnp" : ""}">${x.outcome.toLowerCase()}</span>` : (x.final_decision === "APPROVED" && can("officer", "risk_manager") ? ` <select class="mini" data-outcome="${x.id}" aria-label="Record outcome for loan ${x.id}"><option value="">Outcome…</option><option value="REPAID">Repaid</option><option value="DEFAULTED">Defaulted</option></select>` : "");
    return `<span title="${esc(x.review_note || "")} (${esc(x.reviewed_by)})">${DECISION[x.final_decision]}${ov ? ' <span class="pill warnp">override</span>' : ""}</span>${out}`;
  }
  return `${esc(x.action)} <button class="link sm" data-review='${esc(JSON.stringify(rv))}'>Review</button>`;
}

// ── Review (human oversight) dialog ──
function openReview(r) {
  S.reviewId = r.id;
  $("rvInfo").innerHTML = `Assessment #${r.id}${r.applicant_ref ? " · " + esc(r.applicant_ref) : ""} · ${tag(r.tier)} · PD ${pct(r.probability)}<br>Model recommendation: <b>${esc(r.action)}</b>`;
  $("rvDec").value = r.tier === "LOW" || r.tier === "MEDIUM" ? "APPROVED" : r.tier === "VERY_HIGH" ? "DECLINED" : "MANUAL_REVIEW"; $("rvNote").value = ""; $("rvErr").textContent = "";
  $("rvDlg").showModal(); $("rvNote").focus();
}
async function saveReview() {
  $("rvErr").textContent = "";
  if ($("rvNote").value.trim().length < 10) { $("rvErr").textContent = "Please give a justification of at least 10 characters."; return; }
  try {
    const r = await post(`/predictions/${S.reviewId}/review`, { final_decision: $("rvDec").value, note: $("rvNote").value.trim() });
    $("rvDlg").close(); toast("Decision recorded");
    const box = $("rvBox"); if (box) box.innerHTML = `<b>Final decision recorded:</b> ${DECISION[r.final_decision]} by ${esc(r.reviewed_by)}`;
    if (S.tab === "uw") loadHistory().catch(() => {});
    refreshBadge(); if (VIEWS[S.tab] && S.tab !== "uw") VIEWS[S.tab]().catch(() => {});
  } catch (e) { $("rvErr").textContent = e.message; }
}

// ── Batch ──
function pickFile(f) {
  if (!f) return;
  if (f.size > 1_500_000) { $("bErr").textContent = "File is too large (limit about 1.5 MB)."; return; }
  const rd = new FileReader();
  rd.onload = () => { S.batchText = String(rd.result); S.batchName = f.name; $("dropTitle").textContent = f.name; $("dropSub").textContent = `${(f.size / 1024).toFixed(1)} KB · ready`; $("bErr").textContent = ""; $("bRun").disabled = false; };
  rd.readAsText(f);
}
const templateCsv = () => TEMPLATE_HEAD + "\n" + TEMPLATE_ROWS.join("\n") + "\n";
async function runBatch() {
  $("bErr").textContent = "";
  if (!$("bConsent").checked) { $("bErr").textContent = "Please confirm the privacy-notice statement first."; return; }
  $("bRun").textContent = "Scoring…";
  try { const d = await post("/predict/batch", { csv: S.batchText, save: $("bSave").checked, filename: S.batchName }); renderBatch(d); toast(`Scored ${d.scored} of ${d.total} rows`); }
  catch (e) { $("bErr").textContent = e.message; }
  $("bRun").textContent = "Score file";
}
function renderBatch(d) {
  const stat = (v, l) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`;
  $("bOut").innerHTML = `<div class="stats">${stat(d.total, "Rows")}${stat(d.scored, "Scored")}${stat(d.rejected, "Rejected")}${stat(d.avg_pd == null ? "–" : pct(d.avg_pd), "Average PD")}${Object.keys(d.counts).map(t => stat(d.counts[t], LABEL[t])).join("")}</div>
    <div class="card"><div class="card-head"><h2>Results ${d.saved ? `<span class="pill">Saved · batch ${esc(d.batch_id)}</span>` : '<span class="pill">Not saved</span>'}</h2><button class="ghost sm" id="bDl">Download results CSV</button></div>
      <p class="note">${d.elapsed_ms} ms · model ${esc(d.model_version)}. Rejected rows show the reason; fix them and upload again.</p>
      <div class="scroll tall"><table><thead><tr><th>Row</th><th>Ref</th><th>Amount</th><th>Score</th><th>PD</th><th>Tier</th><th>Recommendation</th><th>Main driver / issue</th></tr></thead><tbody>
      ${d.rows.map(r => r.error ? `<tr class="bad"><td>${r.row}</td><td colspan="7" class="errtxt">Rejected: ${esc(r.error)}</td></tr>`
        : `<tr><td>${r.row}</td><td>${esc(r.applicant_ref || "")}</td><td>${num(r.loan_amnt)}</td><td>${r.credit_score}</td><td>${pct(r.probability)}</td><td>${tag(r.tier)}</td><td>${esc(r.action)}</td><td>${esc(r.main_driver)}</td></tr>`).join("")}</tbody></table></div></div>`;
  $("bDl").addEventListener("click", () => {
    const head = ["row", "applicant_ref", "loan_amount", "credit_score", "probability_of_default", "tier", "recommendation", "main_driver", "error"];
    const lines = d.rows.map(r => [r.row, r.applicant_ref, r.loan_amnt, r.credit_score, r.probability, r.tier, r.action, r.main_driver, r.error].map(csvCell).join(","));
    saveBlob(new Blob([head.join(",") + "\n" + lines.join("\n") + "\n"], { type: "text/csv" }), `acris_batch_${d.batch_id}.csv`);
  });
}

// ── Charts (inline SVG) ──
function donut(counts, labels = LABEL, colors = COLOR) {
  const tot = Object.values(counts).reduce((a, b) => a + b, 0);
  if (!tot) return '<p class="note">No assessments yet.</p>';
  let off = 0; const R = 15.9155;
  const segs = Object.entries(counts).filter(([, v]) => v).map(([t, v]) => { const p = v / tot * 100, s = `<circle cx="21" cy="21" r="${R}" fill="none" stroke="${colors[t]}" stroke-width="6" stroke-dasharray="${p} ${100 - p}" stroke-dashoffset="${25 - off}"/>`; off += p; return s; }).join("");
  return `<div class="donut-wrap"><svg viewBox="0 0 42 42" class="donut" role="img" aria-label="Distribution">${segs}<text x="21" y="22.5" text-anchor="middle" class="dn">${tot}</text></svg>
    <ul class="legend">${Object.entries(counts).map(([t, v]) => `<li><i style="background:${colors[t]}"></i>${labels[t]} <b>${v}</b> <span class="note">${pct(v / tot, 0)}</span></li>`).join("")}</ul></div>`;
}
function lineChart(points, xl, yl, diag) {
  const W = 300, H = 280, P = 38, px = x => P + x * (W - P - 10), py = y => H - P - y * (H - P - 10);
  const path = points.map((p, i) => (i ? "L" : "M") + px(p[0]).toFixed(1) + " " + py(p[1]).toFixed(1)).join(" ");
  const ticks = [0, .25, .5, .75, 1].map(t => `<line x1="${px(t)}" x2="${px(t)}" y1="${py(0)}" y2="${py(1)}" class="gl"/><line x1="${px(0)}" x2="${px(1)}" y1="${py(t)}" y2="${py(t)}" class="gl"/><text x="${px(t)}" y="${H - P + 14}" class="at" text-anchor="middle">${t}</text><text x="${P - 6}" y="${py(t) + 3}" class="at" text-anchor="end">${t}</text>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" class="chart" role="img" aria-label="${esc(xl)} versus ${esc(yl)}">${ticks}${diag ? `<line x1="${px(0)}" y1="${py(0)}" x2="${px(1)}" y2="${py(1)}" class="diag"/>` : ""}<path d="${path}" fill="none" stroke="var(--pri)" stroke-width="2.5"/>
    <text x="${W / 2}" y="${H - 4}" class="at" text-anchor="middle">${esc(xl)}</text><text x="10" y="${H / 2}" class="at" transform="rotate(-90 10 ${H / 2})" text-anchor="middle">${esc(yl)}</text></svg>`;
}
function calibChart(rel) {
  const mx = Math.min(1, Math.ceil(Math.max(...rel.map(r => Math.max(r.mean_pd, r.actual)), 0.01) * 10) / 10), W = 300, H = 280, P = 38, px = x => P + x / mx * (W - P - 10), py = y => H - P - y / mx * (H - P - 10);
  const dots = rel.map(r => `<circle cx="${px(r.mean_pd).toFixed(1)}" cy="${py(r.actual).toFixed(1)}" r="4.5" fill="var(--accent)"><title>Decile ${r.bin}: predicted ${pct(r.mean_pd)}, actual ${pct(r.actual)}</title></circle>`).join("");
  const ticks = [0, .25, .5, .75, 1].map(t => { const v = t * mx; return `<line x1="${px(v)}" x2="${px(v)}" y1="${py(0)}" y2="${py(mx)}" class="gl"/><line x1="${px(0)}" x2="${px(mx)}" y1="${py(v)}" y2="${py(v)}" class="gl"/><text x="${px(v)}" y="${H - P + 14}" class="at" text-anchor="middle">${(v * 100).toFixed(0)}%</text><text x="${P - 6}" y="${py(v) + 3}" class="at" text-anchor="end">${(v * 100).toFixed(0)}%</text>`; }).join("");
  return `<svg viewBox="0 0 ${W} ${H}" class="chart" role="img" aria-label="Calibration">${ticks}<line x1="${px(0)}" y1="${py(0)}" x2="${px(mx)}" y2="${py(mx)}" class="diag"/>${dots}<text x="${W / 2}" y="${H - 4}" class="at" text-anchor="middle">Predicted default rate</text><text x="10" y="${H / 2}" class="at" transform="rotate(-90 10 ${H / 2})" text-anchor="middle">Actual default rate</text></svg>`;
}
function barPair(ref, cur, bins) {
  const mx = Math.max(...ref, ...(cur || []), 0.01), W = 320, H = 130, bw = (W - 10) / ref.length;
  return `<svg viewBox="0 0 ${W} ${H + 18}" class="chart wide" role="img" aria-label="Score distribution: training reference versus live">${ref.map((r, i) => {
    const x = 5 + i * bw, h1 = r / mx * H, h2 = cur ? cur[i] / mx * H : 0;
    return `<rect x="${x + 2}" y="${H - h1}" width="${bw / 2 - 3}" height="${h1}" fill="var(--line-strong)"><title>Reference ${pct(r)}</title></rect>${cur ? `<rect x="${x + bw / 2}" y="${H - h2}" width="${bw / 2 - 3}" height="${h2}" fill="var(--pri)"><title>Live ${pct(cur[i])}</title></rect>` : ""}<text x="${x + bw / 2}" y="${H + 13}" class="at" text-anchor="middle">${(bins[i] * 100).toFixed(0)}</text>`; }).join("")}</svg>
    <p class="note"><i class="sw" style="background:var(--line-strong)"></i> training reference <i class="sw" style="background:var(--pri)"></i> live scores · x-axis: PD bin start (%)</p>`;
}
function timeSeries(series, h = 150) {
  const W = 340, P = 30, all = series.flatMap(s => s.values.filter(v => v != null));
  if (!all.length) return '<p class="note">No snapshots yet. Run a drift check or wait for the nightly run.</p>';
  const mx = Math.max(...all, 0.3) * 1.1, n = Math.max(...series.map(s => s.values.length), 2), px = i => P + i / (n - 1) * (W - P - 8), py = v => h - 18 - v / mx * (h - 28);
  const lines = series.map(s => { const pts = s.values.map((v, i) => v == null ? null : [px(i), py(v)]).filter(Boolean); return `<path d="${pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ")}" fill="none" stroke="${s.color}" stroke-width="2"/>${pts.map(p => `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="2.5" fill="${s.color}"/>`).join("")}`; }).join("");
  const thr = [[0.1, "0.10"], [0.25, "0.25"]].map(([v, l]) => `<line x1="${P}" x2="${W - 8}" y1="${py(v)}" y2="${py(v)}" class="gl" stroke-dasharray="3 3"/><text x="${P - 4}" y="${py(v) + 3}" class="at" text-anchor="end">${l}</text>`).join("");
  return `<svg viewBox="0 0 ${W} ${h}" class="chart wide" role="img" aria-label="Drift metrics over time">${thr}${lines}</svg><p class="note">${series.map(s => `<i class="sw" style="background:${s.color}"></i>${esc(s.name)}`).join(" ")} · dashed lines: PSI 0.10 (moderate) and 0.25 (significant)</p>`;
}

// Scrollable table containers must be keyboard-focusable (WCAG 2.1.1)
new MutationObserver(() => $$(".scroll:not([tabindex])").forEach(e => { e.tabIndex = 0; e.setAttribute("role", "region"); e.setAttribute("aria-label", "Scrollable table"); })).observe(document.body, { childList: true, subtree: true });

// ── Idle timeout (15 min) ──
let idleT;
function idleReset() { clearTimeout(idleT); if (me) idleT = setTimeout(() => { if (me) { logout(false); $("authErr").textContent = "You were signed out after 15 minutes of inactivity."; } }, 15 * 60 * 1000); }
["click", "keydown", "mousemove", "touchstart"].forEach(ev => document.addEventListener(ev, () => { if (me) idleReset(); }, { passive: true }));

// ── Wiring ──
$("authBtn").addEventListener("click", submitAuth);
$("authSw").addEventListener("click", toggleMode);
$("authBack").addEventListener("click", () => setScreen("landing"));
$$("[data-open-auth='login']").forEach(b => b.addEventListener("click", () => openAuth("login")));
$$("[data-open-auth='register']").forEach(b => b.addEventListener("click", () => openAuth("register")));
$("forgotBtn").addEventListener("click", forgot);
$("rsBtn").addEventListener("click", doReset);
$("rsPw").addEventListener("input", () => meter($("rsBar"), $("rsPw").value));
$("logoutBtn").addEventListener("click", () => logout(false));
$("pwBtn").addEventListener("click", () => openPw(false));
$("p").addEventListener("keydown", e => { if (e.key === "Enter") submitAuth(); });
$("p").addEventListener("input", () => { if (mode === "register") { meter($("regMeterBar"), $("p").value); ruleList($("regRules"), $("p").value); } });
$("u").addEventListener("keydown", e => { if (e.key === "Enter") $("p").focus(); });
$("themeToggle").addEventListener("click", toggleTheme);
$$(".tab").forEach(b => b.addEventListener("click", () => showTab(b.dataset.tab)));
$$("[data-eye]").forEach(b => b.addEventListener("click", () => {
  const i = $(b.dataset.eye); i.type = i.type === "password" ? "text" : "password";
  const showing = i.type === "text";
  b.innerHTML = icon(showing ? "eye-off" : "eye");
  b.setAttribute("aria-label", showing ? "Hide password" : "Show password");
}));
$$("[data-preset]").forEach(b => b.addEventListener("click", () => applyPreset(b.dataset.preset)));
$("scoreBtn").addEventListener("click", guard($("scoreBtn"), () => score(true)));
$("simBtn").addEventListener("click", guard($("simBtn"), () => score(false)));
$("resetBtn").addEventListener("click", resetForm);
["loan_amnt", "person_income"].forEach(i => $(i).addEventListener("input", updateLpi));
FIELDS.forEach(i => $(i).addEventListener("change", () => { if ($("scErr").textContent) validateForm(); }));
$("hq").addEventListener("input", () => { clearTimeout($("hq")._t); $("hq")._t = setTimeout(() => { S.hPage = 0; loadHistory().catch(() => {}); }, 300); });
$("ht").addEventListener("change", () => { S.hPage = 0; loadHistory().catch(() => {}); });
$("hPrev").addEventListener("click", () => { S.hPage--; loadHistory(); });
$("hNext").addEventListener("click", () => { S.hPage++; loadHistory(); });
$("hExport").addEventListener("click", () => download("/history/export", "acris_assessments.csv").catch(e => toast(e.message, "err")));
$("pwNew").addEventListener("input", () => { meter($("pwBar"), $("pwNew").value); ruleList($("pwRules"), $("pwNew").value); });
$("pwSave").addEventListener("click", savePw);
$("pwCancel").addEventListener("click", () => $("pwDlg").close());
$("pwDlg").addEventListener("cancel", e => { if (S.forced) e.preventDefault(); });
$("rvSave").addEventListener("click", saveReview);
$("rvCancel").addEventListener("click", () => $("rvDlg").close());
$("gCancel").addEventListener("click", () => $("gDlg").close());
$("gOk").addEventListener("click", async () => { try { if (S.dlgOk) await S.dlgOk(); } catch (e) { $("gErr").textContent = e.message; } });
$("drop").addEventListener("click", () => $("file").click());
$("drop").addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("file").click(); } });
$("drop").addEventListener("dragover", e => { e.preventDefault(); $("drop").classList.add("over"); });
$("drop").addEventListener("dragleave", () => $("drop").classList.remove("over"));
$("drop").addEventListener("drop", e => { e.preventDefault(); $("drop").classList.remove("over"); pickFile(e.dataTransfer.files[0]); });
$("file").addEventListener("change", () => pickFile($("file").files[0]));
$("tplBtn").addEventListener("click", () => saveBlob(new Blob([templateCsv()], { type: "text/csv" }), "acris_batch_template.csv"));
$("bSample").addEventListener("click", () => { S.batchText = templateCsv(); S.batchName = "sample.csv"; $("dropTitle").textContent = "sample.csv (5 example applicants)"; $("dropSub").textContent = "ready"; $("bRun").disabled = false; });
$("bRun").addEventListener("click", runBatch);

$$(".review-days button").forEach(b => b.addEventListener("click", () => {
  const selected = b.getAttribute("aria-pressed") !== "true";
  b.setAttribute("aria-pressed", String(selected));
  $("reviewStatus").textContent = "Review days selected";
}));
$("reviewSave").addEventListener("click", () => {
  $("reviewStatus").textContent = "Review window saved · sample";
  $("reviewSave").innerHTML = `${icon("check")} Saved`;
});
let signalIndex = 0;
$("signalNext").addEventListener("click", () => {
  const signals = $$(".signal-chip");
  signalIndex = (signalIndex + 1) % signals.length;
  signals.forEach((el, i) => el.classList.toggle("is-current", i === signalIndex));
});

initTheme(); updateLpi(); loadPublic();
if (location.protocol === "file:") $("authErr").textContent = "Start the server with run.bat, then open http://127.0.0.1:8000";
setTimeout(() => { if (localStorage.getItem(TOKEN_KEY)) init(); }, 0);    // after dash.js registers its views
