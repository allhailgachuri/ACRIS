"""Run from the project root:  python -m pytest tests -q
Uses a temporary database and a fast (untuned) model so the suite runs in about a minute. Set ACRIS_TEST_PG=1 to run the
same suite against an embedded PostgreSQL (needs: pip install pgserver psycopg2-binary)."""
import os, sys, tempfile, time, json
TMP = tempfile.mkdtemp()
os.environ.update(ACRIS_FAST="1", ACRIS_MLFLOW="0", ACRIS_MODEL_DIR=os.path.join(TMP, "models"), ACRIS_DB=os.path.join(TMP, "t.db"), ACRIS_BACKUP_DIR=os.path.join(TMP, "bk"),
                  ACRIS_SECRET="test-secret-test-secret-test-secret-123", ACRIS_SCHEDULER="0", ACRIS_RATE_LIMIT="100000", ACRIS_AUTH_RATE_LIMIT="100000", ACRIS_NO_BROWSER="1", ACRIS_STRICT_RBAC="1")
if os.environ.get("ACRIS_TEST_PG") == "1":
    import pgserver
    os.environ["ACRIS_DATABASE_URL"] = pgserver.get_server(os.path.join(TMP, "pg")).get_uri()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import numpy as np, pytest
from fastapi.testclient import TestClient
import main, ml, db, ops, core, connectors

STRONG = "Str0ng!Passw0rd"
B = {"person_age": 30, "person_income": 60000, "person_home_ownership": "RENT", "person_emp_length": 5, "loan_intent": "PERSONAL", "loan_grade": "B", "loan_amnt": 10000,
     "loan_int_rate": 11, "cb_person_default_on_file": "N", "cb_person_cred_hist_length": 4}
RISKY = {**B, "loan_grade": "F", "loan_amnt": 30000, "cb_person_default_on_file": "Y", "loan_int_rate": 20, "person_income": 40000}
HEAD = "person_age,person_income,person_home_ownership,person_emp_length,loan_intent,loan_grade,loan_amnt,loan_int_rate,cb_person_default_on_file,cb_person_cred_hist_length,applicant_ref\n"
H = lambda t: {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def client():
    with TestClient(main.app) as c:
        yield c


@pytest.fixture(scope="module")
def admin(client):
    r = client.post("/api/login", json={"username": "admin", "password": "Admin@123"}).json()
    assert r["must_change_password"] is True
    ch = client.post("/api/change-password", headers=H(r["token"]), json={"current_password": "Admin@123", "new_password": STRONG})
    assert ch.status_code == 200
    return H(ch.json()["token"])


def mk(client, admin, name, role):
    assert client.post("/api/users", headers=admin, json={"username": name, "password": STRONG + "1", "role": role}).status_code == 200
    t = client.post("/api/login", json={"username": name, "password": STRONG + "1"}).json()["token"]
    return H(client.post("/api/change-password", headers=H(t), json={"current_password": STRONG + "1", "new_password": STRONG + "2"}).json()["token"])


@pytest.fixture(scope="module")
def U(client, admin):
    return {"admin": admin, **{r: mk(client, admin, r + "1", r) for r in ("officer", "risk_manager", "data_scientist", "compliance")}}


# ── Authentication: lockout, reset, password change ──
def test_requires_auth(client):
    assert client.post("/api/predict", json=B).status_code == 401


def test_change_password_rules_and_revocation(client, admin):
    assert client.post("/api/change-password", headers=admin, json={"current_password": "wrong", "new_password": STRONG + "x"}).status_code == 401
    assert client.post("/api/change-password", headers=admin, json={"current_password": STRONG, "new_password": "short"}).status_code == 422
    client.post("/api/users", headers=admin, json={"username": "pwuser", "password": STRONG + "7", "role": "officer"})
    old = H(client.post("/api/login", json={"username": "pwuser", "password": STRONG + "7"}).json()["token"])
    new = client.post("/api/change-password", headers=old, json={"current_password": STRONG + "7", "new_password": STRONG + "8"}).json()["token"]
    assert client.get("/api/me", headers=old).status_code == 401 and client.get("/api/me", headers=H(new)).status_code == 200


def test_registration_closed_by_default(client, admin):
    assert client.get("/api/public-config").json()["registration_open"] is False
    assert client.post("/api/register", json={"username": "newbie", "password": STRONG}).status_code == 403


def test_account_lockout_after_five_failures_notifies_admin_and_unlocks(client, admin):
    client.post("/api/users", headers=admin, json={"username": "locky", "password": STRONG + "5", "role": "officer"})
    codes = [client.post("/api/login", json={"username": "locky", "password": "bad"}).status_code for _ in range(5)]
    assert codes[:4] == [401] * 4 and codes[4] == 423
    assert client.post("/api/login", json={"username": "locky", "password": STRONG + "5"}).status_code == 423     # even the right password is refused
    assert any("locked: locky" in n["subject"] for n in client.get("/api/notifications", headers=admin).json())
    uid = [u for u in client.get("/api/users", headers=admin).json() if u["username"] == "locky"][0]["id"]
    assert client.patch(f"/api/users/{uid}", headers=admin, json={"unlock": True}).status_code == 200
    assert client.post("/api/login", json={"username": "locky", "password": STRONG + "5"}).status_code == 200


def test_forgot_and_reset_password(client, admin):
    client.post("/api/users", headers=admin, json={"username": "forgetful", "password": STRONG + "6", "role": "officer"})
    assert client.post("/api/forgot-password", json={"username": "forgetful"}).status_code == 200
    assert client.post("/api/forgot-password", json={"username": "nobody-here"}).status_code == 200      # no account enumeration
    body = [n for n in client.get("/api/notifications", headers=admin).json() if n["kind"] == "password_reset"][0]["body"]
    tok = body.split("code is: ")[1].split()[0]
    assert client.post("/api/reset-password", json={"username": "forgetful", "token": "wrong-wrong-wrong", "new_password": STRONG + "9"}).status_code == 400
    assert client.post("/api/reset-password", json={"username": "forgetful", "token": tok, "new_password": "weak"}).status_code == 422
    assert client.post("/api/reset-password", json={"username": "forgetful", "token": tok, "new_password": STRONG + "9"}).status_code == 200
    assert client.post("/api/login", json={"username": "forgetful", "password": STRONG + "9"}).status_code == 200
    assert client.post("/api/reset-password", json={"username": "forgetful", "token": tok, "new_password": STRONG + "0"}).status_code == 400   # single use


def test_api_rate_limit(client):
    old = dict(main.RATE)
    main.RATE.update(limit=5)
    main.HITS.clear()
    codes = [client.get("/api/health").status_code for _ in range(8)]
    main.RATE.update(old)
    main.HITS.clear()
    assert 429 in codes and codes[0] == 200


# ── Scoring: SRS scales, tiers, explanations, pseudonymisation, encryption ──
def test_tier_thresholds_follow_srs():
    assert [ml.tier_of_pd(p) for p in (0.04, 0.05, 0.14, 0.15, 0.29, 0.30, 0.9)] == ["LOW", "MEDIUM", "MEDIUM", "HIGH", "HIGH", "VERY_HIGH", "VERY_HIGH"]
    assert ml.ACTION["MEDIUM"] == "Conditional Approve" and ml.ALERT_OF["VERY_HIGH"] == "CRITICAL" and ml.score_of(0.0) == 1000 and ml.score_of(1.0) == 0 and ml.PD_MIN > 0 and ml.PD_MAX < 1


def test_predict_response_matches_srs_contract(client, U):
    r = client.post("/api/predict", headers=U["officer"], json={**B, "applicant_ref": "APP-1", "loan_tenure_months": 24}).json()
    assert 0 <= r["credit_score"] <= 1000 and 0 <= r["probability"] <= 1 and r["tier"] in ml.TIER_NAMES and r["action"] in ml.ACTION.values()
    assert len(r["reasons"]["adverse"]) <= 5 and len(r["reasons"]["favourable"]) <= 5 and r["reasons"]["adverse"] and r["latency_ms"] > 0 and r["id"]
    assert r["credit_score"] == round(1000 * (1 - r["probability"]))


def test_riskier_borrower_scores_higher_and_simulation_not_saved(client, U):
    a = client.post("/api/predict?save=false", headers=U["officer"], json=B).json()
    b = client.post("/api/predict?save=false", headers=U["officer"], json=RISKY).json()
    assert b["probability"] > a["probability"] and a["saved"] is False and a["id"] is None


def test_national_id_is_hashed_and_inputs_encrypted_at_rest(client, U):
    r = client.post("/api/predict", headers=U["officer"], json={**B, "national_id": "29876543"}).json()
    assert r["applicant_ref"].startswith("NID-") and "29876543" not in json.dumps(r)
    with db.db() as c:
        row = c.execute("SELECT inputs, applicant_ref FROM predictions WHERE id=?", (r["id"],)).fetchone()
        everything = json.dumps([dict(x) for x in c.execute("SELECT * FROM predictions").fetchall()]) + json.dumps([dict(x) for x in c.execute("SELECT * FROM audit").fetchall()])
    assert row["inputs"].startswith("v1:") and "person_income" not in row["inputs"] and "29876543" not in everything
    assert json.loads(core.dec(row["inputs"]))["person_age"] == 30


def test_invalid_input_rejected(client, U):
    assert client.post("/api/predict", headers=U["officer"], json={**B, "person_age": 12}).status_code == 422
    assert client.post("/api/predict", headers=U["officer"], json={**B, "national_id": "12 34"}).status_code == 422


def test_bureau_outage_degrades_gracefully_with_circuit_breaker(client, U, admin):
    client.put("/api/settings", headers=admin, json={"simulate_bureau_outage": True})
    connectors.BREAKERS["credit_bureau"] = connectors.Breaker()
    r = client.post("/api/predict?save=false", headers=U["officer"], json={**B, "applicant_ref": "OUT-1"})
    assert r.status_code == 200 and connectors.UNAVAILABLE in r.json()["warnings"] and r.json()["probability"] >= 0
    for _ in range(3):
        client.post("/api/predict?save=false", headers=U["officer"], json={**B, "applicant_ref": "OUT-1"})
    assert not connectors.BREAKERS["credit_bureau"].allow()
    client.put("/api/settings", headers=admin, json={"simulate_bureau_outage": False})
    connectors.BREAKERS["credit_bureau"] = connectors.Breaker()


def test_counterfactual_suggestions_improve_tier(client, U):
    r = client.post("/api/counterfactual", headers=U["officer"], json={**B, "loan_int_rate": 14, "loan_grade": "C"}).json()
    assert "suggestions" in r
    for s in r["suggestions"]:
        assert ml.TIER_NAMES.index(s["new_tier"]) < ml.TIER_NAMES.index(r["tier"]) and s["changes"]


def test_fast_scoring_path_equals_pandas_pipeline():
    import pandas as pd
    art = core.S.art
    df, _ = ml.clean(pd.read_csv(ml.CSV_PATH))
    fe = ml.build_features(df).drop(columns=["loan_status"]).dropna().head(600)
    assert np.abs(ml.fast_matrix(fe.to_dict("records"), art) - ml.apply_preprocessor(fe, art).values).max() < 1e-9


def test_delong_detects_better_model():
    rng = np.random.RandomState(0)
    y = rng.randint(0, 2, 3000)
    good = y * 0.8 + rng.rand(3000) * 0.6
    weak = y * 0.2 + rng.rand(3000) * 0.9
    same = ml.delong_test(y, good, good)
    diff = ml.delong_test(y, good, weak)
    assert same["p_value"] > 0.99 and diff["p_value"] < 0.001 and diff["auc_a"] > diff["auc_b"]


def test_model_meets_srs_targets_on_cv_and_test(client, U):
    m = client.get("/api/model", headers=U["officer"]).json()
    assert m["auc"] >= 0.80 and m["cv"]["mean"] >= 0.80 and m["brier"] < 0.15 and m["operating"]["f1"] > 0.80 and m["operating"]["precision"] > 0.85
    assert {"Logistic Regression (baseline)", "Random Forest", "XGBoost", "LightGBM"} <= {r["name"] for r in m["candidates"]}
    assert m["bias_audit"]["passes"] and "shap_beeswarm" not in m


def test_latency_under_100ms_single_request(client, U):
    for _ in range(40):
        client.post("/api/predict?save=false", headers=U["officer"], json=B)
    assert client.get("/api/monitoring", headers=U["officer"]).json()["latency"]["p95"] < 100


# ── Batch ──
def test_batch_scoring_with_row_errors_and_hashed_ids(client, U):
    csv = HEAD + "30,60000,rent,5,PERSONAL,b,10000,11,n,4,B-1\n45,90000,OWN,12,EDUCATION,A,5000,7,N,15,B-2\n17,60000,RENT,5,PERSONAL,B,10000,11,N,4,B-3\n30,60000,RENT,5,PERSONAL,Z,10000,11,N,4,\n"
    d = client.post("/api/predict/batch", headers=U["officer"], json={"csv": csv, "filename": "t.csv"}).json()
    assert d["total"] == 4 and d["scored"] == 2 and d["rejected"] == 2 and d["rows"][0]["main_driver"] and d["rows"][2]["error"] and d["rows"][2]["row"] == 4
    assert abs(d["rows"][0]["probability"] - client.post("/api/predict?save=false", headers=U["officer"], json=B).json()["probability"]) < 1e-9


def test_batch_validation(client, U):
    assert client.post("/api/predict/batch", headers=U["officer"], json={"csv": "a,b\n1,2\n"}).status_code == 422
    assert client.post("/api/predict/batch", headers=U["officer"], json={"csv": HEAD}).status_code == 422
    assert client.post("/api/predict/batch", headers=U["officer"], json={"csv": HEAD + "30,60000,RENT,5,PERSONAL,B,10000,11,N,4,\n" * (main.BATCH_MAX_ROWS + 1)}).status_code == 422


# ── Human review, early warning, alerts, outcomes ──
def test_override_requires_justification_and_is_audited(client, U):
    pid = client.post("/api/predict", headers=U["officer"], json=RISKY).json()["id"]
    assert client.post(f"/api/predictions/{pid}/review", headers=U["officer"], json={"final_decision": "APPROVED", "note": "short"}).status_code == 422
    assert client.post(f"/api/predictions/{pid}/review", headers=U["officer"], json={"final_decision": "APPROVED", "note": "Strong guarantor and collateral verified."}).json()["final_decision"] == "APPROVED"
    log = client.get("/api/audit?limit=200", headers=U["compliance"]).json()["rows"]
    assert any(a["action"] == "decision_override" and a["entity"] == f"prediction:{pid}" and "guarantor" in a["detail"]["note"] for a in log)


def test_early_warning_alerts_workflow(client, U):
    for i in range(2):
        p = client.post("/api/predict", headers=U["officer"], json={**RISKY, "applicant_ref": f"EW-{i}"}).json()["id"]
        client.post(f"/api/predictions/{p}/review", headers=U["officer"], json={"final_decision": "APPROVED", "note": "Approved for early-warning test."})
    a = client.get("/api/alerts?status=Open", headers=U["officer"]).json()
    assert a["total"] >= 2 and a["rows"][0]["level"] in ("WARNING", "CRITICAL") and a["rows"][0]["drivers"]["reasons"]
    run = client.post("/api/early-warning/run", headers=U["risk_manager"]).json()
    assert run["loans"] >= 2 and run["new_alerts"] == 0                         # no duplicate alerts on re-run
    aid = a["rows"][0]["id"]
    assert client.post(f"/api/alerts/{aid}/acknowledge", headers=U["officer"]).status_code == 200
    assert client.post(f"/api/alerts/{aid}/acknowledge", headers=U["officer"]).status_code == 409
    assert client.post(f"/api/alerts/{aid}/resolve", headers=U["officer"], json={"note": "x"}).status_code == 422
    assert client.post(f"/api/alerts/{aid}/resolve", headers=U["officer"], json={"note": "Called the borrower; restructured."}).status_code == 200
    assert client.get("/api/alerts?status=Resolved", headers=U["officer"]).json()["total"] >= 1
    pid = [r for r in a["rows"] if r["id"] != aid][0]["prediction_id"]
    client.post(f"/api/predictions/{pid}/outcome", headers=U["officer"], json={"outcome": "DEFAULTED"})
    assert all(r["prediction_id"] != pid for r in client.get("/api/alerts?status=Open", headers=U["officer"]).json()["rows"])


def test_stress_scenario_preview_and_thresholds(client, U):
    prev = client.post("/api/early-warning/preview", headers=U["risk_manager"], json={"income_shock": -0.4, "rate_shock": 5}).json()
    assert prev["loans"] >= 1 and prev["scenario"]["CRITICAL"] >= prev["baseline"]["CRITICAL"]
    assert client.put("/api/thresholds", headers=U["officer"], json={"watch": 0.05, "warning": 0.15, "critical": 0.3}).status_code == 403
    assert client.put("/api/thresholds", headers=U["risk_manager"], json={"watch": 0.2, "warning": 0.1, "critical": 0.3}).status_code == 422
    assert client.put("/api/thresholds", headers=U["risk_manager"], json={"watch": 0.1, "warning": 0.2, "critical": 0.5}).json()["critical"] == 0.5
    assert ml.tier_of_pd(0.4) == "HIGH"
    client.put("/api/thresholds", headers=U["risk_manager"], json={"watch": 0.05, "warning": 0.15, "critical": 0.30})
    assert ml.tier_of_pd(0.4) == "VERY_HIGH"


def test_portfolio_heatmap_and_kpis(client, U):
    p = client.get("/api/portfolio", headers=U["risk_manager"]).json()
    assert p["total"] >= 5 and p["heatmap"] and p["active_loans"] >= 1 and set(p["alert_levels"]) == {"NORMAL", "WATCH", "WARNING", "CRITICAL"} and p["pending_review"] >= 0


# ── Drift, retraining, champion-challenger ──
def test_drift_triggers_retraining_when_rolling_auc_drops(client, U, monkeypatch):
    # record deliberately wrong outcomes (low-risk defaulted, high-risk repaid) so rolling AUC collapses
    for i in range(36):
        p = client.post("/api/predict", headers=U["officer"], json={**(B if i % 2 else RISKY), "applicant_ref": f"DR-{i}"}).json()
        client.post(f"/api/predictions/{p['id']}/outcome", headers=U["officer"], json={"outcome": "DEFAULTED" if i % 2 else "REPAID"})
    started = []
    monkeypatch.setattr(ops, "submit_training", lambda *a, **k: started.append(a) or 999)
    s = client.post("/api/drift/run", headers=U["data_scientist"]).json()
    assert s["n_outcomes"] >= 30 and s["rolling_auc"] is not None and s["rolling_auc"] < s["details"]["baseline_auc"] * 0.98 and s["details"]["auc_degraded"] and started
    assert s["score_psi"] is not None and s["js_div"] is not None and s["max_feat_ks"] is not None and "label_drift" in s["details"]
    assert client.get("/api/drift/history", headers=U["data_scientist"]).json()


def test_training_job_challenger_promotion_requires_significance_then_rollback(client, U):
    champ = client.get("/api/models", headers=U["data_scientist"]).json()["active"]
    jid = client.post("/api/training/jobs", headers=U["data_scientist"], json={"include_outcomes": True}).json()["job_id"]
    assert client.post("/api/training/jobs", headers=U["data_scientist"], json={}).status_code == 409           # one job at a time
    for _ in range(90):
        job = [j for j in client.get("/api/jobs?kind=training", headers=U["data_scientist"]).json() if j["id"] == jid][0]
        if job["status"] != "running":
            break
        time.sleep(2)
    assert job["status"] == "done", job["result"]
    ver = job["result"]["version"]
    assert ver != champ and job["result"]["delong"]["p_value"] is not None
    r = client.post(f"/api/models/{ver}/promote", headers=U["data_scientist"], json={})
    assert r.status_code == 409 and "significant" in r.json()["detail"]
    assert client.post(f"/api/models/{ver}/promote", headers=U["officer"], json={}).status_code == 403
    assert client.post(f"/api/models/{ver}/promote", headers=U["data_scientist"], json={"force": True}).json()["champion"] == ver
    assert client.get("/api/me", headers=U["officer"]).json()["model_version"] == ver
    assert client.post(f"/api/models/{champ}/promote", headers=U["data_scientist"], json={"rollback": True}).json()["champion"] == champ
    assert client.get("/api/models", headers=U["data_scientist"]).json()["active"] == champ
    assert client.post("/api/predict?save=false", headers=U["officer"], json=B).status_code == 200


# ── RBAC ──
@pytest.mark.parametrize("method,path,allowed", [
    ("post", "/api/predict", {"officer"}), ("get", "/api/audit", {"admin", "compliance"}), ("get", "/api/users", {"admin"}),
    ("get", "/api/bias-audit", {"data_scientist", "risk_manager", "compliance", "admin"}), ("get", "/api/explanations", {"data_scientist", "risk_manager", "compliance", "admin"}),
    ("get", "/api/reports/portfolio.csv", {"risk_manager", "compliance", "admin"}), ("get", "/api/backups", {"admin"}), ("get", "/api/notifications", {"admin"}),
    ("post", "/api/early-warning/run", {"risk_manager", "admin"}), ("get", "/api/drift/history", {"data_scientist", "risk_manager", "compliance", "admin"}),
    ("get", "/api/retention", {"admin", "compliance"}), ("get", "/api/models", {"data_scientist", "risk_manager", "compliance", "admin"})])
def test_rbac_matrix(client, U, method, path, allowed):
    for role, h in U.items():
        r = getattr(client, method)(path, headers=h, **({"json": B} if method == "post" and path == "/api/predict" else {}))
        assert (r.status_code != 403) == (role in allowed), (role, path, r.status_code)


def test_officer_sees_only_own_history_and_alerts(client, U):
    mine = client.get("/api/history?limit=100", headers=U["officer"]).json()
    assert mine["total"] > 0 and all(r["user"] == "officer1" for r in mine["rows"])
    assert client.get("/api/history?limit=1", headers=U["risk_manager"]).json()["total"] >= mine["total"]


def test_admin_cannot_demote_self_or_use_disabled_token(client, admin):
    me = client.get("/api/me", headers=admin).json()
    assert client.patch(f"/api/users/{me['id']}", headers=admin, json={"role": "officer"}).status_code == 409
    client.post("/api/users", headers=admin, json={"username": "temp1", "password": STRONG + "9", "role": "officer"})
    uid = [u for u in client.get("/api/users", headers=admin).json() if u["username"] == "temp1"][0]["id"]
    t = H(client.post("/api/login", json={"username": "temp1", "password": STRONG + "9"}).json()["token"])
    client.patch(f"/api/users/{uid}", headers=admin, json={"active": False})
    assert client.get("/api/me", headers=t).status_code == 401


# ── Audit, retention, DSAR, backups ──
def test_audit_chain_verifies_then_detects_tampering(client, U):
    assert client.get("/api/audit/verify", headers=U["compliance"]).json()["ok"] is True
    with db.db() as c:
        mid = c.execute("SELECT MIN(id)+2 AS i FROM audit").fetchone()["i"]
        orig = c.execute("SELECT detail FROM audit WHERE id=?", (mid,)).fetchone()["detail"]
        c.execute("UPDATE audit SET detail='{\"tampered\":1}' WHERE id=?", (mid,))
    res = client.get("/api/audit/verify", headers=U["compliance"]).json()
    assert res["ok"] is False and res["broken_at"] == mid
    with db.db() as c:
        c.execute("UPDATE audit SET detail=? WHERE id=?", (orig, mid))
    assert client.get("/api/audit/verify", headers=U["compliance"]).json()["ok"] is True


def test_audit_covers_required_events_and_never_logs_secrets(client, U):
    acts = {r["action"] for r in client.get("/api/audit?limit=500", headers=U["compliance"]).json()["rows"]}
    assert {"login", "login_failed", "account_locked", "password_change", "score", "batch_score", "decision_override", "user_create", "alert_acknowledged", "early_warning_run", "thresholds_change"} <= acts
    txt = json.dumps(client.get("/api/audit?limit=500", headers=U["compliance"]).json())
    assert "Admin@123" not in txt and STRONG not in txt and "29876543" not in txt


def test_retention_anonymises_then_deletes_and_keeps_chain_valid(client, admin, U):
    n = client.post("/api/predict", headers=U["officer"], json={**B, "applicant_ref": "OLD-1"}).json()["id"]
    d = client.post("/api/predict", headers=U["officer"], json={**B, "applicant_ref": "OLD-2"}).json()["id"]
    with db.db() as c:
        c.execute("UPDATE predictions SET created='2019-01-01T00:00:00+00:00' WHERE id=?", (n,))        # older than 7 years: deleted
        c.execute("UPDATE predictions SET created=? WHERE id=?", (core.ago(2000), d))                    # about 5.5 years: anonymised but kept
        c.execute("UPDATE audit SET ts='2015-01-01T00:00:00+00:00' WHERE id=(SELECT MIN(id) FROM audit)")
    el = client.get("/api/retention", headers=admin).json()["eligible"]
    assert el["inputs"] >= 2 and el["predictions"] >= 1
    res = client.post("/api/retention/run", headers=admin).json()
    assert res["inputs_anonymised"] >= 1 and res["predictions_deleted"] >= 1
    with db.db() as c:
        gone = c.execute("SELECT COUNT(*) AS n FROM predictions WHERE id=?", (n,)).fetchone()["n"]
        kept = c.execute("SELECT inputs, applicant_ref FROM predictions WHERE id=?", (d,)).fetchone()
    assert gone == 0 and kept["applicant_ref"] == "ANONYMISED" and core.dec(kept["inputs"]) == "{}"
    assert client.get("/api/audit/verify", headers=admin).json()["ok"] is True
    assert client.put("/api/retention", headers=admin, json={"inputs_days": 10, "predictions_days": 90, "audit_days": 400}).status_code == 422
    assert client.put("/api/retention", headers=admin, json={"inputs_days": 900, "predictions_days": 400, "audit_days": 400}).status_code == 422


def test_dsar_by_national_id_export_and_erase(client, admin, U):
    for _ in range(2):
        client.post("/api/predict", headers=U["officer"], json={**B, "national_id": "31415926"})
    ex = client.get("/api/dsar/31415926?nid=true", headers=admin).json()
    assert len(ex["records"]) == 2 and ex["records"][0]["explanation"]
    assert client.delete("/api/dsar/31415926?nid=true", headers=admin).json()["erased"] == 2
    assert client.get("/api/dsar/31415926?nid=true", headers=admin).json()["records"] == []
    assert client.get("/api/dsar/31415926", headers=U["officer"]).status_code == 403
    assert "31415926" not in json.dumps(client.get("/api/audit?limit=500", headers=admin).json())


def test_encrypted_backup_roundtrip(client, admin):
    b = client.post("/api/backups", headers=admin).json()
    path = os.path.join(ops.BACKUP_DIR, b["file"])
    assert b["rows"]["users"] >= 5 and b"admin" not in open(path, "rb").read()
    assert ops.read_backup(path)["users"]
    assert client.get("/api/backups", headers=admin).json()[0]["file"] == b["file"]


# ── Compliance dashboard, reports, ops ──
def test_explanation_log_filters_and_global_shap(client, U):
    log = client.get("/api/explanations?limit=5", headers=U["compliance"]).json()
    assert log["total"] > 5 and log["rows"][0]["reasons"] is not None
    assert client.get("/api/explanations?date_from=2999-01-01", headers=U["compliance"]).json()["total"] == 0
    assert client.get("/api/explanations?decision=APPROVED", headers=U["compliance"]).json()["total"] >= 1
    g = client.get("/api/shap/global", headers=U["data_scientist"]).json()
    assert g["beeswarm"] and len(g["beeswarm"][0]["points"]) > 50
    d = client.get(f"/api/predictions/{log['rows'][0]['id']}", headers=U["compliance"]).json()
    assert d["explanation"]["drivers"]


def test_reports_csv_and_pdf(client, U):
    client.post("/api/predict", headers=U["officer"], json={**B, "applicant_ref": "-cmd"})
    assert "'-cmd" in client.get("/api/reports/portfolio.csv", headers=U["risk_manager"]).text
    pdf = client.get("/api/reports/portfolio.pdf", headers=U["risk_manager"])
    assert pdf.content[:4] == b"%PDF" and len(pdf.content) > 2000


def test_compliance_endpoints(client, U):
    c = client.get("/api/compliance", headers=U["officer"]).json()
    assert len(c["eu_ai_act"]) >= 8 and len(c["dpa_2019"]) >= 6
    assert "Annex IV" in client.get("/api/compliance/report", headers=U["officer"]).text


def test_security_headers_health_metrics(client):
    r = client.get("/api/health")
    assert r.json()["status"] == "ok" and r.json()["checks"]["model_loaded"]
    assert "default-src 'self'" in r.headers["content-security-policy"] and r.headers["x-frame-options"] == "DENY"
    assert "acris_model_auc" in client.get("/metrics").text and client.get("/").status_code == 200


def test_nightly_pipeline_runs_all_stages(client, admin):
    r = client.post("/api/nightly/run", headers=admin).json()
    assert r["failures"] == [] and {"early_warning", "drift", "backup", "retention"} <= set(r["results"])


def test_default_admin_is_full_access_unless_strict_rbac(client, admin):
    assert client.get("/api/me", headers=admin).json()["strict_rbac"] is True          # tests run in strict mode
    core.STRICT_RBAC = False
    try:
        r = client.post("/api/predict", headers=admin, json=B)
        assert r.status_code == 200 and r.json()["saved"]
        assert client.post(f"/api/predictions/{r.json()['id']}/review", headers=admin, json={"final_decision": "APPROVED", "note": "Admin approved this one."}).status_code == 200
        assert client.get("/api/models", headers=admin).status_code == 200 and client.get("/api/me", headers=admin).json()["strict_rbac"] is False
    finally:
        core.STRICT_RBAC = True


def test_records_encrypted_with_another_key_do_not_break_dashboards(client, U):
    """A copied database whose key is missing must not crash the Risk Manager / Data Scientist screens."""
    import base64, os as _os
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    n = _os.urandom(12)
    foreign = "v1:" + base64.urlsafe_b64encode(n + AESGCM(b"k" * 32).encrypt(n, b'{"person_age": 40}', None)).decode()
    with db.db() as c:
        c.insert("INSERT INTO predictions(user_id,created,inputs,probability,band,applicant_ref,model_version) VALUES(?,?,?,?,?,?,?)",
                 (1, core.now(), foreign, 0.2, "HIGH", "FOREIGN-1", "x"))
    for path in ("/api/history", "/api/portfolio", "/api/monitoring", "/api/alerts", "/api/reports/portfolio.csv"):
        r = client.get(path, headers=U["admin"])
        assert r.status_code == 200, (path, r.status_code)
    assert core.check_data_key() in (True, False)
    with db.db() as c:
        c.execute("DELETE FROM predictions WHERE applicant_ref='FOREIGN-1'")


def test_nan_in_model_metrics_cannot_break_dashboards(client, U):
    """A NaN left in the stored model metrics (e.g. a failed CV fold) must not produce HTTP 500."""
    m = core.S.art["metrics"]
    old = m["candidates"][0]["cv_std"]
    m["candidates"][0]["cv_std"] = float("nan")
    try:
        for path in ("/api/model", "/api/models", "/api/monitoring", "/api/portfolio", "/api/bias-audit"):
            r = client.get(path, headers=U["admin"])
            assert r.status_code == 200, (path, r.status_code)
        assert client.get("/api/model", headers=U["admin"]).json()["candidates"][0]["cv_std"] is None
    finally:
        m["candidates"][0]["cv_std"] = old


def test_json_safe_helper():
    out = ml.json_safe({"a": float("nan"), "b": [float("inf"), np.float32(1.5), np.int64(3)], "c": np.array([1.0, np.nan])})
    assert out == {"a": None, "b": [None, 1.5, 3], "c": [1.0, None]}


def test_cross_validation_does_not_rely_on_sklearn_classifier_detection(monkeypatch):
    """Regression test for 'Pipeline should either be a classifier ... Got a regressor' seen with mismatched sklearn/imblearn/xgboost
    versions: ml._cv and ml._calibrate must work even when sklearn's cross_val_score and the imblearn Pipeline are unusable."""
    import sklearn.model_selection as ms
    import imblearn.pipeline as ip
    from xgboost import XGBClassifier

    def broken(*a, **k):
        raise ValueError("Pipeline should either be a classifier to be used with response_method=predict_proba ... Got a regressor")
    monkeypatch.setattr(ms, "cross_val_score", broken)
    monkeypatch.setattr(ip.Pipeline, "fit", broken)
    rng = np.random.RandomState(0)
    X = rng.rand(500, 5)
    y = (X[:, 0] + rng.rand(500) * 0.5 > 0.8).astype(int)
    scores = ml._cv(lambda: XGBClassifier(n_estimators=30, eval_metric="auc", n_jobs=1), X, y, 3)
    assert len(scores) == 3 and np.isfinite(scores).all() and scores.mean() > 0.7
    clf, iso = ml._calibrate(lambda: XGBClassifier(n_estimators=30, n_jobs=1), X[:300], y[:300], X[300:], y[300:])
    assert 0 <= float(ml.calibrated(iso, clf.predict_proba(X[300:])[:, 1]).mean()) <= 1
