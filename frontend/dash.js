"use strict";
/* ACRIS v6 role dashboards: Alert inbox, Risk Manager, Data Scientist, Compliance Officer, Administration. Uses helpers from app.js. */
const st = (v, l, cls = "") => `<div class="stat ${cls}"><b>${v}</b><span>${l}</span></div>`;
const kpi = (v, l, ok, target) => `<div class="stat ${ok === true ? "met" : ok === false ? "unmet" : ""}"><b>${v}</b><span>${l}</span>${target ? `<em>${ok === true ? icon("check") : ok === false ? icon("x") : ""} ${target}</em>` : ""}</div>`;
const SLICE_HEAD = "<thead><tr><th>Group</th><th>Segment</th><th>n</th><th>AUC</th><th>Mean PD</th><th>Actual default</th><th>Favourable rate</th><th>TPR</th><th>FPR</th></tr></thead>";
const sliceRows = rows => rows.map(s => `<tr><td>${esc(s.group)}</td><td>${esc(s.segment)}</td><td>${num(s.n)}</td><td>${s.auc ?? "–"}</td><td>${pct(s.mean_pd)}</td><td>${pct(s.actual_default_rate)}</td><td>${pct(s.favourable_rate)}</td><td>${s.tpr ?? "–"}</td><td>${s.fpr ?? "–"}</td></tr>`).join("");
const nv = v => v == null ? "n/a" : v;
const debounce = (el, fn) => el.addEventListener("input", () => { clearTimeout(el._t); el._t = setTimeout(fn, 300); });

// ═════════════ Alert inbox (SDS 4.1.2: filterable list with borrower ID, level, recommended action) ═════════════
async function loadAlerts() {
  const root = $("alerts");
  if (!root.dataset.ready) {
    root.dataset.ready = 1;
    root.innerHTML = `<div class="card"><div class="card-head"><h2>Early-warning alert inbox</h2>
      <div class="filters"><input id="alQ" placeholder="Search loan ID or reference" aria-label="Search alerts"><select id="alS" aria-label="Status"><option value="Open">Open</option><option value="Acknowledged">Acknowledged</option><option value="Resolved">Resolved</option><option value="">All statuses</option></select>
      <select id="alL" aria-label="Level"><option value="">All levels</option><option>CRITICAL</option><option>WARNING</option></select></div></div>
      <p class="note">Alerts are raised when an approved, active loan's re-scored PD crosses the WARNING (15%) or CRITICAL (30%) threshold. Statuses: Open, Acknowledged, Resolved. The nightly job re-scores every active loan.</p>
      <div class="scroll"><table><thead><tr><th>Level</th><th>Loan</th><th>Reference</th><th>PD</th><th>Amount</th><th>Main factors</th><th>Recommended action</th><th>Status</th><th></th></tr></thead><tbody id="alBody"></tbody></table></div></div>`;
    debounce($("alQ"), loadAlerts); $("alS").addEventListener("change", loadAlerts); $("alL").addEventListener("change", loadAlerts);
  }
  const q = $("alQ").value.trim(), s = $("alS").value, l = $("alL").value;
  const d = await api(`/alerts?limit=100${s ? "&status=" + s : ""}${l ? "&level=" + l : ""}${q ? "&q=" + encodeURIComponent(q) : ""}`);
  const act = can("officer", "risk_manager");
  $("alBody").innerHTML = d.rows.map(a => `<tr><td>${lvlTag(a.level)}</td><td>#${a.prediction_id}</td><td>${esc(a.applicant_ref || "–")}</td><td>${pct(a.pd)}</td><td>${a.loan_amnt != null ? num(a.loan_amnt) : "–"}</td>
    <td class="note">${esc((a.drivers.reasons || []).slice(0, 2).join("; ") || "–")}</td><td>${esc(a.action)}</td>
    <td><span class="pill ${a.status === "Open" ? "warnp" : ""}" title="${esc(a.note || "")}">${a.status}</span></td>
    <td class="nw">${act && a.status === "Open" ? `<button class="ghost sm" data-ack="${a.id}">${icon("check")} Acknowledge</button> ` : ""}${act && a.status !== "Resolved" ? `<button class="ghost sm" data-res="${a.id}">${icon("circle-check")} Resolve</button>` : ""}</td></tr>`).join("") || '<tr><td colspan="9" class="note">No alerts match.</td></tr>';
  $$("#alBody [data-ack]").forEach(b => b.onclick = async () => { try { await post(`/alerts/${b.dataset.ack}/acknowledge`); toast("Alert acknowledged"); loadAlerts(); refreshBadge(); } catch (e) { toast(e.message, "err"); } });
  $$("#alBody [data-res]").forEach(b => b.onclick = () => gdlg("Resolve alert", `<label for="alNote">Action taken (required)</label><textarea id="alNote" rows="3" maxlength="300" placeholder="e.g. Called the borrower and agreed a restructured schedule"></textarea>`,
    async () => { await post(`/alerts/${b.dataset.res}/resolve`, { note: $("alNote").value.trim() }); $("gDlg").close(); toast("Alert resolved"); loadAlerts(); refreshBadge(); }, "Resolve"));
  refreshBadge();
}
VIEWS.alerts = loadAlerts;

// ═════════════ Risk Manager dashboard ═════════════
const HEAT = { LOW: "34,197,94", MEDIUM: "245,158,11", HIGH: "249,115,22", VERY_HIGH: "239,68,68" };
let heatMode = "n";
function heatmap(p) {
  const mx = Math.max(1, ...p.heatmap.flatMap(h => Object.keys(HEAT).map(t => h[t][heatMode])));
  return `<div class="scroll"><table class="heat"><thead><tr><th>Loan purpose</th>${Object.keys(HEAT).map(t => `<th>${LABEL[t]}</th>`).join("")}</tr></thead><tbody>${p.heatmap.map(h => `<tr><th scope="row">${esc(h.intent)}</th>${Object.keys(HEAT).map(t => {
    const v = h[t][heatMode]; return `<td style="background:rgba(${HEAT[t]},${(0.08 + 0.7 * v / mx).toFixed(2)})">${v ? (heatMode === "n" ? v : num(Math.round(v))) : "·"}</td>`; }).join("")}</tr>`).join("") || '<tr><td colspan="5" class="note">No assessments yet.</td></tr>'}</tbody></table></div>`;
}
async function loadRisk() {
  const root = $("ews");
  const [p, mon, th, m] = await Promise.all([api("/portfolio"), api("/monitoring"), api("/thresholds"), api("/model")]);
  const T = m.targets, op = m.operating, l = mon.latency, drift = mon.psi;
  const rm = can("risk_manager", "admin");
  root.innerHTML = `<div class="stats">${kpi(m.auc, "AUC-ROC", m.auc >= T.auc, "≥ " + T.auc)}${kpi(op.precision, "Precision", op.precision > T.precision, "> " + T.precision)}${kpi(op.recall, "Recall", op.recall > T.recall, "> " + T.recall)}${kpi(op.f1, "F1-score", op.f1 > T.f1, "> " + T.f1)}
      ${kpi(m.brier, "Brier score", m.brier < T.brier, "< " + T.brier)}${kpi(pct(p.npl_rate), "NPL rate", null, `${p.n_outcomes} recorded outcomes`)}${kpi(pct(p.alert_accuracy, 0), "Alert accuracy", null, "alerts that defaulted")}${kpi(l.p95 != null ? l.p95 + " ms" : "–", "p95 latency", l.within_target == null ? null : l.within_target, "< 100 ms")}</div>
    <div class="grid"><div class="card"><h2>Portfolio risk distribution</h2>${donut(p.counts)}<p class="note">${p.total} assessments · average PD ${pct(p.avg_pd)} · ${p.pending_review} high-risk awaiting a decision · override rate ${pct(p.override_rate, 0)}</p></div>
      <div class="card"><h2>Active loans and alert levels</h2><div class="kv"><div><b>${p.active_loans}</b><span>Active (approved, open) loans</span></div><div><b>${num(p.active_exposure)}</b><span>Exposure (KSh)</span></div></div>
        ${donut(p.alert_levels, { NORMAL: "Normal", WATCH: "Watch", WARNING: "Warning", CRITICAL: "Critical" }, { NORMAL: COLOR.LOW, WATCH: COLOR.MEDIUM, WARNING: COLOR.HIGH, CRITICAL: COLOR.VERY_HIGH })}</div></div>
    <div class="card"><div class="card-head"><h2>Risk heatmap: loan purpose × risk tier</h2><div class="btns" style="margin:0"><button class="ghost sm ${heatMode === "n" ? "on" : ""}" id="hmN">Loans</button><button class="ghost sm ${heatMode === "exposure" ? "on" : ""}" id="hmE">Exposure</button></div></div><div id="hm">${heatmap(p)}</div></div>
    <div class="grid"><div class="card"><h2>Alert &amp; tier thresholds</h2><p class="note">PD cut-offs for Watch, Warning and Critical (SRS defaults 5% / 15% / 30%). They also set the risk tiers and recommended actions across ACRIS and are audited.</p>
        ${["watch", "warning", "critical"].map(k => `<label for="th_${k}">${k[0].toUpperCase() + k.slice(1)} at PD ≥ <output id="o_${k}">${(th[k] * 100).toFixed(0)}%</output></label><input type="range" id="th_${k}" min="1" max="95" step="1" value="${Math.round(th[k] * 100)}" ${rm ? "" : "disabled"}>`).join("")}
        <div class="btns">${rm ? '<button class="btn-primary" id="thSave">Save thresholds</button><button class="ghost" id="thReset">Reset to SRS defaults</button>' : '<span class="note">Read-only for your role.</span>'}</div><div class="err" id="thErr" role="alert"></div></div>
      <div class="card"><h2>Stress test (macro scenario)</h2><p class="note">Re-score every active loan under an adverse scenario without changing any records.</p>
        <label for="stI">Income shock (%)</label><input id="stI" type="number" min="-90" max="100" step="5" value="-20"><label for="stR">Interest-rate shock (percentage points)</label><input id="stR" type="number" min="-10" max="20" step="0.5" value="3">
        <div class="btns"><button class="btn-primary" id="stRun" ${rm ? "" : "disabled"}>Run stress test</button><button class="ghost" id="ewRun" ${rm ? "" : "disabled"}>Run early-warning re-score now</button></div><div id="stOut"></div></div></div>
    <div class="grid"><div class="card"><h2>Live monitoring</h2><div class="kv"><div><b>${l.p50 ?? "–"}${l.p50 != null ? " ms" : ""}</b><span>Median latency (${l.n} requests)</span></div><div><b>${drift.value ?? "–"}</b><span>Score drift PSI ${drift.status ? "· " + esc(drift.status) : ""}</span></div><div><b>${mon.volume_24h}</b><span>Assessments, 24 h</span></div></div>${barPair(drift.reference, drift.current, drift.bins)}</div>
      <div class="card"><h2>Reports and exports</h2><p class="note">Exportable portfolio risk reports (pseudonymous; no names or ID numbers).</p><div class="btns"><button class="btn-primary" id="rpPdf">Download PDF report</button><button class="ghost" id="rpCsv">Download CSV</button></div>
        <h2 style="margin-top:22px">Record loan outcomes</h2><p class="note">Upload a CSV with columns <code>id,outcome</code> (REPAID or DEFAULTED). Outcomes feed the NPL rate, alert accuracy, drift monitoring and retraining.</p>
        <input type="file" id="ocFile" accept=".csv,text/csv" class="hide"><div class="btns"><button class="ghost" id="ocBtn" ${rm ? "" : "disabled"}>Upload outcomes CSV</button></div></div></div>
    <div class="card"><h2>High-risk assessments</h2><div class="scroll"><table><thead><tr><th>ID</th><th>Time</th><th>Officer</th><th>Amount</th><th>Score</th><th>Tier</th><th>PD</th><th>Status</th><th></th></tr></thead><tbody>
      ${p.flagged.map(x => `<tr><td>#${x.id}</td><td>${when(x.created)}</td><td>${esc(x.user)}</td><td>${num(x.inputs.loan_amnt ?? 0)}</td><td>${x.credit_score}</td><td>${tag(x.tier)}</td><td>${pct(x.probability)}</td><td>${x.final_decision ? DECISION[x.final_decision] : '<span class="pill warnp">Awaiting decision</span>'}</td>
      <td>${can("risk_manager") && !x.final_decision ? `<button class="ghost sm" data-review='${esc(JSON.stringify({ id: x.id, tier: x.tier, action: x.action, probability: x.probability, applicant_ref: x.applicant_ref }))}'>Decide</button>` : ""}</td></tr>`).join("") || '<tr><td colspan="9" class="note">No high-risk assessments yet</td></tr>'}</tbody></table></div></div>`;
  $("hmN").onclick = () => { heatMode = "n"; loadRisk(); }; $("hmE").onclick = () => { heatMode = "exposure"; loadRisk(); };
  ["watch", "warning", "critical"].forEach(k => $("th_" + k).addEventListener("input", () => { $("o_" + k).textContent = $("th_" + k).value + "%"; }));
  if (rm) {
    $("thSave").onclick = async () => { const v = ["watch", "warning", "critical"].map(k => Number($("th_" + k).value) / 100); try { await put("/thresholds", { watch: v[0], warning: v[1], critical: v[2] }); toast("Thresholds saved"); loadRisk(); } catch (e) { $("thErr").textContent = e.message; } };
    $("thReset").onclick = async () => { try { await put("/thresholds", { watch: 0.05, warning: 0.15, critical: 0.30 }); toast("Reset to SRS defaults"); loadRisk(); } catch (e) { $("thErr").textContent = e.message; } };
    $("stRun").onclick = async () => { try { const r = await post("/early-warning/preview", { income_shock: Number($("stI").value) / 100, rate_shock: Number($("stR").value) });
      $("stOut").innerHTML = `<div class="scroll"><table><thead><tr><th>Level</th><th>Now</th><th>Scenario</th></tr></thead><tbody>${["NORMAL", "WATCH", "WARNING", "CRITICAL"].map(k => `<tr><td>${lvlTag(k)}</td><td>${r.baseline[k]}</td><td><b>${r.scenario[k]}</b></td></tr>`).join("")}</tbody></table></div><p class="note">${r.loans} active loans · ${r.new_warning_or_critical} would newly reach WARNING or CRITICAL.</p>`; } catch (e) { $("stOut").innerHTML = `<p class="err">${esc(e.message)}</p>`; } };
    $("ewRun").onclick = async () => { try { const r = await post("/early-warning/run"); toast(`Re-scored ${r.loans} loans · ${r.new_alerts} new alerts · ${r.auto_resolved} auto-resolved`); loadRisk(); refreshBadge(); } catch (e) { toast(e.message, "err"); } };
    $("ocBtn").onclick = () => $("ocFile").click();
    $("ocFile").onchange = async () => { const f = $("ocFile").files[0]; if (!f) return; try { const r = await post("/outcomes/batch", { csv: await f.text() }); toast(`Updated ${r.updated} loans (${r.rejected} rows rejected)`); loadRisk(); } catch (e) { toast(e.message, "err"); } };
  }
  $("rpPdf").onclick = () => download("/reports/portfolio.pdf", "acris_portfolio_report.pdf").catch(e => toast(e.message, "err"));
  $("rpCsv").onclick = () => download("/reports/portfolio.csv", "acris_portfolio_report.csv").catch(e => toast(e.message, "err"));
  $$("#ews [data-review]").forEach(b => b.onclick = () => openReview(JSON.parse(b.dataset.review)));
}
VIEWS.ews = loadRisk;

// ═════════════ Data Scientist dashboard ═════════════
function beeswarm(sw) {
  const W = 360, rowH = 24, H = sw.length * rowH + 26, mx = Math.max(...sw.flatMap(s => s.points.map(p => Math.abs(p[0]))), 0.5), cx = 150, sx = v => cx + v / mx * 130;
  const colr = v => `hsl(${220 - v * 220},80%,${55}%)`;
  return `<svg viewBox="0 0 ${W} ${H}" class="chart wide" role="img" aria-label="SHAP beeswarm plot"><line x1="${cx}" x2="${cx}" y1="0" y2="${H - 20}" class="gl"/>${sw.map((s, i) => `<text x="2" y="${i * rowH + 15}" class="at">${esc(nice(s.feature)).slice(0, 22)}</text>` +
    s.points.map((p, j) => `<circle cx="${sx(p[0]).toFixed(1)}" cy="${(i * rowH + 12 + ((j * 7919) % 11 - 5) * 0.9).toFixed(1)}" r="2.2" fill="${colr(p[1])}" opacity=".75"/>`).join("")).join("")}
    <text x="${cx}" y="${H - 6}" class="at" text-anchor="middle">SHAP value (impact on raw risk; right = raises risk)</text></svg><p class="note"><i class="sw" style="background:${colr(0)}"></i> low feature value <i class="sw" style="background:${colr(1)}"></i> high feature value</p>`;
}
let jobTimer = null;
async function loadLab() {
  const root = $("mdl");
  const [m, models, jobs, dh, shap, bias] = await Promise.all([api("/model"), api("/models").catch(() => null), api("/jobs?kind=training&limit=8").catch(() => []),
    api("/drift/history").catch(() => []), api("/shap/global").catch(() => null), api("/bias-audit").catch(() => null)]);
  const T = m.targets, ds = can("data_scientist", "admin"), mon = await api("/monitoring");
  const checks = [["AUC-ROC (test)", m.auc, m.auc >= T.auc, "≥ 0.80"], ["Precision", m.operating.precision, m.operating.precision > T.precision, "> 0.85"], ["Recall", m.operating.recall, m.operating.recall > T.recall, "> 0.75"], ["F1-score", m.operating.f1, m.operating.f1 > T.f1, "> 0.80"],
    ["Brier score", m.brier, m.brier < T.brier, "< 0.15"], ["p95 latency", mon.latency.p95 != null ? mon.latency.p95 + " ms" : "not yet measured", mon.latency.p95 == null ? null : mon.latency.p95 < 100, "< 100 ms"],
    ["Improvement over logistic baseline", m.improvement_over_baseline_pct + "% (baseline AUC " + m.baseline_auc + ")", m.improvement_over_baseline_pct >= 15, "≥ 15% (SRS aim)"], ["Model input features", m.features.n_model_inputs, m.features.n_model_inputs >= 50, "≥ 50 (needs alternative data)"]];
  root.innerHTML = `<div class="stats">${st(m.version, "Champion version")}${st(m.auc, "AUC-ROC (test)")}${st(`${m.cv.mean} ± ${m.cv.std}`, `AUC ${m.cv.folds}-fold CV`)}${st(m.gini, "Gini")}${st(m.ks, "KS")}${st(m.brier, "Brier")}</div>
    <div class="card"><h2>SRS target scoreboard</h2><div class="scroll"><table><thead><tr><th>Target</th><th>Measured</th><th>Goal</th><th></th></tr></thead><tbody>${checks.map(c => `<tr><td>${c[0]}</td><td>${esc(c[1])}</td><td>${c[3]}</td><td>${c[2] === true ? '<span class="st IMPLEMENTED">Met</span>' : c[2] === false ? '<span class="st PARTIAL">Not met</span>' : ""}</td></tr>`).join("")}</tbody></table></div>
      <p class="note">Operating threshold ${m.operating.threshold} was chosen on the calibration split to satisfy the recall and precision targets together; test-set values above are not tuned.</p></div>
    <div class="card"><h2>Champion vs candidates (${m.cv.folds}-fold CV, SMOTE inside each fold)</h2><div class="scroll"><table><thead><tr><th>Model</th><th>CV AUC</th><th>Test AUC</th><th>Precision</th><th>Recall</th><th>F1</th><th>Brier</th><th>Bias gate</th><th>Role</th></tr></thead><tbody>${m.candidates.map(r => `<tr><td>${esc(r.name)}</td><td>${nv(r.cv_mean)} ± ${nv(r.cv_std)}</td><td>${nv(r.test_auc)}</td><td>${nv(r.precision)}</td><td>${nv(r.recall)}</td><td>${nv(r.f1)}</td><td>${nv(r.brier)}</td><td>${r.bias_pass ? "pass" : "fail"}</td>
      <td>${r.champion ? '<span class="st IMPLEMENTED">Champion</span>' : r.tree ? "Challenger" : "Benchmark"}</td></tr>`).join("")}</tbody></table></div>
      <p class="note">Champion rule: tree-based (for SHAP TreeExplainer), CV AUC ≥ 0.80, passes the age bias gate, best CV AUC. The DNN is an MLP (optional stretch model per the Implementation Plan).</p></div>
    <div class="grid"><div class="card"><h2>ROC curve (held-out test set)</h2>${lineChart(m.roc, "False positive rate", "True positive rate", true)}</div><div class="card"><h2>Calibration by decile</h2>${calibChart(m.reliability)}</div></div>
    <div class="grid"><div class="card"><h2>Global SHAP importance</h2>${shap ? shap.global.map(f => `<div class="drv"><span>${esc(nice(f.feature))}</span><div class="drv-bar"><i class="up" style="width:${f.mean_abs / shap.global[0].mean_abs * 100}%"></i></div><em>${f.mean_abs}</em></div>`).join("") : ""}</div>
      <div class="card"><h2>SHAP beeswarm</h2>${shap ? beeswarm(shap.beeswarm) : ""}</div></div>
    <div class="card"><h2>Tuning and cross-validation</h2><p>${esc(m.tuning.method)}${m.tuning.n_trials ? `, ${m.tuning.n_trials} trials (trial 1 is the SRS configuration: n_estimators=500, max_depth=6, learning_rate=0.05)` : ""}. ${esc(m.tuning.smote)}.</p>
      <p>XGBoost parameters: ${Object.entries(m.tuning.best_params).map(([k, v]) => `<code>${esc(k)}=${esc(typeof v === "number" ? +v.toFixed(4) : v)}</code>`).join(" ")}</p></div>
    <div class="card"><div class="card-head"><h2>Model registry (champion–challenger)</h2></div><p class="note">A challenger is promoted only when its AUC is higher <b>and</b> the DeLong test is significant (p &lt; 0.05). Rolling back to an earlier version needs no test. Promotion needs a Data Scientist (human approval).</p>
      <div class="scroll"><table><thead><tr><th>Version</th><th>Algorithm</th><th>Test AUC</th><th>CV AUC</th><th>Trigger</th><th>Status</th><th></th></tr></thead><tbody>${models ? models.versions.map(v => `<tr><td>${esc(v.version)}</td><td>${esc(v.algorithm)}</td><td>${v.auc}</td><td>${v.cv_auc}</td><td>${esc(v.trigger || "")}</td><td><span class="pill ${v.status === "champion" ? "" : "warnp"}">${v.status}</span></td>
        <td class="nw">${ds && v.status === "challenger" ? `<button class="ghost sm" data-promote="${esc(v.version)}">Promote</button>` : ""}${ds && v.status === "archived" ? `<button class="ghost sm" data-rollback="${esc(v.version)}">Roll back to this</button>` : ""}</td></tr>`).join("") : ""}</tbody></table></div></div>
    <div class="grid"><div class="card"><h2>Training jobs</h2>${ds ? `<label class="check"><input type="checkbox" id="trOut" checked> <span>Include recorded loan outcomes in the training data</span></label><div class="btns"><button class="btn-primary" id="trRun">Submit training job</button></div><div class="err" id="trErr" role="alert"></div>` : '<p class="note">Read-only for your role.</p>'}
        <div class="scroll"><table><thead><tr><th>Job</th><th>Status</th><th>Started</th><th>Result</th></tr></thead><tbody id="jobBody">${jobs.map(j => `<tr><td>#${j.id}<br><span class="note">${esc(j.params.trigger || "")}</span></td><td><span class="pill ${j.status === "running" ? "warnp" : ""}">${j.status}</span></td><td>${when(j.started)}</td><td class="note">${j.status === "done" ? `${esc(j.result.version)} · AUC ${j.result.auc} · ${esc(j.result.recommendation)}` : j.status === "running" ? esc((j.result?.log || []).slice(-1)[0] || "starting…") : esc(j.result?.error || "")}</td></tr>`).join("") || '<tr><td colspan="4" class="note">No jobs yet.</td></tr>'}</tbody></table></div></div>
      <div class="card"><h2>MLflow experiment comparison</h2><div id="mlBox"><p class="note">Loading…</p></div>
        <p class="note">${m.mlflow ? `Run <code>${esc(m.mlflow.run_id)}</code>. Browse with <code>mlflow ui --backend-store-uri ${esc(m.mlflow.tracking_uri)}</code>.` : ""}</p></div></div>
    <div class="card"><div class="card-head"><h2>Drift monitoring</h2>${can("data_scientist", "risk_manager", "admin") ? '<button class="ghost sm" id="drRun">Run drift check now</button>' : ""}</div>
      <div class="grid"><div>${timeSeries([{ name: "Score PSI", color: "var(--pri)", values: dh.map(d => d.score_psi) }, { name: "Max feature PSI", color: "var(--accent)", values: dh.map(d => d.max_feat_psi) }, { name: "Max feature KS", color: "var(--MEDIUM)", values: dh.map(d => d.max_feat_ks) }, { name: "JS divergence", color: "var(--LOW)", values: dh.map(d => d.js_div) }])}</div>
      <div id="drNow">${driftTable(mon.drift)}</div></div></div>
    <div class="card"><h2>Bias audit</h2>${bias ? biasCard(bias) : ""}</div>
    <div class="card"><h2>Limitations</h2><ul><li>Trained on a public credit dataset, not Kenyan lender data; amounts are labelled KSh but come from a dataset in its own currency. Re-validate on local data.</li><li><code>loan_grade</code> and <code>loan_int_rate</code> are set by a lender after its own assessment (possible target leakage).</li>
      <li><code>income_stability_proxy</code> is synthetic: the dataset has no M-Pesa or utility data, so the SRS's 50+ engineered features and alternative-data signals are not available.</li><li><b>SHAP stability:</b> explanations for the same borrower can differ slightly after a model update; compliance officers are told when the champion changes.</li></ul></div>`;
  $$("[data-promote]").forEach(b => b.onclick = async () => { try { const r = await post(`/models/${b.dataset.promote}/promote`, {}); toast(`Promoted ${r.champion}`); loadLab(); } catch (e) { if (confirm(e.message + "\n\nForce the promotion anyway? (Recorded in the audit log.)")) { try { await post(`/models/${b.dataset.promote}/promote`, { force: true }); toast("Promoted (forced)"); loadLab(); } catch (e2) { toast(e2.message, "err"); } } } });
  $$("[data-rollback]").forEach(b => b.onclick = async () => { if (!confirm(`Roll scoring back to ${b.dataset.rollback}?`)) return; try { await post(`/models/${b.dataset.rollback}/promote`, { rollback: true }); toast("Rolled back"); loadLab(); } catch (e) { toast(e.message, "err"); } });
  if (ds) $("trRun").onclick = async () => { try { await post("/training/jobs", { include_outcomes: $("trOut").checked }); toast("Training job submitted"); loadLab(); } catch (e) { $("trErr").textContent = e.message; } };
  if ($("drRun")) $("drRun").onclick = async () => { try { await post("/drift/run"); toast("Drift snapshot saved"); loadLab(); } catch (e) { toast(e.message, "err"); } };
  api("/mlflow/runs").catch(() => []).then(runs => {      // loaded after the page is shown so a slow MLflow import never blocks it
    const box = $("mlBox"); if (!box) return;
    box.innerHTML = runs.length ? `<div class="scroll"><table><thead><tr><th>Version</th><th>Champion</th><th>CV AUC</th><th>Test AUC</th><th>P</th><th>R</th><th>F1</th></tr></thead><tbody>${runs.map(r => `<tr><td>${esc(r.version)}</td><td>${esc(r.champion)}</td><td>${r.cv_auc ?? ""}</td><td>${r.test_auc ?? ""}</td><td>${r.precision ?? ""}</td><td>${r.recall ?? ""}</td><td>${r.f1 ?? ""}</td></tr>`).join("")}</tbody></table></div>` : '<p class="note">No MLflow runs yet. Experiment tracking needs <code>mlflow</code> installed (python -m pip install mlflow) and a full (non --quick) training run.</p>';
  });
  clearTimeout(jobTimer);
  if (jobs.some(j => j.status === "running")) jobTimer = setTimeout(() => { if (S.tab === "mdl") loadLab().catch(() => {}); }, 5000);
}
function driftTable(d) {
  const f = d.details.features;
  return `<p class="note">${d.n_live} live assessments · ${d.n_outcomes} outcomes · rolling AUC ${d.rolling_auc ?? "n/a (needs ≥ 30 outcomes with both classes)"}${d.details.auc_degraded ? ' <b class="errtxt">(more than 2% below baseline: retraining triggered)</b>' : ""}${d.details.label_drift ? ` · label drift: observed default rate ${pct(d.details.label_drift.observed)} vs training ${pct(d.details.label_drift.training_rate)} (p=${d.details.label_drift.p_value})` : ""}</p>
    ${f ? `<div class="scroll"><table><thead><tr><th>Feature</th><th>PSI</th><th>KS</th></tr></thead><tbody>${Object.entries(f).map(([k, v]) => `<tr><td>${esc(nice(k))}</td><td class="${v.psi >= 0.25 ? "errtxt" : ""}">${v.psi}</td><td>${v.ks}</td></tr>`).join("")}</tbody></table></div>` : '<p class="note">Feature drift needs at least 30 live assessments.</p>'}`;
}
function biasCard(b) {
  return `<p class="note">Reported for transparency at the operating threshold. Favourable outcome = ${esc(b.favourable_definition)}. Not available in the dataset: ${esc(b.not_available.join(", "))}.</p>
    <div class="kv"><div><b class="${b.passes ? "" : "errtxt"}">${b.age_disparate_impact ?? "–"}</b><span>Age disparate-impact ratio (gate ≥ ${b.age_di_threshold}) · ${b.passes ? "passed" : "FAILED"}</span></div><div><b>${b.age_tpr_gap ?? "–"}</b><span>Age TPR gap (equal opportunity)</span></div></div>
    <div class="scroll"><table>${SLICE_HEAD}<tbody>${sliceRows(b.slices)}</tbody></table></div>`;
}
VIEWS.mdl = loadLab;

// ═════════════ Compliance dashboard ═════════════
const STATUS = { IMPLEMENTED: "Implemented", PARTIAL: "Partial", ORGANISATIONAL: "Organisation action" };
const reqList = items => items.map(x => `<details class="req"><summary><span class="ref">${esc(x.ref)}</span> ${esc(x.title)} <span class="st ${x.status}">${STATUS[x.status]}</span></summary><p><b>Requirement.</b> ${esc(x.requirement)}</p><p><b>How ACRIS meets it.</b> ${esc(x.how)}</p>${x.gap ? `<p><b>Remaining gap.</b> ${esc(x.gap)}</p>` : ""}</details>`).join("");
let exPage = 0;
async function loadCompliance() {
  const root = $("cmp");
  const [c, bias] = await Promise.all([api("/compliance"), api("/bias-audit").catch(() => null)]);
  const all = [...c.eu_ai_act, ...c.dpa_2019], n = s => all.filter(x => x.status === s).length;
  root.innerHTML = `<div class="card"><div class="card-head"><h2>Compliance overview</h2><button class="ghost sm" id="repBtn">Download technical documentation (.md)</button></div><p>${esc(c.classification)}</p><p><b>Intended use.</b> ${esc(c.intended_use)}</p>
      <div class="kv"><div><b>${n("IMPLEMENTED")}</b><span>Implemented in software</span></div><div><b>${n("PARTIAL")}</b><span>Partly met</span></div><div><b>${n("ORGANISATIONAL")}</b><span>Need organisational action</span></div></div><p class="note">${esc(c.disclaimer)}</p></div>
    <div class="card"><h2>Bias audit report (age, home ownership)</h2>${bias ? biasCard(bias) : '<p class="note">Not available for your role.</p>'}</div>
    <div class="card"><div class="card-head"><h2>SHAP explanation log</h2><div class="filters"><input id="exQ" placeholder="Search ref, loan ID or reason" aria-label="Search explanation log"><input id="exF" type="date" aria-label="From date"><input id="exT" type="date" aria-label="To date">
      <select id="exD" aria-label="Final decision"><option value="">All decisions</option><option value="APPROVED">Approved</option><option value="MANUAL_REVIEW">Manual review</option><option value="DECLINED">Declined</option></select></div></div>
      <div class="scroll"><table><thead><tr><th>ID</th><th>Time</th><th>Ref</th><th>Tier</th><th>Recommendation</th><th>Final</th><th>Main reasons</th><th>Model</th><th></th></tr></thead><tbody id="exBody"></tbody></table></div><div class="pager"><button class="ghost sm" id="exPrev">Previous</button><span id="exPage" class="note"></span><button class="ghost sm" id="exNext">Next</button></div></div>
    <div class="card"><h2>EU AI Act: high-risk requirements checklist</h2>${reqList(c.eu_ai_act)}</div><div class="card"><h2>Kenya Data Protection Act, 2019 checklist</h2>${reqList(c.dpa_2019)}</div>
    <div class="grid"><div class="card"><h2>Risk register</h2><div class="scroll"><table><thead><tr><th>Risk</th><th>Mitigation</th><th>Level</th></tr></thead><tbody>${c.risks.map(r => `<tr><td>${esc(r.risk)}</td><td>${esc(r.mitigation)}</td><td>${esc(r.level)}</td></tr>`).join("")}</tbody></table></div></div>
      <div class="card"><h2>DPIA inputs</h2><ul>${c.dpia_inputs.map(x => `<li>${esc(x)}</li>`).join("")}</ul>${can("compliance", "admin") ? '<div class="btns"><button class="ghost" id="auExp">Export audit trail (CSV)</button><button class="ghost" id="rpPdf2">Portfolio report (PDF)</button></div>' : ""}</div></div>`;
  $("repBtn").onclick = () => download("/compliance/report", "ACRIS_compliance_report.md").catch(e => toast(e.message, "err"));
  if ($("auExp")) { $("auExp").onclick = () => download("/audit/export", "acris_audit_log.csv").catch(e => toast(e.message, "err")); $("rpPdf2").onclick = () => download("/reports/portfolio.pdf", "acris_portfolio_report.pdf").catch(e => toast(e.message, "err")); }
  ["exQ"].forEach(i => debounce($(i), () => { exPage = 0; loadExplanations(); })); ["exF", "exT", "exD"].forEach(i => $(i).addEventListener("change", () => { exPage = 0; loadExplanations(); }));
  $("exPrev").onclick = () => { exPage--; loadExplanations(); }; $("exNext").onclick = () => { exPage++; loadExplanations(); };
  loadExplanations();
}
async function loadExplanations() {
  const q = $("exQ").value.trim(), f = $("exF").value, t = $("exT").value, d = $("exD").value;
  const r = await api(`/explanations?limit=10&offset=${exPage * 10}${q ? "&q=" + encodeURIComponent(q) : ""}${f ? "&date_from=" + f : ""}${t ? "&date_to=" + t : ""}${d ? "&decision=" + d : ""}`);
  $("exBody").innerHTML = r.rows.map(x => `<tr><td>#${x.id}</td><td>${when(x.created)}</td><td>${esc(x.applicant_ref || "–")}</td><td>${tag(x.tier)}</td><td>${esc(x.action)}</td><td>${x.final_decision ? DECISION[x.final_decision] : "–"}</td><td class="note">${esc(x.reasons.join("; ") || "–")}</td><td class="note">${esc(x.model_version || "")}</td><td><button class="ghost sm" data-ex="${x.id}">View</button></td></tr>`).join("") || '<tr><td colspan="9" class="note">No explanations match.</td></tr>';
  $("exPage").textContent = r.total ? `${exPage * 10 + 1}–${Math.min((exPage + 1) * 10, r.total)} of ${r.total}` : "";
  $("exPrev").disabled = exPage === 0; $("exNext").disabled = (exPage + 1) * 10 >= r.total;
  $$("#exBody [data-ex]").forEach(b => b.onclick = async () => { try { const x = await api("/predictions/" + b.dataset.ex);
    gdlg(`Explanation for assessment #${x.id}`, `<p>${tag(x.tier)} PD ${pct(x.probability)} · score ${x.credit_score} · model ${esc(x.model_version)}</p>${x.explanation ? driversHtml(x.explanation.drivers) + `<b class="sec">In plain English</b>${listOr(x.explanation.reasons.adverse, "No adverse factors.")}${listOr(x.explanation.reasons.favourable, "")}` : '<p class="note">No explanation stored.</p>'}${x.review_note ? `<p class="note">Officer note (${esc(x.reviewed_by)}): ${esc(x.review_note)}</p>` : ""}`); } catch (e) { toast(e.message, "err"); } });
}
VIEWS.cmp = loadCompliance;

// ═════════════ Administration ═════════════
let aPage = 0, subTab = "aud";
async function loadAdmin() {
  const root = $("adm"), full = can("admin");
  if (!root.dataset.ready) {
    root.dataset.ready = 1;
    root.innerHTML = `<nav class="subtabs" id="subtabs"><button class="stab active" data-sub="aud">${icon("scroll-text")} Audit log</button><button class="stab" data-sub="usr">${icon("users")} Users</button><button class="stab" data-sub="ret">${icon("database")} Data retention</button><button class="stab" data-sub="dsr">${icon("user-round-search")} Data subject requests</button><button class="stab" data-sub="ntf">${icon("bell")} Notifications</button><button class="stab" data-sub="bak">${icon("hard-drive")} Backups &amp; settings</button></nav><div id="subBody"></div>`;
    $$("#subtabs .stab").forEach(b => b.addEventListener("click", () => { subTab = b.dataset.sub; loadAdmin(); }));
  }
  $$("#subtabs .stab").forEach(b => { b.classList.toggle("hide", !full && !["aud", "ret"].includes(b.dataset.sub)); b.classList.toggle("active", b.dataset.sub === subTab); });
  if (!full && !["aud", "ret"].includes(subTab)) subTab = "aud";
  ({ aud: adminAudit, usr: adminUsers, ret: adminRetention, dsr: adminDsr, ntf: adminNotif, bak: adminBackups })[subTab]();
}
VIEWS.adm = loadAdmin;
const body = () => $("subBody");
async function adminAudit() {
  body().innerHTML = `<div class="card"><div class="card-head"><h2>Audit log</h2><div class="filters"><input id="aq" placeholder="Search user or entity" aria-label="Search audit log"><select id="aa" aria-label="Filter by action"><option value="">All actions</option></select>
    <button class="ghost sm" id="aVerify">Verify integrity</button><button class="ghost sm" id="aExport">Export CSV</button></div></div><div id="aStatus" class="verify hide" role="status"></div>
    <div class="scroll tall"><table><thead><tr><th>#</th><th>Time (UTC)</th><th>User</th><th>Action</th><th>Entity</th><th>Detail</th><th>IP</th></tr></thead><tbody id="aBody"></tbody></table></div><div class="pager"><button class="ghost sm" id="aPrev">Previous</button><span id="aPage" class="note"></span><button class="ghost sm" id="aNext">Next</button></div></div>`;
  const load = async () => {
    const a = $("aa").value, q = $("aq").value.trim();
    const d = await api(`/audit?limit=25&offset=${aPage * 25}${a ? "&action=" + encodeURIComponent(a) : ""}${q ? "&q=" + encodeURIComponent(q) : ""}`);
    if ($("aa").options.length <= 1) d.actions.forEach(x => $("aa").add(new Option(x, x)));
    $("aBody").innerHTML = d.rows.map(r => `<tr><td>${r.id}</td><td>${esc(r.ts.slice(0, 19).replace("T", " "))}</td><td>${esc(r.username)}</td><td><span class="pill ${/fail|locked|blocked|override|erase|tamper|rollback/.test(r.action) ? "warnp" : ""}">${esc(r.action)}</span></td><td>${esc(r.entity || "")}</td><td class="note">${esc(JSON.stringify(r.detail))}</td><td>${esc(r.ip || "")}</td></tr>`).join("") || '<tr><td colspan="7" class="note">No entries</td></tr>';
    $("aPage").textContent = d.total ? `${aPage * 25 + 1}–${Math.min((aPage + 1) * 25, d.total)} of ${d.total}` : ""; $("aPrev").disabled = aPage === 0; $("aNext").disabled = (aPage + 1) * 25 >= d.total;
  };
  debounce($("aq"), () => { aPage = 0; load(); }); $("aa").onchange = () => { aPage = 0; load(); }; $("aPrev").onclick = () => { aPage--; load(); }; $("aNext").onclick = () => { aPage++; load(); };
  $("aVerify").onclick = async () => { const r = await api("/audit/verify"), el = $("aStatus"); el.className = "verify " + (r.ok ? "ok" : "bad"); el.textContent = r.ok ? `Integrity verified: ${r.checked} records form an unbroken hash chain.` : `Integrity check FAILED at record #${r.broken_at}: ${r.reason}.`; };
  $("aExport").onclick = () => download("/audit/export", "acris_audit_log.csv").catch(e => toast(e.message, "err"));
  await load();
}
async function adminUsers() {
  const [us, s] = await Promise.all([api("/users"), api("/settings")]);
  body().innerHTML = `<div class="grid"><div class="card"><h2>Users</h2><div class="scroll"><table><thead><tr><th>User</th><th>Role</th><th>Status</th><th>Last login</th><th></th></tr></thead><tbody>${us.map(u => `<tr><td>${esc(u.username)}${u.must_change ? ' <span class="pill sm" title="Must change password">temp pw</span>' : ""}<br><span class="note">${esc(u.email || "no email")}</span></td>
      <td><select data-uid="${u.id}" aria-label="Role for ${esc(u.username)}">${Object.keys(ROLE_LABEL).map(r => `<option value="${r}" ${r === u.role ? "selected" : ""}>${ROLE_LABEL[r]}</option>`).join("")}</select></td>
      <td>${u.locked ? '<span class="pill warnp">Locked</span>' : u.active ? "Active" : '<span class="pill warnp">Disabled</span>'}</td><td>${u.last_login ? when(u.last_login) : "never"}</td>
      <td class="nw">${u.locked ? `<button class="ghost sm" data-unlock="${u.id}">Unlock</button> ` : ""}<button class="ghost sm" data-toggle="${u.id}" data-active="${u.active}">${u.active ? "Disable" : "Enable"}</button> <button class="ghost sm" data-reset="${u.id}">Reset password</button></td></tr>`).join("")}</tbody></table></div></div>
    <div><div class="card"><h2>Create user</h2><label for="nuName">Username</label><input id="nuName" maxlength="30" autocomplete="off"><label for="nuEmail">Email (for alerts and reset codes, optional)</label><input id="nuEmail" type="email" maxlength="100" autocomplete="off">
      <label for="nuPw">Temporary password</label><input id="nuPw" type="text" autocomplete="off" maxlength="100"><label for="nuRole">Role</label><select id="nuRole">${Object.keys(ROLE_LABEL).map(r => `<option value="${r}">${ROLE_LABEL[r]}</option>`).join("")}</select>
      <p class="note">The user must change this password at first login. Accounts lock after 5 consecutive failed sign-ins and an alert is sent to administrators.</p><button class="btn-primary" id="nuBtn">Create user</button><div class="err" id="nuErr" role="alert"></div></div></div></div>`;
  $$("#subBody select[data-uid]").forEach(x => x.onchange = () => uPatch(x.dataset.uid, { role: x.value }));
  $$("[data-unlock]").forEach(b => b.onclick = () => uPatch(b.dataset.unlock, { unlock: true }));
  $$("[data-toggle]").forEach(b => b.onclick = () => uPatch(b.dataset.toggle, { active: b.dataset.active !== "1" && b.dataset.active !== "true" }));
  $$("[data-reset]").forEach(b => b.onclick = async () => { if (!confirm("Generate a temporary password? Their sessions will end.")) return; const r = await uPatch(b.dataset.reset, { reset_password: true }); if (r && r.temporary_password) gdlg("Temporary password", `<p>Share this securely. It is shown once.</p><p><code>${esc(r.temporary_password)}</code></p>`); });
  $("nuBtn").onclick = async () => { $("nuErr").textContent = ""; try { await post("/users", { username: $("nuName").value.trim(), password: $("nuPw").value, role: $("nuRole").value, email: $("nuEmail").value.trim() || null }); toast("User created"); adminUsers(); } catch (e) { $("nuErr").textContent = e.message; } };
}
async function uPatch(id, b) { try { const r = await patch("/users/" + id, b); toast("User updated"); adminUsers(); return r; } catch (e) { toast(e.message, "err"); adminUsers(); } }
async function adminRetention() {
  const r = await api("/retention"), admin = can("admin"), dis = admin ? "" : "disabled";
  body().innerHTML = `<div class="card"><h2>Data retention policy</h2><ul>${r.rules.map(x => `<li>${esc(x)}</li>`).join("")}</ul>
    <div class="row3"><div><label for="rdI">Anonymise raw inputs after (days)</label><input id="rdI" type="number" min="30" max="3650" value="${r.inputs_days}" ${dis}></div><div><label for="rdP">Delete scores and SHAP logs after (days)</label><input id="rdP" type="number" min="30" max="3650" value="${r.predictions_days}" ${dis}></div><div><label for="rdA">Keep audit log for (days)</label><input id="rdA" type="number" min="365" max="3650" value="${r.audit_days}" ${dis}></div></div>
    <div class="kv"><div><b>${r.eligible.inputs}</b><span>Records to anonymise</span></div><div><b>${r.eligible.predictions}</b><span>Records to delete</span></div><div><b>${r.eligible.audit}</b><span>Audit records to delete</span></div><div><b>${r.last_run ? esc(when(r.last_run.at)) : "–"}</b><span>Last purge</span></div></div>
    ${admin ? '<div class="btns"><button class="btn-primary" id="rdSave">Save policy</button><button class="ghost" id="rdRun">Purge expired records now</button></div><div class="err" id="rdErr" role="alert"></div>' : '<p class="note">Read-only for your role.</p>'}</div>`;
  if (admin) {
    $("rdSave").onclick = async () => { try { await put("/retention", { inputs_days: +$("rdI").value, predictions_days: +$("rdP").value, audit_days: +$("rdA").value }); toast("Policy saved"); adminRetention(); } catch (e) { $("rdErr").textContent = e.message; } };
    $("rdRun").onclick = async () => { if (!confirm("Permanently anonymise and delete all records past their retention periods?")) return; try { const x = await post("/retention/run"); toast(`Anonymised ${x.inputs_anonymised}, deleted ${x.predictions_deleted} assessments and ${x.audit_deleted} log records`); adminRetention(); } catch (e) { $("rdErr").textContent = e.message; } };
  }
}
async function adminDsr() {
  body().innerHTML = `<div class="card"><h2>Data subject requests (DPA 2019, s. 26)</h2><p class="note">Find every stored record for an applicant, to answer an access request, or erase them permanently. Both actions are audited; the reference is stored in the log only as a short hash.</p>
    <div class="filters"><input id="dsRef" placeholder="Applicant reference or national ID" maxlength="40" aria-label="Applicant reference or national ID"><label class="check" style="margin:0"><input type="checkbox" id="dsNid"> <span>This is a national ID</span></label><button class="ghost" id="dsFind">Find records</button></div><div id="dsOut"></div></div>`;
  const find = async () => {
    const ref = $("dsRef").value.trim(); if (!ref) return; const q = $("dsNid").checked ? "?nid=true" : "";
    try {
      const d = await api("/dsar/" + encodeURIComponent(ref) + q);
      $("dsOut").innerHTML = d.records.length ? `<p>${d.records.length} record(s) found.</p><div class="btns"><button class="ghost" id="dsDl">Download as JSON</button><button class="danger" id="dsDel">Erase permanently</button></div><div class="scroll"><table><thead><tr><th>ID</th><th>Time</th><th>Tier</th><th>PD</th><th>Decision</th></tr></thead><tbody>${d.records.map(x => `<tr><td>#${x.id}</td><td>${when(x.created)}</td><td>${tag(x.tier)}</td><td>${pct(x.probability)}</td><td>${x.final_decision ? DECISION[x.final_decision] : esc(x.action)}</td></tr>`).join("")}</tbody></table></div>` : '<p class="note">No records found.</p>';
      if (d.records.length) { $("dsDl").onclick = () => saveBlob(new Blob([JSON.stringify(d, null, 2)], { type: "application/json" }), "acris_dsar.json");
        $("dsDel").onclick = async () => { if (!confirm(`Permanently erase ${d.records.length} record(s)? This cannot be undone.`)) return; const r = await api("/dsar/" + encodeURIComponent(ref) + q, { method: "DELETE" }); toast(`Erased ${r.erased} record(s)`); find(); }; }
    } catch (e) { $("dsOut").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  };
  $("dsFind").onclick = find; $("dsRef").onkeydown = e => { if (e.key === "Enter") find(); };
}
async function adminNotif() {
  const n = await api("/notifications");
  body().innerHTML = `<div class="card"><h2>Notification outbox</h2><p class="note">Alert, lock-out, reset-code, drift and job-failure messages. They are emailed when SMTP is configured (<code>ACRIS_SMTP_HOST</code>); otherwise they wait here ("queued").</p>
    <div class="scroll tall"><table><thead><tr><th>Time</th><th>To</th><th>Subject</th><th>Kind</th><th>Status</th><th></th></tr></thead><tbody>${n.map(x => `<tr><td>${when(x.ts)}</td><td>${esc(x.to_addr)}</td><td>${esc(x.subject)}</td><td>${esc(x.kind)}</td><td class="note">${esc(x.status)}</td><td><button class="ghost sm" data-nb="${x.id}">Read</button></td></tr>`).join("") || '<tr><td colspan="6" class="note">Empty</td></tr>'}</tbody></table></div></div>`;
  $$("[data-nb]").forEach(b => b.onclick = () => { const x = n.find(y => y.id == b.dataset.nb); gdlg(x.subject, `<pre class="msg">${esc(x.body)}</pre>`); });
}
async function adminBackups() {
  const [bk, s] = await Promise.all([api("/backups"), api("/settings")]);
  body().innerHTML = `<div class="grid"><div class="card"><div class="card-head"><h2>Encrypted backups</h2><button class="btn-primary sm" id="bkNow">Back up now</button></div><p class="note">AES-256-GCM encrypted JSON of all tables, kept for the last 14 backups. The nightly job makes one automatically (RPO 24 h). Restore with <code>python restore_backup.py FILE</code> while the app is stopped.</p>
      <div class="scroll"><table><thead><tr><th>File</th><th>Size</th><th>Created</th></tr></thead><tbody>${bk.map(b => `<tr><td>${esc(b.file)}</td><td>${(b.bytes / 1024).toFixed(1)} KB</td><td>${when(b.modified)}</td></tr>`).join("") || '<tr><td colspan="3" class="note">No backups yet</td></tr>'}</tbody></table></div></div>
    <div class="card"><h2>System settings</h2><label class="check"><input type="checkbox" id="sReg" ${s.registration_open ? "checked" : ""}> <span>Allow self-registration as a credit officer (off by default)</span></label>
      <label class="check"><input type="checkbox" id="sRet" ${s.auto_retrain_monthly ? "checked" : ""}> <span>Start a monthly challenger training job automatically (never promoted without approval)</span></label>
      <label class="check"><input type="checkbox" id="sOut" ${s.simulate_bureau_outage ? "checked" : ""}> <span>Simulate a credit-bureau outage (demonstrates graceful degradation and the circuit breaker)</span></label>
      <div class="btns"><button class="ghost" id="ngRun">Run nightly pipeline now</button></div><p class="note">The nightly pipeline: re-score active loans (early warning), drift snapshot, backup, retention purge, monthly retraining check.</p></div></div>`;
  $("bkNow").onclick = async () => { try { await post("/backups"); toast("Backup created"); adminBackups(); } catch (e) { toast(e.message, "err"); } };
  const sv = async () => { try { await put("/settings", { registration_open: $("sReg").checked, auto_retrain_monthly: $("sRet").checked, simulate_bureau_outage: $("sOut").checked }); toast("Settings saved"); } catch (e) { toast(e.message, "err"); } };
  ["sReg", "sRet", "sOut"].forEach(i => $(i).onchange = sv);
  $("ngRun").onclick = async () => { try { const r = await post("/nightly/run"); toast(r.failures.length ? "Pipeline finished with failures: " + r.failures.join("; ") : "Nightly pipeline completed", r.failures.length ? "err" : "ok"); adminBackups(); } catch (e) { toast(e.message, "err"); } };
}
