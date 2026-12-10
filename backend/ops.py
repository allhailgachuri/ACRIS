"""Operations: model registry + champion-challenger, training jobs, early-warning re-scoring and alerts, drift monitoring,
retention, encrypted backups, reports, nightly scheduler, Prometheus metrics (SRS FR-04/06/07, SDS 3.6/3.7)."""
import os, io, json, gzip, time, threading, csv
from datetime import datetime, timezone
import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field
from typing import Optional, Literal
import db, ml
from core import *

router = APIRouter()
BACKUP_DIR = os.environ.get("ACRIS_BACKUP_DIR", os.path.join(BASE, "backups"))
NIGHTLY_HOUR = int(os.environ.get("ACRIS_NIGHTLY_HOUR", "2"))
RANK = {"NORMAL": 0, "WATCH": 1, "WARNING": 2, "CRITICAL": 3}
TRAIN_LOCK = threading.Lock()
TABLES = ["users", "predictions", "audit", "settings", "alerts", "notifications", "jobs", "model_versions", "drift_snapshots"]


# ── Jobs ─────────────────────────────────────────────────────────────────────
def job_start(kind, by=None, params=None):
    with db.db() as c:
        return c.insert("INSERT INTO jobs(kind,status,created,started,created_by,params) VALUES(?,?,?,?,?,?)", (kind, "running", now(), now(), by, json.dumps(params or {})))


def job_finish(jid, status, result):
    with db.db() as c:
        c.execute("UPDATE jobs SET status=?, finished=?, result=? WHERE id=?", (status, now(), json.dumps(result, default=str), jid))


def job_progress(jid, line):
    with db.db() as c:
        r = c.execute("SELECT result FROM jobs WHERE id=?", (jid,)).fetchone()
        cur = json.loads(r["result"]) if r and r["result"] else {"log": []}
        cur.setdefault("log", []).append(line)
        c.execute("UPDATE jobs SET result=? WHERE id=?", (json.dumps(cur), jid))


# ── Model registry (champion / challenger) ───────────────────────────────────
def next_prefix():
    with db.db() as c:
        n = c.execute("SELECT COUNT(*) AS n FROM model_versions").fetchone()["n"]
    return f"{ml.APP_VERSION.split('.')[0]}.{n + 1}"


def register(art, status, notes=""):
    m = art["metrics"]
    with db.db() as c:
        c.insert("INSERT INTO model_versions(version,created,algorithm,auc,cv_auc,status,path,trigger,notes) VALUES(?,?,?,?,?,?,?,?,?)",
                 (art["version"], m["trained_at"], m["champion"], m["auc"], m["cv"]["mean"], status, os.path.basename(art["path"]), m.get("trigger"), notes))


def art_path(row):
    return os.path.join(ml.MODEL_DIR, row["path"])


def warm(art):
    row = {"person_age": 30, "person_income": 60000.0, "person_home_ownership": "RENT", "person_emp_length": 5.0, "loan_intent": "PERSONAL", "loan_grade": "B",
           "loan_amnt": 10000.0, "loan_int_rate": 11.0, "cb_person_default_on_file": "N", "cb_person_cred_hist_length": 4}
    X, _ = ml.score_rows([row], art)
    ml.explain(X, art)


def startup():
    with db.db() as c:
        row = c.execute("SELECT * FROM model_versions WHERE status='champion'").fetchone()
    art = None
    if row and os.path.exists(art_path(row)):
        art = ml.load_art(art_path(row))
    if art is None:
        art = ml.train(version=next_prefix(), trigger="initial", log=print)
        with db.db() as c:
            c.execute("UPDATE model_versions SET status='archived' WHERE status='champion'")
        register(art, "champion", "Initial champion")
    S.art = art
    warm(art)


def list_versions():
    with db.db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM model_versions ORDER BY id DESC").fetchall()]


def promote(version, user, request=None, rollback=False, force=False):
    with db.db() as c:
        row = c.execute("SELECT * FROM model_versions WHERE version=?", (version,)).fetchone()
    if not row:
        raise HTTPException(404, "Model version not found")
    if row["status"] == "champion":
        raise HTTPException(409, "This version is already the champion.")
    if not os.path.exists(art_path(row)):
        raise HTTPException(410, "The model file for this version is missing.")
    art = ml.load_art(art_path(row))
    test = None
    if not rollback:
        champ, yt = S.art, art["y_test"]
        if len(yt) != len(champ["y_test"]) or not np.array_equal(yt, champ["y_test"]):
            raise HTTPException(409, "The challenger was not evaluated on the same test split as the champion.")
        test = ml.delong_test(yt, champ["test_pred"], art["test_pred"])
        better = test["auc_b"] > test["auc_a"] and test["p_value"] < 0.05
        test["significant_improvement"] = bool(better)
        if not better and not force:
            raise HTTPException(409, f"Promotion refused: the challenger's AUC ({test['auc_b']:.4f}) is not a statistically significant improvement over the champion ({test['auc_a']:.4f}; DeLong p = {test['p_value']:.3f}).")
    with db.db() as c:
        c.execute("UPDATE model_versions SET status='archived' WHERE status='champion'")
        c.execute("UPDATE model_versions SET status='champion', promotion=? WHERE version=?", (json.dumps({"by": user["username"], "at": now(), "rollback": rollback, "forced": force, "delong": test}), version))
    S.art = art
    warm(art)
    audit("model_rollback" if rollback else "model_promote", user, {"version": version, "delong": test, "forced": force}, entity=f"model:{version}", request=request)
    notify_role("data_scientist", f"ACRIS model {'rolled back to' if rollback else 'promoted:'} {version}", f"{user['username']} set {version} as the champion. Scoring now uses this version.", "model")
    return {"champion": version, "delong": test}


# ── Training jobs (FR-04, FR-07) ─────────────────────────────────────────────
def outcomes_frame():
    with db.db() as c:
        rows = c.execute("SELECT inputs, outcome FROM predictions WHERE outcome IS NOT NULL").fetchall()
    recs = []
    for r in rows:
        d = json.loads(dec(r["inputs"]) or "{}")
        if not all(k in d for k in ml.RAW_NUM + ["person_home_ownership", "loan_intent", "loan_grade", "cb_person_default_on_file"]):
            continue
        d = {k: d[k] for k in ml.RAW_NUM + ["person_home_ownership", "loan_intent", "loan_grade", "cb_person_default_on_file"]}
        d["loan_percent_income"] = round(d["loan_amnt"] / d["person_income"], 2)
        d["loan_status"] = 1 if r["outcome"] == "DEFAULTED" else 0
        recs.append(d)
    return pd.DataFrame(recs)


def _run_training(jid, include, trigger, by):
    ok = TRAIN_LOCK.acquire(blocking=False)
    if not ok:
        job_finish(jid, "failed", {"error": "Another training job is running."})
        return
    try:
        extra = outcomes_frame() if include else None
        art = ml.train(extra=extra, version=next_prefix(), trigger=trigger, log=lambda s: job_progress(jid, s))
        register(art, "challenger", f"Trained by {by} ({trigger}); {art['metrics']['n_extra_outcomes']} logged outcomes included")
        m = art["metrics"]
        delong = ml.delong_test(art["y_test"], S.art["test_pred"], art["test_pred"]) if np.array_equal(art["y_test"], S.art["y_test"]) else None
        better = bool(delong and delong["auc_b"] > delong["auc_a"] and delong["p_value"] < 0.05)
        rec = "Promote: statistically significant improvement (DeLong p < 0.05)." if better else "Keep the current champion: no statistically significant improvement."
        job_finish(jid, "done", {"version": art["version"], "champion": m["champion"], "auc": m["auc"], "cv": m["cv"]["mean"], "delong": delong, "recommendation": rec,
                                 "seconds": m["training_seconds"], "log": ["finished"]})
        notify_role("data_scientist", f"ACRIS training finished: {art['version']}", f"Challenger {art['version']} ({m['champion']}) test AUC {m['auc']}. {rec}", "model")
        audit("training_finished", None, {"version": art["version"], "auc": m["auc"], "trigger": trigger}, entity=f"job:{jid}", username=by or "system")
    except Exception as e:
        job_finish(jid, "failed", {"error": str(e)[:300]})
        notify_role("data_scientist", "ACRIS training job failed", f"Job {jid} failed: {str(e)[:300]}", "failure")
        notify_role("admin", "ACRIS training job failed", f"Job {jid} failed: {str(e)[:300]}", "failure")
    finally:
        TRAIN_LOCK.release()


def submit_training(by, include_outcomes=True, trigger="manual", note=""):
    with db.db() as c:
        running = c.execute("SELECT id FROM jobs WHERE kind='training' AND status IN ('running','queued')").fetchone()
    if running:
        raise HTTPException(409, "A training job is already running.")
    jid = job_start("training", by, {"include_outcomes": include_outcomes, "trigger": trigger, "note": note})
    threading.Thread(target=_run_training, args=(jid, include_outcomes, trigger, by), daemon=True).start()
    return jid


# ── Early warning (FR-06) ────────────────────────────────────────────────────
def level_of(p):
    return ml.ALERT_OF[ml.tier_of_pd(p)]


def _evaluate(ids=None, scenario=None, persist=True):
    scenario = scenario or {}
    with db.db() as c:
        sql = SELECT_P + "WHERE p.final_decision='APPROVED' AND p.outcome IS NULL"
        rows = c.execute(sql + (" AND p.id IN (%s)" % ",".join("?" * len(ids)) if ids else ""), list(ids or [])).fetchall()
    loans, rws = [], []
    for r in rows:
        d = json.loads(dec(r["inputs"]) or "{}")
        if not all(k in d for k in ml.RAW_NUM + ["person_home_ownership", "loan_intent", "loan_grade", "cb_person_default_on_file"]):
            continue
        row = {k: d[k] for k in ml.RAW_NUM + ["person_home_ownership", "loan_intent", "loan_grade", "cb_person_default_on_file"]}
        row["person_income"] = max(1.0, row["person_income"] * (1 + float(scenario.get("income_shock", 0))))
        row["loan_int_rate"] = min(40.0, max(0.0, row["loan_int_rate"] + float(scenario.get("rate_shock", 0))))
        loans.append(dict(r)); rws.append(row)
    summary = {"loans": len(loans), "by_level": {k: 0 for k in RANK}, "new_alerts": 0, "escalations": 0, "auto_resolved": 0, "transitions": [], "scenario": scenario or None}
    if not loans:
        return summary
    X, pds = ml.score_rows(rws, S.art)
    bases, sv = ml.contribs_merged(X, S.art)
    ts = now()
    for n, (r, p) in enumerate(zip(loans, pds)):
        p = float(p)
        new, prev = level_of(p), r["alert_level"]
        summary["by_level"][new] += 1
        if prev and prev != new:
            summary["transitions"].append({"id": r["id"], "ref": r["applicant_ref"], "from": prev, "to": new, "pd": round(p, 4)})
        if RANK[new] >= 2 and RANK[new] > RANK.get(prev or "NORMAL", 0):
            summary["new_alerts"] += 1
            summary["escalations"] += 1 if prev else 0
        if not persist:
            continue
        with db.db() as c:
            c.execute("UPDATE predictions SET last_pd=?, alert_level=?, last_scored=? WHERE id=?", (p, new, ts, r["id"]))
            open_a = c.execute("SELECT id, level FROM alerts WHERE prediction_id=? AND status<>'Resolved'", (r["id"],)).fetchall()
            if RANK[new] >= 2 and RANK[new] > RANK.get(prev or "NORMAL", 0) and not any(a["level"] == new for a in open_a):
                dr = sorted(zip(bases, sv[n]), key=lambda kv: -abs(kv[1]))[:8]
                drivers = [{"feature": k, "impact": round(float(v), 3)} for k, v in dr]
                reasons = ml.reason_codes([{"feature": d["feature"], "impact": d["impact"]} for d in drivers], n=3)["adverse"]
                for a in open_a:
                    c.execute("UPDATE alerts SET status='Resolved', resolved_at=?, resolved_by='system', note='Superseded by a higher-level alert' WHERE id=?", (ts, a["id"]))
                c.insert("INSERT INTO alerts(prediction_id,created,level,prev_level,pd,status,action,drivers) VALUES(?,?,?,?,?,?,?,?)",
                         (r["id"], ts, new, prev or "NORMAL", p, "Open", ml.ALERT_ACTION[new], json.dumps({"reasons": reasons, "drivers": drivers})))
                new_alert = True
            else:
                new_alert = False
                if RANK[new] < 2:
                    for a in open_a:
                        c.execute("UPDATE alerts SET status='Resolved', resolved_at=?, resolved_by='system', note='Risk fell below the WARNING level' WHERE id=?", (ts, a["id"]))
                    summary["auto_resolved"] += len(open_a)
        if new_alert:
            body = (f"Loan #{r['id']} (ref {r['applicant_ref'] or 'n/a'}) is now {new}: PD {p:.1%}. {ml.ALERT_ACTION[new]}.\nMain factors: " + "; ".join(reasons[:3]) if reasons else
                    f"Loan #{r['id']} is now {new}: PD {p:.1%}. {ml.ALERT_ACTION[new]}.")
            notify_role("officer", f"ACRIS {new} alert: loan #{r['id']}", body, "alert", user_id=r["user_id"])
            if new == "CRITICAL":
                notify_role("risk_manager", f"ACRIS CRITICAL alert: loan #{r['id']}", body, "alert")
    return summary


def evaluate_loan(pid):
    try:
        return _evaluate(ids=[pid])
    except Exception as e:
        print("evaluate_loan failed:", e)


def run_early_warning(user=None, request=None, trigger="manual"):
    t0 = time.perf_counter()
    jid = job_start("early_warning", user["username"] if user else "scheduler", {"trigger": trigger})
    try:
        s = _evaluate()
        s["seconds"] = round(time.perf_counter() - t0, 2)
        job_finish(jid, "done", s)
        audit("early_warning_run", user, {k: s[k] for k in ("loans", "new_alerts", "auto_resolved")}, entity=f"job:{jid}", request=request)
        return s
    except Exception as e:
        job_finish(jid, "failed", {"error": str(e)[:300]})
        raise


# ── Drift monitoring (FR-07) ─────────────────────────────────────────────────
def compute_drift(persist=True, trigger_retrain=True, user=None):
    from sklearn.metrics import roc_auc_score
    from scipy import stats
    art = S.art
    with db.db() as c:
        rows = c.execute("SELECT probability, inputs, outcome FROM predictions ORDER BY id DESC LIMIT 1000").fetchall()
    pds = [r["probability"] for r in rows]
    live = []
    for r in rows:
        d = json.loads(dec(r["inputs"]) or "{}")
        if all(k in d for k in ml.RAW_NUM):
            d["loan_percent_income"] = round(d["loan_amnt"] / d["person_income"], 2)
            live.append(d)
    ref = art["metrics"]["reference_pd"]
    snap = {"ts": now(), "n_live": len(pds), "score_psi": None, "js_div": None, "max_feat_psi": None, "max_feat_ks": None, "label_rate": None, "n_outcomes": 0,
            "rolling_auc": None, "details": {}, "retrain_triggered": 0}
    if len(pds) >= 30:
        v, cur = ml.psi(pds, ref["props"], ref["bins"])
        snap.update(score_psi=round(v, 4), js_div=round(ml.js_divergence(pds, ref["props"], ref["bins"]), 4))
        snap["details"]["score_distribution"] = {"reference": ref["props"], "current": cur, "bins": ref["bins"]}
    if len(live) >= 30:
        f = ml.feature_psi_ks(art["ref"], live)
        snap["details"]["features"] = f
        if f:
            snap["max_feat_psi"] = max(x["psi"] for x in f.values())
            snap["max_feat_ks"] = max(x["ks"] for x in f.values())
    lab = [(r["probability"], 1 if r["outcome"] == "DEFAULTED" else 0) for r in rows if r["outcome"]]
    snap["n_outcomes"] = len(lab)
    if lab:
        y = np.array([l[1] for l in lab]); pp = np.array([l[0] for l in lab])
        snap["label_rate"] = round(float(y.mean()), 4)
        base = art["metrics"]["base_default_rate"]
        if len(y) >= 30:
            z = (y.mean() - base) / np.sqrt(base * (1 - base) / len(y))
            snap["details"]["label_drift"] = {"observed": round(float(y.mean()), 4), "training_rate": base, "p_value": round(float(2 * stats.norm.sf(abs(z))), 4)}
        if len(y) >= 30 and 0 < y.sum() < len(y):
            snap["rolling_auc"] = round(float(roc_auc_score(y, pp)), 4)
    base_auc = art["test_auc"]
    degraded = snap["rolling_auc"] is not None and snap["rolling_auc"] < base_auc * 0.98
    snap["details"].update(baseline_auc=base_auc, auc_drop_pct=round((1 - snap["rolling_auc"] / base_auc) * 100, 2) if snap["rolling_auc"] else None, auc_degraded=bool(degraded))
    if degraded and trigger_retrain and persist:
        try:
            jid = submit_training("scheduler", True, "drift", "Automatic: rolling AUC-ROC fell more than 2% below baseline")
            snap["retrain_triggered"] = 1
            notify_role("data_scientist", "ACRIS drift alert: retraining started", f"Rolling AUC-ROC {snap['rolling_auc']} is more than 2% below the baseline {base_auc}. Challenger training job {jid} was started; promotion needs a significant DeLong improvement and your approval.", "drift")
        except HTTPException:
            pass
    if persist:
        with db.db() as c:
            c.insert("INSERT INTO drift_snapshots(ts,n_live,score_psi,js_div,max_feat_psi,max_feat_ks,label_rate,n_outcomes,rolling_auc,details,retrain_triggered) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                     (snap["ts"], snap["n_live"], snap["score_psi"], snap["js_div"], snap["max_feat_psi"], snap["max_feat_ks"], snap["label_rate"], snap["n_outcomes"], snap["rolling_auc"], json.dumps(snap["details"]), snap["retrain_triggered"]))
        if (snap["score_psi"] or 0) > 0.25 or (snap["max_feat_psi"] or 0) > 0.25:
            notify_role("data_scientist", "ACRIS drift alert: significant distribution shift", f"Score PSI {snap['score_psi']}, max feature PSI {snap['max_feat_psi']} exceed 0.25.", "drift")
    return snap


# ── Retention (SRS 3.2.5: raw data 5 years, predictions and explanations 7 years) ──
def retention_days():
    return {"inputs": int(get_setting("retention_inputs_days")), "predictions": int(get_setting("retention_predictions_days")), "audit": int(get_setting("retention_audit_days"))}


def retention_counts():
    d = retention_days()
    with db.db() as c:
        return {"inputs": c.execute("SELECT COUNT(*) AS n FROM predictions WHERE created<? AND COALESCE(applicant_ref,'')<>'ANONYMISED'", (ago(d["inputs"]),)).fetchone()["n"],
                "predictions": c.execute("SELECT COUNT(*) AS n FROM predictions WHERE created<?", (ago(d["predictions"]),)).fetchone()["n"],
                "audit": c.execute("SELECT COUNT(*) AS n FROM audit WHERE ts<?", (ago(d["audit"]),)).fetchone()["n"]}


def retention_info():
    d, last = retention_days(), get_setting("retention_last_run")
    return {"inputs_days": d["inputs"], "predictions_days": d["predictions"], "audit_days": d["audit"], "eligible": retention_counts(), "last_run": json.loads(last) if last else None,
            "rules": ["Raw borrower inputs and the applicant reference are anonymised once older than the raw-data period (default 5 years).",
                      "Scores, tiers, decisions and SHAP explanation logs are deleted after the prediction-log period (default 7 years).",
                      "Audit records are kept for the audit period; the hash chain stays verifiable after purging.",
                      "Purges run at every start-up, nightly, and on demand, and are themselves audited.",
                      "Applicant data can be exported or erased at any time through a data-subject request."]}


def run_retention(user=None, request=None):
    d = retention_days()
    with db.db(immediate=True) as c:
        anon = c.execute("UPDATE predictions SET inputs=?, applicant_ref='ANONYMISED' WHERE created<? AND COALESCE(applicant_ref,'')<>'ANONYMISED'", (enc("{}"), ago(d["inputs"]))).rowcount
        old = [r["id"] for r in c.execute("SELECT id FROM predictions WHERE created<?", (ago(d["predictions"]),)).fetchall()]
        for i in old:
            c.execute("DELETE FROM alerts WHERE prediction_id=?", (i,))
        pdel = c.execute("DELETE FROM predictions WHERE created<?", (ago(d["predictions"]),)).rowcount
        last = c.execute("SELECT id,hash FROM audit WHERE ts<? ORDER BY id DESC LIMIT 1", (ago(d["audit"]),)).fetchone()
        adel = 0
        if last:
            adel = c.execute("DELETE FROM audit WHERE id<=?", (last["id"],)).rowcount
            put_setting(c, "audit_anchor", last["hash"])
        c.execute("DELETE FROM notifications WHERE ts<?", (ago(90),))
        res = {"inputs_anonymised": anon, "predictions_deleted": pdel, "audit_deleted": adel, "at": now()}
        put_setting(c, "retention_last_run", json.dumps(res))
    audit("retention_purge", user, {**res, **{f"{k}_days": v for k, v in d.items()}}, request=request)
    return res


# ── Encrypted backups (SRS 3.2.5: daily, RPO 24h) ────────────────────────────
def make_backup(user=None, request=None):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    dump = {}
    with db.db() as c:
        for t in TABLES:
            dump[t] = [dict(r) for r in c.execute(f"SELECT * FROM {t}").fetchall()]
    raw = gzip.compress(json.dumps(dump, default=str).encode())
    nonce = os.urandom(12)
    blob = b"ACRISBK1" + nonce + AESGCM(DATA_KEY).encrypt(nonce, raw, None)
    name = f"acris_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}.bak"
    with open(os.path.join(BACKUP_DIR, name), "wb") as f:
        f.write(blob)
    files = sorted(f for f in os.listdir(BACKUP_DIR) if f.endswith(".bak"))
    for old in files[:-14]:
        os.remove(os.path.join(BACKUP_DIR, old))
    audit("backup", user, {"file": name, "rows": {t: len(v) for t, v in dump.items()}}, request=request)
    return {"file": name, "bytes": len(blob), "rows": {t: len(v) for t, v in dump.items()}}


def read_backup(path):
    blob = open(path, "rb").read()
    if blob[:8] != b"ACRISBK1":
        raise ValueError("Not an ACRIS backup")
    return json.loads(gzip.decompress(AESGCM(DATA_KEY).decrypt(blob[8:20], blob[20:], None)))


def restore_backup(path):
    """Replace all tables with the backup's contents (run with the app stopped)."""
    dump = read_backup(path)
    db.init_schema()
    with db.db(immediate=True) as c:
        for t in reversed(TABLES):
            c.execute(f"DELETE FROM {t}")
        for t in TABLES:
            for r in dump.get(t, []):
                cols = list(r.keys())
                c.execute(f"INSERT INTO {t}({','.join(cols)}) VALUES({','.join('?' * len(cols))})", [r[k] for k in cols])
        if db.IS_PG:
            for t in TABLES:
                if t != "settings":
                    c.execute(f"SELECT setval(pg_get_serial_sequence('{t}','id'), COALESCE((SELECT MAX(id) FROM {t}),1))")
    return {t: len(v) for t, v in dump.items()}


def list_backups():
    if not os.path.isdir(BACKUP_DIR):
        return []
    return [{"file": f, "bytes": os.path.getsize(os.path.join(BACKUP_DIR, f)), "modified": datetime.fromtimestamp(os.path.getmtime(os.path.join(BACKUP_DIR, f)), timezone.utc).isoformat(timespec="seconds")}
            for f in sorted(os.listdir(BACKUP_DIR), reverse=True) if f.endswith(".bak")]


# ── Scheduler: nightly batch (early warning + drift + backup + retention + monthly retrain) ──
def nightly(user=None, trigger="scheduler"):
    jid = job_start("nightly", user["username"] if user else "scheduler", {"trigger": trigger})
    res, failures = {}, []
    for name, fn in [("early_warning", lambda: run_early_warning(user, trigger=trigger)), ("drift", lambda: compute_drift(True, True, user)), ("backup", lambda: make_backup(user)),
                     ("retention", lambda: run_retention(user))]:
        try:
            r = fn()
            res[name] = {k: r[k] for k in list(r)[:6] if k != "details"} if isinstance(r, dict) else "ok"
        except Exception as e:
            failures.append(f"{name}: {str(e)[:120]}")
    try:
        if get_setting("auto_retrain_monthly") == "1":
            with db.db() as c:
                last = c.execute("SELECT MAX(created) AS t FROM model_versions").fetchone()["t"]
            if not last or last < ago(30):
                submit_training("scheduler", True, "monthly", "Scheduled monthly retraining (challenger only)")
                res["monthly_retrain"] = "started"
    except HTTPException:
        pass
    job_finish(jid, "failed" if failures else "done", {"results": res, "failures": failures})
    if failures:
        msg = "The nightly ACRIS pipeline reported failures:\n" + "\n".join(failures)
        notify_role("data_scientist", "ACRIS nightly pipeline failed", msg, "failure")
        notify_role("admin", "ACRIS nightly pipeline failed", msg, "failure")
    return {"results": res, "failures": failures}


def _scheduler():
    while True:
        time.sleep(60)
        try:
            t = datetime.now()
            today = t.strftime("%Y-%m-%d")
            if t.hour == NIGHTLY_HOUR and get_setting("last_nightly", "") != today:
                with db.db() as c:      # atomic claim so that only one worker/process runs the nightly pipeline
                    put_setting(c, "last_nightly", "") if setting(c, "last_nightly") is None else None
                    claimed = c.execute("UPDATE settings SET value=? WHERE key='last_nightly' AND value<>?", (today, today)).rowcount
                if claimed:
                    nightly()
        except Exception as e:
            print("scheduler error:", e)


def start_scheduler():
    threading.Thread(target=_scheduler, daemon=True, name="acris-scheduler").start()


# ── Prometheus ───────────────────────────────────────────────────────────────
def prometheus(reqs):
    lat = sorted(S.lat)
    out = ["# TYPE acris_requests_total counter"] + [f'acris_requests_total{{group="{k}"}} {v}' for k, v in sorted(reqs.items())]
    if lat:
        out += ["# TYPE acris_scoring_latency_ms summary", f'acris_scoring_latency_ms{{quantile="0.5"}} {np.percentile(lat, 50):.2f}', f'acris_scoring_latency_ms{{quantile="0.95"}} {np.percentile(lat, 95):.2f}']
    with db.db() as c:
        npred = c.execute("SELECT COUNT(*) AS n FROM predictions").fetchone()["n"]
        nopen = c.execute("SELECT COUNT(*) AS n FROM alerts WHERE status<>'Resolved'").fetchone()["n"]
        d = c.execute("SELECT score_psi FROM drift_snapshots ORDER BY id DESC LIMIT 1").fetchone()
    out += ["# TYPE acris_predictions_total gauge", f"acris_predictions_total {npred}", "# TYPE acris_open_alerts gauge", f"acris_open_alerts {nopen}",
            "# TYPE acris_model_auc gauge", f"acris_model_auc {S.art['test_auc']}"]
    if d and d["score_psi"] is not None:
        out += ["# TYPE acris_score_psi gauge", f"acris_score_psi {d['score_psi']}"]
    return "\n".join(out) + "\n"


# ══════════════════════════ API routes ══════════════════════════
class ThresholdsIn(BaseModel):
    watch: float = Field(gt=0, lt=1)
    warning: float = Field(gt=0, lt=1)
    critical: float = Field(gt=0, lt=1)


class ScenarioIn(BaseModel):
    income_shock: float = Field(default=0.0, ge=-0.9, le=1.0)
    rate_shock: float = Field(default=0.0, ge=-10, le=20)


class TrainIn(BaseModel):
    include_outcomes: bool = True
    note: str = Field(default="", max_length=200)


class PromoteIn(BaseModel):
    rollback: bool = False
    force: bool = False


class NoteIn(BaseModel):
    note: str = Field(default="", max_length=300)


@router.get("/api/thresholds")
def thresholds_get(u=Depends(require())):
    t = ml.get_thresholds()
    return {"watch": t[0], "warning": t[1], "critical": t[2], "defaults": ml.DEFAULT_THRESHOLDS, "actions": ml.ALERT_ACTION}


@router.put("/api/thresholds")
def thresholds_put(t: ThresholdsIn, request: Request, u=Depends(require("risk_manager", "admin"))):
    try:
        ml.set_thresholds([t.watch, t.warning, t.critical])
    except ValueError as e:
        raise HTTPException(422, str(e))
    with db.db() as c:
        put_setting(c, "thresholds", f"{t.watch},{t.warning},{t.critical}")
    audit("thresholds_change", u, t.model_dump(), request=request)
    return thresholds_get(u)


@router.get("/api/portfolio")
def portfolio(u=Depends(require())):
    _, rows = query_rows(u, 5000)
    counts = {t: sum(r["tier"] == t for r in rows) for t in ml.TIER_NAMES}
    flagged = [r for r in rows if r["tier"] in ("HIGH", "VERY_HIGH")][:25]
    reviewed = [r for r in rows if r["final_decision"]]
    overrides = [r for r in reviewed if r["final_decision"] != r["decision"] and r["final_decision"] != "MANUAL_REVIEW"]
    pending = [r for r in rows if r["tier"] in ("HIGH", "VERY_HIGH") and not r["final_decision"]]
    intents = sorted({r["inputs"].get("loan_intent") for r in rows if r["inputs"].get("loan_intent")})
    heat = [{"intent": i, **{t: {"n": 0, "exposure": 0.0} for t in ml.TIER_NAMES}} for i in intents]
    hmap = {h["intent"]: h for h in heat}
    for r in rows:
        i = r["inputs"].get("loan_intent")
        if i:
            hmap[i][r["tier"]]["n"] += 1
            hmap[i][r["tier"]]["exposure"] += float(r["inputs"].get("loan_amnt") or 0)
    active = [r for r in rows if r["final_decision"] == "APPROVED" and not r["outcome"]]
    levels = {k: sum(1 for r in active if r["alert_level"] == k) for k in RANK}
    closed = [r for r in rows if r["outcome"]]
    defaulted = [r for r in closed if r["outcome"] == "DEFAULTED"]
    flagged_closed = [r for r in closed if r["alert_level"] in ("WARNING", "CRITICAL")]
    return {"total": len(rows), "counts": counts, "flagged": flagged, "pending_review": len(pending), "reviewed": len(reviewed), "avg_pd": round(sum(r["probability"] for r in rows) / len(rows), 4) if rows else None,
            "override_rate": round(len(overrides) / len(reviewed), 4) if reviewed else None, "heatmap": heat, "active_loans": len(active), "active_exposure": round(sum(float(r["inputs"].get("loan_amnt") or 0) for r in active)),
            "alert_levels": levels, "npl_rate": round(len(defaulted) / len(closed), 4) if closed else None, "n_outcomes": len(closed),
            "alert_accuracy": round(sum(1 for r in flagged_closed if r["outcome"] == "DEFAULTED") / len(flagged_closed), 4) if flagged_closed else None,
            "alert_capture": round(sum(1 for r in defaulted if r["alert_level"] in ("WARNING", "CRITICAL")) / len(defaulted), 4) if defaulted else None}


@router.get("/api/monitoring")
def monitoring(u=Depends(require())):
    lat = sorted(S.lat)
    latency = {"n": len(lat), "target_ms": ml.TARGETS["latency_ms"]}
    if lat:
        latency.update(p50=round(float(np.percentile(lat, 50)), 1), p95=round(float(np.percentile(lat, 95)), 1), max=round(lat[-1], 1), within_target=bool(np.percentile(lat, 95) < 100))
    with db.db() as c:
        v24 = c.execute("SELECT COUNT(*) AS n FROM predictions WHERE created>?", (ago(1),)).fetchone()["n"]
        last = c.execute("SELECT * FROM drift_snapshots ORDER BY id DESC LIMIT 1").fetchone()
    try:
        snap = compute_drift(persist=False, trigger_retrain=False)
    except Exception as e:      # a drift-calculation problem must never blank the dashboards
        print("Drift calculation failed:", type(e).__name__, e, flush=True)
        snap = {"ts": now(), "n_live": 0, "score_psi": None, "js_div": None, "max_feat_psi": None, "max_feat_ks": None, "label_rate": None, "n_outcomes": 0,
                "rolling_auc": None, "details": {"error": f"{type(e).__name__}: {str(e)[:120]}"}, "retrain_triggered": 0}
    ref = S.art["metrics"]["reference_pd"]
    sd = snap["details"].get("score_distribution", {})
    return {"latency": latency, "volume_24h": v24, "model_version": S.art["version"], "last_snapshot": last["ts"] if last else None,
            "psi": {"n": snap["n_live"], "value": snap["score_psi"], "reference": ref["props"], "current": sd.get("current"), "bins": ref["bins"], "min_rows": 30,
                    "status": None if snap["score_psi"] is None else "stable" if snap["score_psi"] < 0.1 else "moderate shift" if snap["score_psi"] < 0.25 else "significant shift"},
            "drift": snap}


@router.get("/api/drift/history")
def drift_history(days: int = Query(90, ge=1, le=365), u=Depends(require("data_scientist", "risk_manager", "compliance", "admin"))):
    with db.db() as c:
        rows = c.execute("SELECT * FROM drift_snapshots WHERE ts>? ORDER BY id", (ago(days),)).fetchall()
    return [{**{k: r[k] for k in ("id", "ts", "n_live", "score_psi", "js_div", "max_feat_psi", "max_feat_ks", "label_rate", "n_outcomes", "rolling_auc", "retrain_triggered")}, "details": json.loads(r["details"] or "{}")} for r in rows]


@router.post("/api/drift/run")
def drift_run(request: Request, u=Depends(require("data_scientist", "risk_manager", "admin"))):
    s = compute_drift(True, True, u)
    audit("drift_run", u, {"score_psi": s["score_psi"], "rolling_auc": s["rolling_auc"]}, request=request)
    return s


@router.post("/api/early-warning/run")
def ew_run(request: Request, u=Depends(require("risk_manager", "admin"))):
    return run_early_warning(u, request, "manual")


@router.post("/api/early-warning/preview")
def ew_preview(s: ScenarioIn, u=Depends(require("risk_manager", "admin"))):
    base = _evaluate(persist=False)
    scen = _evaluate(scenario=s.model_dump(), persist=False)
    return {"baseline": base["by_level"], "scenario": scen["by_level"], "loans": scen["loans"], "new_warning_or_critical": scen["new_alerts"], "scenario_params": s.model_dump()}


@router.post("/api/nightly/run")
def nightly_run(request: Request, u=Depends(require("risk_manager", "data_scientist", "admin"))):
    audit("nightly_manual_run", u, {}, request=request)
    return nightly(u, "manual")


@router.get("/api/jobs")
def jobs_list(kind: Optional[str] = None, limit: int = Query(30, ge=1, le=100), u=Depends(require("data_scientist", "risk_manager", "compliance", "admin"))):
    with db.db() as c:
        rows = c.execute("SELECT * FROM jobs " + ("WHERE kind=? " if kind else "") + "ORDER BY id DESC LIMIT ?", ([kind] if kind else []) + [limit]).fetchall()
    return [{**dict(r), "params": json.loads(r["params"] or "{}"), "result": json.loads(r["result"] or "null")} for r in rows]


@router.get("/api/alerts")
def alerts_list(status: Optional[str] = None, level: Optional[str] = None, q: Optional[str] = None, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), u=Depends(require())):
    where, args = [], []
    if u["role"] == "officer":
        where.append("p.user_id=?"); args.append(u["id"])
    if status in ("Open", "Acknowledged", "Resolved"):
        where.append("a.status=?"); args.append(status)
    if level in RANK:
        where.append("a.level=?"); args.append(level)
    if q:
        where.append("(LOWER(COALESCE(p.applicant_ref,'')) LIKE ? OR CAST(p.id AS TEXT)=?)"); args += [f"%{q.lower()[:40]}%", q.strip()[:40]]
    w = ("WHERE " + " AND ".join(where) + " ") if where else ""
    base = "FROM alerts a JOIN predictions p ON p.id=a.prediction_id JOIN users u ON u.id=p.user_id " + w
    with db.db() as c:
        total = c.execute("SELECT COUNT(*) AS n " + base, args).fetchone()["n"]
        rows = c.execute("SELECT a.*, p.applicant_ref, p.inputs, p.user_id, u.username AS officer " + base + "ORDER BY a.id DESC LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
    out = []
    for r in rows:
        inp = json.loads(dec(r["inputs"]) or "{}")
        out.append({"id": r["id"], "prediction_id": r["prediction_id"], "created": r["created"], "level": r["level"], "prev_level": r["prev_level"], "pd": round(r["pd"], 4), "status": r["status"],
                    "action": r["action"], "drivers": json.loads(r["drivers"] or "{}"), "applicant_ref": r["applicant_ref"], "officer": r["officer"], "loan_amnt": inp.get("loan_amnt"),
                    "acknowledged_by": r["acknowledged_by"], "resolved_by": r["resolved_by"], "note": r["note"]})
    sev = {"CRITICAL": 0, "WARNING": 1}
    out.sort(key=lambda a: (a["status"] == "Resolved", sev.get(a["level"], 2)))
    return {"total": total, "rows": out}


def _alert_owner_check(c, aid, u):
    a = c.execute("SELECT a.*, p.user_id FROM alerts a JOIN predictions p ON p.id=a.prediction_id WHERE a.id=?", (aid,)).fetchone()
    if not a or (u["role"] == "officer" and a["user_id"] != u["id"]):
        raise HTTPException(404, "Alert not found")
    return a


@router.post("/api/alerts/{aid}/acknowledge")
def alert_ack(aid: int, request: Request, u=Depends(require("officer", "risk_manager"))):
    with db.db() as c:
        a = _alert_owner_check(c, aid, u)
        if a["status"] != "Open":
            raise HTTPException(409, f"Alert is already {a['status'].lower()}.")
        c.execute("UPDATE alerts SET status='Acknowledged', acknowledged_by=?, acknowledged_at=? WHERE id=?", (u["username"], now(), aid))
    audit("alert_acknowledged", u, {"level": a["level"]}, entity=f"alert:{aid}", request=request)
    return {"ok": True}


@router.post("/api/alerts/{aid}/resolve")
def alert_resolve(aid: int, n: NoteIn, request: Request, u=Depends(require("officer", "risk_manager"))):
    if len(n.note.strip()) < 5:
        raise HTTPException(422, "Please record what action was taken (at least 5 characters).")
    with db.db() as c:
        a = _alert_owner_check(c, aid, u)
        if a["status"] == "Resolved":
            raise HTTPException(409, "Alert is already resolved.")
        c.execute("UPDATE alerts SET status='Resolved', resolved_by=?, resolved_at=?, note=? WHERE id=?", (u["username"], now(), n.note.strip(), aid))
    audit("alert_resolved", u, {"level": a["level"], "note": n.note.strip()[:200]}, entity=f"alert:{aid}", request=request)
    return {"ok": True}


# ── Training / registry endpoints ──
@router.post("/api/training/jobs")
def training_submit(t: TrainIn, request: Request, u=Depends(require("data_scientist", "admin"))):
    jid = submit_training(u["username"], t.include_outcomes, "manual", t.note)
    audit("training_submitted", u, {"include_outcomes": t.include_outcomes}, entity=f"job:{jid}", request=request)
    return {"job_id": jid}


@router.get("/api/models")
def models_list(u=Depends(require("data_scientist", "risk_manager", "compliance", "admin"))):
    return {"versions": list_versions(), "active": S.art["version"], "candidates": S.art["metrics"]["candidates"], "targets": ml.TARGETS}


@router.post("/api/models/{version}/promote")
def models_promote(version: str, p: PromoteIn, request: Request, u=Depends(require("data_scientist", "admin"))):
    return promote(version, u, request, rollback=p.rollback, force=p.force)


@router.get("/api/mlflow/runs")
def mlflow_runs(u=Depends(require("data_scientist", "risk_manager", "admin"))):
    if not (S.art["metrics"].get("mlflow") or {}).get("tracking_uri"):
        return []                      # tracking was not used for this model: answer instantly without importing mlflow
    try:
        import mlflow  # type: ignore  (optional)
        mlflow.set_tracking_uri(S.art["metrics"]["mlflow"]["tracking_uri"])
        df = mlflow.search_runs(experiment_names=["ACRIS-credit-risk"], max_results=50)
        if df.empty:
            return []
        df = df[df.get("tags.mlflow.parentRunId").isna()] if "tags.mlflow.parentRunId" in df else df
        cols = {"run_id": "run_id", "start_time": "start_time", "tags.model_version": "version", "tags.champion": "champion", "tags.trigger": "trigger", "metrics.test_auc": "test_auc",
                "metrics.cv_auc_mean": "cv_auc", "metrics.precision": "precision", "metrics.recall": "recall", "metrics.f1": "f1", "metrics.test_brier": "brier"}
        out = df[[c for c in cols if c in df]].rename(columns=cols)
        out["start_time"] = out["start_time"].astype(str)
        return json.loads(out.to_json(orient="records"))
    except Exception:
        return []


@router.get("/api/shap/global")
def shap_global(u=Depends(require("data_scientist", "risk_manager", "compliance", "admin"))):
    return {"global": S.art["metrics"]["shap_global"], "beeswarm": S.art["metrics"]["shap_beeswarm"], "version": S.art["version"]}


@router.get("/api/bias-audit")
def bias_audit_get(u=Depends(require("data_scientist", "risk_manager", "compliance", "admin"))):
    m = S.art["metrics"]
    return {"version": m["version"], **m["bias_audit"], "candidates": [{"name": r["name"], "bias_pass": r["bias_pass"], "eligible": r["eligible"], "champion": r["champion"]} for r in m["candidates"]]}


@router.get("/api/explanations")
def explanation_log(q: Optional[str] = None, decision: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None,
                    limit: int = Query(25, ge=1, le=200), offset: int = Query(0, ge=0), u=Depends(require("compliance", "data_scientist", "risk_manager", "admin"))):
    where, args = [], []
    if decision in ("APPROVED", "MANUAL_REVIEW", "DECLINED"):
        where.append("p.final_decision=?"); args.append(decision)
    if date_from:
        where.append("p.created>=?"); args.append(date_from)
    if date_to:
        where.append("p.created<=?"); args.append(date_to + "T23:59:59")
    if q:
        where.append("(LOWER(COALESCE(p.applicant_ref,'')) LIKE ? OR CAST(p.id AS TEXT)=? OR LOWER(COALESCE(p.explanation,'')) LIKE ?)"); args += [f"%{q.lower()[:40]}%", q.strip()[:40], f"%{q.lower()[:40]}%"]
    w = ("WHERE " + " AND ".join(where) + " ") if where else ""
    base = "FROM predictions p JOIN users u ON u.id=p.user_id " + w
    with db.db() as c:
        total = c.execute("SELECT COUNT(*) AS n " + base, args).fetchone()["n"]
        rows = c.execute("SELECT p.id,p.created,p.applicant_ref,p.probability,p.model_version,p.final_decision,p.explanation,u.username AS officer " + base + "ORDER BY p.id DESC LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
    out = []
    for r in rows:
        ex = json.loads(r["explanation"] or "null") or {}
        tier = ml.tier_of_pd(r["probability"])
        out.append({"id": r["id"], "created": r["created"], "applicant_ref": r["applicant_ref"], "officer": r["officer"], "tier": tier, "action": ml.ACTION[tier], "pd": round(r["probability"], 4),
                    "final_decision": r["final_decision"], "model_version": r["model_version"], "reasons": (ex.get("reasons") or {}).get("adverse", [])[:3]})
    return {"total": total, "rows": out}


@router.get("/api/backups")
def backups_list(u=Depends(require("admin"))):
    return list_backups()


@router.post("/api/backups")
def backups_make(request: Request, u=Depends(require("admin"))):
    return make_backup(u, request)


# ── Reports (Risk Manager: exportable PDF / CSV) ──
def _report_data(u):
    p = portfolio(u)
    m = S.art["metrics"]
    return p, m


@router.get("/api/reports/portfolio.csv", response_class=PlainTextResponse)
def report_csv(request: Request, u=Depends(require("risk_manager", "compliance", "admin"))):
    _, rows = query_rows(u, 100000)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "created_utc", "applicant_ref", "loan_purpose", "loan_amount", "pd", "credit_score", "tier", "recommended_action", "final_decision", "alert_level", "outcome", "model_version"])
    for r in rows:
        i = r["inputs"]
        w.writerow([csv_safe(x) for x in [r["id"], r["created"], r["applicant_ref"], i.get("loan_intent"), i.get("loan_amnt"), r["probability"], r["credit_score"], r["tier"], r["action"], r["final_decision"], r["alert_level"], r["outcome"], r["model_version"]]])
    audit("report_csv", u, {"rows": len(rows)}, request=request)
    return PlainTextResponse(out.getvalue(), headers={"Content-Disposition": "attachment; filename=acris_portfolio_report.csv"})


@router.get("/api/reports/portfolio.pdf")
def report_pdf(request: Request, u=Depends(require("risk_manager", "compliance", "admin"))):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
    p, m = _report_data(u)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title="ACRIS portfolio risk report", leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36)
    st = getSampleStyleSheet()
    el = [Paragraph("ACRIS Portfolio Risk Report", st["Title"]), Paragraph(f"Generated {now()} UTC by {u['username']} | Model {m['version']} ({m['champion']}) | Decision support only", st["Normal"]), Spacer(1, 12)]

    def table(data, widths=None):
        t = Table(data, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                               ("FONTSIZE", (0, 0), (-1, -1), 8), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")])]))
        return t

    pct = lambda v: "n/a" if v is None else f"{v:.1%}"
    el += [Paragraph("Model KPIs", st["Heading2"]), table([["Metric", "Value", "Target"], ["AUC-ROC (test)", m["auc"], ">= 0.80"], ["Precision", m["operating"]["precision"], "> 0.85"], ["Recall", m["operating"]["recall"], "> 0.75"],
                                                         ["F1-score", m["operating"]["f1"], "> 0.80"], ["Brier score", m["brier"], "< 0.15"], ["NPL rate (recorded outcomes)", pct(p["npl_rate"]), f"{p['n_outcomes']} outcomes"],
                                                         ["Alert accuracy", pct(p["alert_accuracy"]), "WARNING/CRITICAL that defaulted"]]), Spacer(1, 10)]
    th = ml.get_thresholds()
    el += [Paragraph(f"Risk tiers (PD thresholds {th[0]:.0%} / {th[1]:.0%} / {th[2]:.0%})", st["Heading2"]), table([["Tier", "Assessments"]] + [[ml.ACTION[t] + f" ({t.replace('_', ' ').title()})", p["counts"][t]] for t in ml.TIER_NAMES]), Spacer(1, 10)]
    el += [Paragraph("Active loans and alerts", st["Heading2"]), table([["Active loans", "Exposure", "NORMAL", "WATCH", "WARNING", "CRITICAL"], [p["active_loans"], f"{p['active_exposure']:,}"] + [p["alert_levels"][k] for k in RANK]]), Spacer(1, 10)]
    el += [Paragraph("Highest-risk recent assessments (pseudonymous)", st["Heading2"]), table([["ID", "Ref", "PD", "Score", "Tier", "Final decision"]] + [[r["id"], (r["applicant_ref"] or "")[:16], pct(r["probability"]), r["credit_score"], r["tier"], r["final_decision"] or "pending"] for r in p["flagged"][:20]])]
    doc.build(el)
    audit("report_pdf", u, {}, request=request)
    return Response(buf.getvalue(), media_type="application/pdf", headers={"Content-Disposition": "attachment; filename=acris_portfolio_report.pdf"})
