"""ACRIS v6 API: authentication (JWT, five roles, lockout, password reset), scoring (single + batch), human review,
history, users, settings, retention, data-subject requests, audit, compliance. Operations (alerts, drift, training,
registry, backups, reports) live in ops.py. Also serves the front end."""
import os, io, re, csv, json, time, hashlib, hmac, secrets, threading
from collections import deque, defaultdict
from contextlib import asynccontextmanager
from typing import Literal, Optional
import pandas as pd
from fastapi import FastAPI, Depends, HTTPException, Request, Query
from fastapi.responses import PlainTextResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
import db, ml, compliance, connectors, ops, core
from core import *

BATCH_MAX_ROWS = int(os.environ.get("ACRIS_BATCH_MAX", "2000"))
FAILS = {}
RATE = {"limit": int(os.environ.get("ACRIS_RATE_LIMIT", "600")), "auth_limit": int(os.environ.get("ACRIS_AUTH_RATE_LIMIT", "30")), "window": 60}
HITS = defaultdict(deque)
REQS = defaultdict(int)


# ── Start-up ─────────────────────────────────────────────────────────────────
def init_app_db():
    db.init_schema()
    with db.db() as c:
        c.execute("UPDATE users SET role='compliance' WHERE role='auditor'")
        c.execute("UPDATE users SET role='officer' WHERE role NOT IN ('officer','risk_manager','data_scientist','compliance','admin')")
        if not c.execute("SELECT 1 AS x FROM users").fetchone():
            c.insert("INSERT INTO users(username,pw,role,active,must_change,pv,created,failed_attempts,locked) VALUES(?,?,?,?,?,?,?,?,?)",
                     ("admin", hash_pw(DEFAULT_ADMIN_PW), "admin", 1, 1, 0, now(), 0, 0))
        for u in c.execute("SELECT id,pw FROM users WHERE COALESCE(must_change,0)=0").fetchall():
            if check_pw(DEFAULT_ADMIN_PW, u["pw"]):
                c.execute("UPDATE users SET must_change=1 WHERE id=?", (u["id"],))
        c.execute("UPDATE users SET failed_attempts=0 WHERE failed_attempts IS NULL")
        c.execute("UPDATE users SET locked=0 WHERE locked IS NULL")
        for k, v in SETTING_DEFAULTS.items():
            if setting(c, k) is None:
                put_setting(c, k, v)
        for r in c.execute("SELECT id,inputs FROM predictions WHERE inputs NOT LIKE 'v1:%'").fetchall():     # encrypt legacy plaintext rows at rest
            c.execute("UPDATE predictions SET inputs=? WHERE id=?", (enc(r["inputs"]), r["id"]))
    load_thresholds()
    check_data_key()


@asynccontextmanager
async def lifespan(_):
    init_app_db()
    ops.startup()
    ops.run_retention()
    if os.environ.get("ACRIS_SCHEDULER", "1") == "1":
        ops.start_scheduler()
    print(f"\nACRIS is ready: open http://127.0.0.1:{os.environ.get('ACRIS_PORT', '8000')}  (sign in with the configured administrator account)\n", flush=True)
    yield


class SafeJSON(JSONResponse):
    """Every JSON answer passes through json_safe, so a stray NaN can never turn into an HTTP 500."""
    def render(self, content):
        return super().render(ml.json_safe(content))


app = FastAPI(title="ACRIS - AI-Powered Credit Risk Intelligence System", version=ml.APP_VERSION, lifespan=lifespan, default_response_class=SafeJSON)
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("ACRIS_ORIGINS", "http://127.0.0.1:8000").split(","), allow_methods=["*"], allow_headers=["*"])
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
       "img-src 'self' data: https://images.unsplash.com; connect-src 'self' https://fonts.googleapis.com https://fonts.gstatic.com; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    import traceback
    traceback.print_exc()                       # the full error is printed in the terminal window running ACRIS
    return JSONResponse({"detail": f"Server error ({type(exc).__name__}: {str(exc)[:160]}). The full details are in the terminal window running ACRIS."}, status_code=500)


@app.middleware("http")
async def middleware(request: Request, call_next):
    p = request.url.path
    if p.startswith("/api"):
        ip = request.client.host if request.client else "?"
        bucket = "auth" if p in ("/api/login", "/api/forgot-password", "/api/reset-password", "/api/register") else "api"
        q, t = HITS[(ip, bucket)], time.time()
        while q and t - q[0] > RATE["window"]:
            q.popleft()
        if len(q) >= (RATE["auth_limit"] if bucket == "auth" else RATE["limit"]):
            return JSONResponse({"detail": "Too many requests. Please slow down."}, status_code=429, headers={"Retry-After": "60"})
        q.append(t)
        REQS[p.split("/")[2] if p.count("/") >= 2 else p] += 1
    r = await call_next(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if not p.startswith(("/docs", "/redoc", "/openapi")):
        r.headers["Content-Security-Policy"] = CSP
    if os.environ.get("ACRIS_HSTS") == "1":
        r.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if p.startswith("/api"):
        r.headers["Cache-Control"] = "no-store"
    return r


# ── Models ───────────────────────────────────────────────────────────────────
ROLE_T = Literal["officer", "risk_manager", "data_scientist", "compliance", "admin"]
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class LoginCreds(BaseModel):
    username: str = Field(min_length=1, max_length=30)
    password: str = Field(min_length=1, max_length=100)


class NewUser(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{3,30}$")
    password: str = Field(min_length=1, max_length=100)


class AdminNewUser(NewUser):
    role: ROLE_T = "officer"
    email: Optional[str] = Field(default=None, max_length=100, pattern=EMAIL)


class PwChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=100)
    new_password: str = Field(min_length=1, max_length=100)


class Forgot(BaseModel):
    username: str = Field(min_length=1, max_length=30)


class Reset(BaseModel):
    username: str = Field(min_length=1, max_length=30)
    token: str = Field(min_length=10, max_length=100)
    new_password: str = Field(min_length=1, max_length=100)


class Borrower(BaseModel):
    person_age: int = Field(ge=18, le=100)
    person_income: float = Field(gt=0)
    person_home_ownership: Literal["RENT", "MORTGAGE", "OWN", "OTHER"]
    person_emp_length: float = Field(ge=0, le=60)
    loan_intent: Literal["EDUCATION", "MEDICAL", "VENTURE", "PERSONAL", "DEBTCONSOLIDATION", "HOMEIMPROVEMENT"]
    loan_grade: Literal["A", "B", "C", "D", "E", "F", "G"]
    loan_amnt: float = Field(gt=0)
    loan_int_rate: float = Field(ge=0, le=40)
    cb_person_default_on_file: Literal["Y", "N"]
    cb_person_cred_hist_length: int = Field(ge=0, le=60)
    loan_tenure_months: Optional[int] = Field(default=None, ge=1, le=480)
    consent_alt_data: bool = False
    applicant_ref: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9._-]{1,40}$")
    national_id: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9]{6,12}$")


MODEL_FIELDS = ml.RAW_NUM + ["person_home_ownership", "loan_intent", "loan_grade", "cb_person_default_on_file"]
STORE_EXCLUDE = {"applicant_ref", "national_id"}


class Review(BaseModel):
    final_decision: Literal["APPROVED", "MANUAL_REVIEW", "DECLINED"]
    note: str = Field(min_length=10, max_length=500)


class Outcome(BaseModel):
    outcome: Literal["REPAID", "DEFAULTED"]


class OutcomesIn(BaseModel):
    csv: str = Field(min_length=1, max_length=500_000)


class BatchIn(BaseModel):
    csv: str = Field(min_length=1, max_length=2_000_000)
    save: bool = True
    filename: Optional[str] = Field(default=None, max_length=120)


class UserPatch(BaseModel):
    role: Optional[ROLE_T] = None
    active: Optional[bool] = None
    reset_password: bool = False
    unlock: bool = False
    email: Optional[str] = Field(default=None, max_length=100, pattern=EMAIL)


class RetentionIn(BaseModel):
    inputs_days: int = Field(ge=30, le=3650)
    predictions_days: int = Field(ge=30, le=3650)
    audit_days: int = Field(ge=365, le=3650)


class SettingsIn(BaseModel):
    registration_open: Optional[bool] = None
    simulate_bureau_outage: Optional[bool] = None
    auto_retrain_monthly: Optional[bool] = None


def throttle(key, limit=5, window=300):
    t = time.time()
    FAILS[key] = [x for x in FAILS.get(key, []) if t - x < window]
    return len(FAILS[key]) >= limit


# ── Public + authentication ──────────────────────────────────────────────────
@app.get("/api/health")
def health():
    ok_db = True
    try:
        with db.db() as c:
            c.execute("SELECT 1 AS x").fetchone()
    except Exception:
        ok_db = False
    return {"status": "ok" if ok_db and S.art else "degraded", "model_version": S.art["version"] if S.art else None, "auc": S.art.get("test_auc") if S.art else None,
            "database": "postgresql" if db.IS_PG else "sqlite", "checks": {"database": ok_db, "model_loaded": bool(S.art)}}


@app.get("/api/public-config")
def public_config():
    return {"registration_open": get_setting("registration_open") == "1", "model_version": S.art["version"] if S.art else None, "app_version": ml.APP_VERSION}


@app.post("/api/register")
def register(c: NewUser, request: Request):
    if get_setting("registration_open") != "1":
        raise HTTPException(403, "Self-registration is closed. Ask an administrator to create your account.")
    enforce_policy(c.password, c.username)
    try:
        with db.db() as con:
            uid = con.insert("INSERT INTO users(username,pw,role,active,must_change,pv,created,failed_attempts,locked) VALUES(?,?,?,?,?,?,?,?,?)",
                             (c.username.lower(), hash_pw(c.password), "officer", 1, 0, 0, now(), 0, 0))
    except Exception:
        raise HTTPException(409, "Username already taken")
    audit("register", None, {"role": "officer"}, entity=f"user:{uid}", request=request, username=c.username.lower())
    return {"token": make_token({"id": uid, "pv": 0}), "username": c.username.lower(), "role": "officer"}


@app.post("/api/login")
def login(c: LoginCreds, request: Request):
    key = c.username.lower()
    ip = request.client.host if request.client else "?"
    if throttle("ip:" + ip, limit=30):
        raise HTTPException(429, "Too many failed attempts from this address. Try again in a few minutes.")
    with db.db() as con:
        u = con.execute("SELECT * FROM users WHERE username=?", (key,)).fetchone()
    if u and u["locked"]:
        audit("login_locked", None, {}, request=request, username=key)
        raise HTTPException(423, "This account is locked after repeated failed sign-ins. Contact the IT administrator to unlock it.")
    if not u or not check_pw(c.password, u["pw"]):
        FAILS.setdefault("ip:" + ip, []).append(time.time())
        audit("login_failed", None, {}, request=request, username=key)
        if u:
            with db.db() as con:
                con.execute("UPDATE users SET failed_attempts=COALESCE(failed_attempts,0)+1 WHERE id=?", (u["id"],))
                n = con.execute("SELECT failed_attempts AS n FROM users WHERE id=?", (u["id"],)).fetchone()["n"]
                if n >= LOCKOUT_AFTER:
                    con.execute("UPDATE users SET locked=1, pv=pv+1 WHERE id=?", (u["id"],))
            if n >= LOCKOUT_AFTER:
                audit("account_locked", None, {"after_failures": n}, entity=f"user:{u['id']}", request=request, username=key)
                notify_role("admin", f"ACRIS account locked: {key}", f"The account '{key}' was locked after {n} consecutive failed sign-ins (source {ip}). "
                            "Unlock it in Administration > Users after verifying the user.", "security")
                raise HTTPException(423, "This account is now locked after 5 failed sign-ins. Contact the IT administrator to unlock it.")
        raise HTTPException(401, "Incorrect username or password")
    if not u["active"]:
        audit("login_blocked", u, {"reason": "account disabled"}, request=request)
        raise HTTPException(403, "This account is disabled. Contact an administrator.")
    with db.db() as con:
        con.execute("UPDATE users SET last_login=?, failed_attempts=0 WHERE id=?", (now(), u["id"]))
    audit("login", u, {}, entity=f"user:{u['id']}", request=request)
    return {"token": make_token(u), "username": u["username"], "role": u["role"], "must_change_password": bool(u["must_change"])}


@app.post("/api/forgot-password")
def forgot(f: Forgot, request: Request):
    key = f.username.lower()
    tok = secrets.token_urlsafe(18)
    with db.db() as con:
        u = con.execute("SELECT * FROM users WHERE username=? AND active=1", (key,)).fetchone()
        if u:
            con.execute("UPDATE users SET reset_hash=?, reset_exp=? WHERE id=?", (hashlib.sha256(tok.encode()).hexdigest(), ago(-0.0208), u["id"]))
    if u:
        notify(u["email"] or f"{u['username']} (in-app)", "ACRIS password reset code", f"Your one-time reset code is: {tok}\nIt expires in 30 minutes. If you did not request it, ignore this message.", "password_reset")
        notify_role("admin", f"Password reset requested for {key}", f"{key} asked to reset their password. If they have no email on file, read the code in Administration > Notifications and pass it on securely, or reset the password directly.", "security")
        audit("password_reset_requested", u, {}, entity=f"user:{u['id']}", request=request)
    return {"message": "If the account exists, a reset code has been sent. Codes expire after 30 minutes."}


@app.post("/api/reset-password")
def reset_password(r: Reset, request: Request):
    key = r.username.lower()
    if throttle("reset:" + key):
        raise HTTPException(429, "Too many attempts. Try again later.")
    with db.db() as con:
        u = con.execute("SELECT * FROM users WHERE username=?", (key,)).fetchone()
    good = bool(u and u["reset_hash"] and u["reset_exp"] and u["reset_exp"] > now() and hmac.compare_digest(hashlib.sha256(r.token.encode()).hexdigest(), u["reset_hash"]))
    if not good:
        FAILS.setdefault("reset:" + key, []).append(time.time())
        raise HTTPException(400, "The reset code is invalid or has expired.")
    enforce_policy(r.new_password, key)
    with db.db() as con:
        con.execute("UPDATE users SET pw=?, must_change=0, pv=pv+1, pw_changed=?, reset_hash=NULL, reset_exp=NULL, failed_attempts=0, locked=0 WHERE id=?", (hash_pw(r.new_password), now(), u["id"]))
    audit("password_reset", u, {}, entity=f"user:{u['id']}", request=request)
    return {"message": "Password updated. You can now log in."}


@app.post("/api/logout")
def logout(request: Request, u=Depends(require(allow_must_change=True))):
    audit("logout", u, {}, request=request)
    return {"ok": True}


@app.get("/api/me")
def me(u=Depends(require(allow_must_change=True))):
    return {"id": u["id"], "username": u["username"], "role": u["role"], "role_label": ROLE_LABEL[u["role"]], "model_auc": S.art.get("test_auc"),
            "model_version": S.art["version"], "must_change_password": bool(u["must_change"]), "last_login": u["last_login"], "thresholds": ml.get_thresholds(), "strict_rbac": core.STRICT_RBAC}


@app.post("/api/change-password")
def change_password(c: PwChange, request: Request, u=Depends(require(allow_must_change=True))):
    key = "pw:" + u["username"]
    if throttle(key):
        raise HTTPException(429, "Too many failed attempts. Try again in a few minutes.")
    if not check_pw(c.current_password, u["pw"]):
        FAILS.setdefault(key, []).append(time.time())
        audit("password_change_failed", u, {"reason": "wrong current password"}, request=request)
        raise HTTPException(401, "Current password is incorrect")
    if c.new_password == c.current_password:
        raise HTTPException(422, "The new password must be different from the current one.")
    enforce_policy(c.new_password, u["username"])
    pv = int(u["pv"] or 0) + 1
    with db.db() as con:
        con.execute("UPDATE users SET pw=?, must_change=0, pv=?, pw_changed=? WHERE id=?", (hash_pw(c.new_password), pv, now(), u["id"]))
    audit("password_change", u, {}, entity=f"user:{u['id']}", request=request)
    return {"token": make_token({"id": u["id"], "pv": pv}), "message": "Password changed. Other sessions were signed out."}


# ── Scoring ──────────────────────────────────────────────────────────────────
def risk_factors(b, lpi):
    f = []
    if b.loan_grade in "DEFG": f.append(f"Loan grade {b.loan_grade} (high-risk grade)")
    if b.cb_person_default_on_file == "Y": f.append("Previous default on credit file")
    if lpi > 0.30: f.append(f"Loan is {lpi:.0%} of annual income")
    if b.loan_int_rate > 15: f.append(f"High interest rate ({b.loan_int_rate}%)")
    if b.person_home_ownership == "RENT": f.append("Renting (no property collateral)")
    if b.cb_person_cred_hist_length <= 2: f.append("Thin credit file (2 years or less)")
    return f[:5]


def applicant_key(b):
    return national_id_ref(b.national_id) if b.national_id else b.applicant_ref


def stored_inputs(b):
    return json.dumps(b.model_dump(exclude=STORE_EXCLUDE))


@app.post("/api/predict")
def predict(b: Borrower, request: Request, save: bool = True, u=Depends(require("officer"))):
    t0 = time.perf_counter()
    row = {k: getattr(b, k) for k in MODEL_FIELDS}
    lpi = row["loan_amnt"] / row["person_income"]
    X, probs = ml.score_rows([row], S.art)
    p = float(probs[0])
    tier = ml.tier_of_pd(p)
    drivers = ml.explain(X, S.art)
    reasons = ml.reason_codes(drivers)
    latency = round((time.perf_counter() - t0) * 1000, 1)
    S.lat.append(latency)
    ref = applicant_key(b)
    ingest = connectors.fetch_sources(ref, get_setting("simulate_bureau_outage") == "1")
    pid = None
    if save:
        expl = json.dumps({"drivers": drivers[:10], "reasons": reasons, "model": S.art["version"], "thresholds": ml.get_thresholds()})
        with db.db() as c:
            pid = c.insert("INSERT INTO predictions(user_id,created,inputs,probability,band,applicant_ref,model_version,explanation,last_pd,last_scored) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (u["id"], now(), enc(stored_inputs(b)), p, tier, ref, S.art["version"], expl, p, now()))
        audit("score", u, {"tier": tier, "pd": round(p, 4), "model": S.art["version"], "latency_ms": latency}, entity=f"prediction:{pid}", request=request)
    return {"id": pid, "saved": save, "probability": round(p, 4), "credit_score": ml.score_of(p), "tier": tier, "action": ml.ACTION[tier], "decision": model_decision(tier),
            "loan_percent_income": round(lpi, 3), "risk_factors": risk_factors(b, lpi), "drivers": drivers[:6], "reasons": reasons, "model_version": S.art["version"],
            "latency_ms": latency, "applicant_ref": ref, "created": now(), "warnings": ingest["warnings"], "data_sources": ingest["sources"], "thresholds": ml.get_thresholds()}


@app.post("/api/counterfactual")
def counterfactual(b: Borrower, u=Depends(require("officer"))):
    return ml.counterfactuals({k: getattr(b, k) for k in MODEL_FIELDS}, S.art)


@app.post("/api/predict/batch")
def predict_batch(body: BatchIn, request: Request, u=Depends(require("officer"))):
    t0 = time.perf_counter()
    try:
        df = pd.read_csv(io.StringIO(body.csv), dtype=str, keep_default_na=False, skipinitialspace=True)
    except Exception:
        raise HTTPException(422, "Could not read the file as CSV.")
    df.columns = [str(c).strip().lower() for c in df.columns]
    missing = [f for f in MODEL_FIELDS if f not in df.columns]
    if missing:
        raise HTTPException(422, "Missing column(s): " + ", ".join(missing))
    if len(df) == 0:
        raise HTTPException(422, "The file has no data rows.")
    if len(df) > BATCH_MAX_ROWS:
        raise HTTPException(422, f"Too many rows ({len(df):,}). The limit is {BATCH_MAX_ROWS:,} per upload.")
    cats = ["person_home_ownership", "loan_intent", "loan_grade", "cb_person_default_on_file"]
    allowed = MODEL_FIELDS + ["applicant_ref", "national_id", "loan_tenure_months"]
    ok_rows, ok_idx, errors = [], [], {}
    for i, rec in enumerate(df.to_dict("records")):
        d = {k: str(rec.get(k, "")).strip() for k in allowed if k in rec}
        for k in cats:
            d[k] = d[k].upper()
        d = {k: v for k, v in d.items() if v != ""}
        try:
            ok_rows.append(Borrower.model_validate(d)); ok_idx.append(i)
        except ValidationError as e:
            errors[i] = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:3])
    results = {}
    if ok_rows:
        rows = [{k: getattr(b, k) for k in MODEL_FIELDS} for b in ok_rows]
        X, probs = ml.score_rows(rows, S.art)
        bases, m = ml.contribs_merged(X, S.art)
        for n, (i, b, r, p) in enumerate(zip(ok_idx, ok_rows, rows, probs)):
            p = float(p); tier = ml.tier_of_pd(p)
            md = ml.FEATURE_LABEL.get(bases[int(m[n].argmax())], "") if m[n].max() > 0.03 else "No dominant risk factor"
            results[i] = {"row": i + 2, "applicant_ref": applicant_key(b), "probability": round(p, 4), "credit_score": ml.score_of(p), "tier": tier, "action": ml.ACTION[tier],
                          "decision": model_decision(tier), "main_driver": md, "loan_amnt": r["loan_amnt"], "error": None}
    batch_id = secrets.token_hex(6)
    if body.save and results:
        ts, mv = now(), S.art["version"]
        args = []
        for n, (i, b) in enumerate(zip(ok_idx, ok_rows)):
            dr = sorted(zip(bases, m[n]), key=lambda kv: -abs(kv[1]))[:10]
            drivers = [{"feature": k, "impact": round(float(v), 3), "direction": "raises risk" if v > 0 else "lowers risk"} for k, v in dr]
            expl = json.dumps({"drivers": drivers, "reasons": ml.reason_codes(drivers), "model": mv, "thresholds": ml.get_thresholds()})
            args.append((u["id"], ts, enc(stored_inputs(b)), results[i]["probability"], results[i]["tier"], batch_id, applicant_key(b), mv, expl, results[i]["probability"], ts))
        with db.db() as c:
            c.executemany("INSERT INTO predictions(user_id,created,inputs,probability,band,batch_id,applicant_ref,model_version,explanation,last_pd,last_scored) VALUES(?,?,?,?,?,?,?,?,?,?,?)", args)
    out = [results[i] if i in results else {"row": i + 2, "error": errors[i]} for i in range(len(df))]
    scored = list(results.values())
    counts = {t: sum(r["tier"] == t for r in scored) for t in ml.TIER_NAMES}
    audit("batch_score", u, {"batch_id": batch_id, "file": body.filename, "rows": len(df), "scored": len(scored), "rejected": len(errors), "saved": bool(body.save and results)},
          entity=f"batch:{batch_id}", request=request)
    return {"batch_id": batch_id, "total": len(df), "scored": len(scored), "rejected": len(errors), "saved": bool(body.save and results), "counts": counts,
            "avg_pd": round(sum(r["probability"] for r in scored) / len(scored), 4) if scored else None, "elapsed_ms": round((time.perf_counter() - t0) * 1000),
            "rows": out, "model_version": S.art["version"]}


@app.post("/api/predictions/{pid}/review")
def review(pid: int, rv: Review, request: Request, u=Depends(require("officer", "risk_manager"))):
    with db.db() as c:
        r = c.execute(SELECT_P + "WHERE p.id=?", (pid,)).fetchone()
    if not r or (u["role"] == "officer" and r["user_id"] != u["id"]):
        raise HTTPException(404, "Assessment not found")
    model_dec = model_decision(ml.tier_of_pd(r["probability"]))
    with db.db() as c:
        c.execute("UPDATE predictions SET final_decision=?, review_note=?, reviewed_by=?, reviewed_at=? WHERE id=?", (rv.final_decision, rv.note.strip(), u["username"], now(), pid))
    overridden = rv.final_decision != model_dec and rv.final_decision != "MANUAL_REVIEW"
    audit("decision_override" if overridden else "decision_recorded", u, {"model": model_dec, "final": rv.final_decision, "note": rv.note.strip()[:200]}, entity=f"prediction:{pid}", request=request)
    if rv.final_decision == "APPROVED":
        ops.evaluate_loan(pid)
    with db.db() as c:
        r = c.execute(SELECT_P + "WHERE p.id=?", (pid,)).fetchone()
    return fmt(dict(r))


@app.post("/api/predictions/{pid}/outcome")
def record_outcome(pid: int, o: Outcome, request: Request, u=Depends(require("officer", "risk_manager"))):
    with db.db() as c:
        r = c.execute("SELECT * FROM predictions WHERE id=?", (pid,)).fetchone()
        if not r or (u["role"] == "officer" and r["user_id"] != u["id"]):
            raise HTTPException(404, "Assessment not found")
        c.execute("UPDATE predictions SET outcome=?, outcome_at=? WHERE id=?", (o.outcome, now(), pid))
        c.execute("UPDATE alerts SET status='Resolved', resolved_by=?, resolved_at=?, note=? WHERE prediction_id=? AND status<>'Resolved'", (u["username"], now(), f"Loan closed: {o.outcome}", pid))
    audit("outcome_recorded", u, {"outcome": o.outcome}, entity=f"prediction:{pid}", request=request)
    return {"ok": True}


@app.post("/api/outcomes/batch")
def outcomes_batch(b: OutcomesIn, request: Request, u=Depends(require("risk_manager"))):
    df = pd.read_csv(io.StringIO(b.csv), dtype=str, keep_default_na=False)
    df.columns = [c.strip().lower() for c in df.columns]
    if not {"id", "outcome"} <= set(df.columns):
        raise HTTPException(422, "The file needs the columns: id, outcome (REPAID or DEFAULTED)")
    n = bad = 0
    with db.db() as c:
        for _, r in df.iterrows():
            o = r["outcome"].strip().upper()
            if o not in ("REPAID", "DEFAULTED") or not r["id"].strip().isdigit():
                bad += 1
                continue
            n += c.execute("UPDATE predictions SET outcome=?, outcome_at=? WHERE id=?", (o, now(), int(r["id"]))).rowcount
    audit("outcomes_batch", u, {"updated": n, "rejected": bad}, request=request)
    return {"updated": n, "rejected": bad}


# ── History, export, model, compliance ───────────────────────────────────────
@app.get("/api/history")
def history(limit: int = Query(10, ge=1, le=200), offset: int = Query(0, ge=0), tier: Optional[str] = None, q: Optional[str] = None, u=Depends(require())):
    total, rows = query_rows(u, limit, offset, tier, q)
    return {"total": total, "rows": rows}


@app.get("/api/predictions/{pid}")
def prediction_detail(pid: int, request: Request, u=Depends(require())):
    with db.db() as c:
        r = c.execute(SELECT_P + "WHERE p.id=?", (pid,)).fetchone()
    if not r or (u["role"] == "officer" and r["user_id"] != u["id"]):
        raise HTTPException(404, "Assessment not found")
    audit("view_assessment", u, {}, entity=f"prediction:{pid}", request=request)
    return fmt(dict(r), with_explanation=True)


@app.get("/api/history/export", response_class=PlainTextResponse)
def export_history(request: Request, u=Depends(require())):
    _, rows = query_rows(u, 100000)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "created_utc", "officer", "applicant_ref", "batch_id", "age", "income", "home_ownership", "emp_length", "purpose", "grade", "loan_amount", "tenure_months",
                "interest_rate", "default_on_file", "credit_history_years", "pd", "credit_score", "tier", "recommended_action", "final_decision", "reviewed_by", "review_note",
                "outcome", "alert_level", "model_version"])
    for r in rows:
        i = r["inputs"]
        w.writerow([csv_safe(x) for x in [r["id"], r["created"], r["user"], r["applicant_ref"], r["batch_id"], i.get("person_age"), i.get("person_income"), i.get("person_home_ownership"),
                    i.get("person_emp_length"), i.get("loan_intent"), i.get("loan_grade"), i.get("loan_amnt"), i.get("loan_tenure_months"), i.get("loan_int_rate"),
                    i.get("cb_person_default_on_file"), i.get("cb_person_cred_hist_length"), r["probability"], r["credit_score"], r["tier"], r["action"], r["final_decision"],
                    r["reviewed_by"], r["review_note"], r["outcome"], r["alert_level"], r["model_version"]]])
    audit("export_history", u, {"rows": len(rows)}, request=request)
    return PlainTextResponse(out.getvalue(), headers={"Content-Disposition": "attachment; filename=acris_assessments.csv"})


@app.get("/api/model")
def model_info(u=Depends(require())):
    return {k: v for k, v in S.art["metrics"].items() if k != "shap_beeswarm"}


@app.get("/api/compliance")
def compliance_info(u=Depends(require())):
    return compliance.build(S.art["metrics"])


@app.get("/api/compliance/report", response_class=PlainTextResponse)
def compliance_report(request: Request, u=Depends(require())):
    audit("download_compliance_report", u, {}, request=request)
    return PlainTextResponse(compliance.to_markdown(S.art["metrics"]), headers={"Content-Disposition": "attachment; filename=ACRIS_compliance_report.md"})


# ── Audit log ────────────────────────────────────────────────────────────────
@app.get("/api/audit")
def audit_log(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0), action: Optional[str] = None, q: Optional[str] = None, u=Depends(require("admin", "compliance"))):
    where, args = [], []
    if action:
        where.append("action=?"); args.append(action)
    if q:
        where.append("(LOWER(username) LIKE ? OR LOWER(COALESCE(entity,'')) LIKE ?)"); args += [f"%{q[:40].lower()}%"] * 2
    w = ("WHERE " + " AND ".join(where)) if where else ""
    with db.db() as c:
        total = c.execute(f"SELECT COUNT(*) AS n FROM audit {w}", args).fetchone()["n"]
        rows = c.execute(f"SELECT * FROM audit {w} ORDER BY id DESC LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
        actions = [r["action"] for r in c.execute("SELECT DISTINCT action FROM audit ORDER BY action").fetchall()]
    return {"total": total, "actions": actions, "rows": [{**dict(r), "detail": json.loads(r["detail"] or "{}")} for r in rows]}


@app.get("/api/audit/verify")
def audit_verify(request: Request, u=Depends(require("admin", "compliance"))):
    res = verify_audit()
    audit("audit_verify", u, {"ok": res["ok"], "checked": res["checked"]}, request=request)
    return res


@app.get("/api/audit/export", response_class=PlainTextResponse)
def audit_export(request: Request, u=Depends(require("admin", "compliance"))):
    with db.db() as c:
        rows = c.execute("SELECT * FROM audit ORDER BY id").fetchall()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "ts_utc", "user", "action", "entity", "detail", "ip", "prev_hash", "hash"])
    for r in rows:
        w.writerow([r["id"], r["ts"]] + [csv_safe(x) for x in [r["username"], r["action"], r["entity"], r["detail"], r["ip"]]] + [r["prev_hash"], r["hash"]])
    audit("export_audit", u, {"rows": len(rows)}, request=request)
    return PlainTextResponse(out.getvalue(), headers={"Content-Disposition": "attachment; filename=acris_audit_log.csv"})


# ── Retention, data-subject requests, users, settings ────────────────────────
@app.get("/api/retention")
def retention_get(u=Depends(require("admin", "compliance"))):
    return ops.retention_info()


@app.put("/api/retention")
def retention_put(r: RetentionIn, request: Request, u=Depends(require("admin"))):
    if r.inputs_days > r.predictions_days:
        raise HTTPException(422, "Raw-input retention cannot be longer than prediction-log retention.")
    with db.db() as c:
        put_setting(c, "retention_inputs_days", r.inputs_days)
        put_setting(c, "retention_predictions_days", r.predictions_days)
        put_setting(c, "retention_audit_days", r.audit_days)
    audit("retention_policy_change", u, r.model_dump(), request=request)
    return ops.retention_info()


@app.post("/api/retention/run")
def retention_run(request: Request, u=Depends(require("admin"))):
    return ops.run_retention(u, request)


REF = r"^[A-Za-z0-9._-]{1,40}$"


def ref_hash(ref):
    return hashlib.sha256(ref.encode()).hexdigest()[:12]


def dsar_key(ref, nid):
    if not re.match(REF, ref):
        raise HTTPException(422, "Invalid applicant reference")
    return national_id_ref(ref) if nid else ref


@app.get("/api/dsar/{ref}")
def dsar_export(ref: str, request: Request, nid: bool = False, u=Depends(require("admin"))):
    key = dsar_key(ref, nid)
    with db.db() as c:
        rows = c.execute(SELECT_P + "WHERE p.applicant_ref=? ORDER BY p.id", (key,)).fetchall()
    audit("dsar_export", u, {"ref_hash": ref_hash(key), "records": len(rows)}, request=request)
    return {"applicant_ref": key, "records": [fmt(dict(r), with_explanation=True) for r in rows]}


@app.delete("/api/dsar/{ref}")
def dsar_erase(ref: str, request: Request, nid: bool = False, u=Depends(require("admin"))):
    key = dsar_key(ref, nid)
    with db.db() as c:
        ids = [r["id"] for r in c.execute("SELECT id FROM predictions WHERE applicant_ref=?", (key,)).fetchall()]
        for i in ids:
            c.execute("DELETE FROM alerts WHERE prediction_id=?", (i,))
        n = c.execute("DELETE FROM predictions WHERE applicant_ref=?", (key,)).rowcount
    audit("dsar_erase", u, {"ref_hash": ref_hash(key), "records": n}, request=request)
    return {"erased": n}


def user_row(r):
    return {k: r[k] for k in ("id", "username", "role", "active", "created", "last_login", "must_change", "locked", "email")}


@app.get("/api/users")
def users_list(u=Depends(require("admin"))):
    with db.db() as c:
        return [user_row(r) for r in c.execute("SELECT * FROM users ORDER BY id").fetchall()]


@app.post("/api/users")
def users_create(n: AdminNewUser, request: Request, u=Depends(require("admin"))):
    enforce_policy(n.password, n.username)
    try:
        with db.db() as c:
            uid = c.insert("INSERT INTO users(username,pw,role,active,must_change,pv,created,failed_attempts,locked,email) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (n.username.lower(), hash_pw(n.password), n.role, 1, 1, 0, now(), 0, 0, n.email))
    except Exception:
        raise HTTPException(409, "Username already taken")
    audit("user_create", u, {"role": n.role}, entity=f"user:{uid}", request=request)
    return {"id": uid, "username": n.username.lower(), "role": n.role}


@app.patch("/api/users/{uid}")
def users_patch(uid: int, p: UserPatch, request: Request, u=Depends(require("admin"))):
    with db.db() as c:
        t = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not t:
        raise HTTPException(404, "User not found")
    if t["id"] == u["id"] and (p.active is False or (p.role and p.role != "admin")):
        raise HTTPException(409, "You cannot disable or demote your own account.")
    temp = None
    with db.db() as c:
        if p.role:
            c.execute("UPDATE users SET role=?, pv=pv+1 WHERE id=?", (p.role, uid))
        if p.active is not None:
            c.execute("UPDATE users SET active=?, pv=pv+1 WHERE id=?", (int(p.active), uid))
        if p.email is not None:
            c.execute("UPDATE users SET email=? WHERE id=?", (p.email, uid))
        if p.unlock:
            c.execute("UPDATE users SET locked=0, failed_attempts=0 WHERE id=?", (uid,))
        if p.reset_password:
            temp = secrets.token_urlsafe(9) + "aA1!"
            c.execute("UPDATE users SET pw=?, must_change=1, pv=pv+1, locked=0, failed_attempts=0 WHERE id=?", (hash_pw(temp), uid))
    audit("user_update", u, {"role": p.role, "active": p.active, "reset_password": p.reset_password, "unlock": p.unlock}, entity=f"user:{uid}", request=request)
    return {"ok": True, "temporary_password": temp}


@app.get("/api/settings")
def settings_get(u=Depends(require("admin"))):
    return {"registration_open": get_setting("registration_open") == "1", "simulate_bureau_outage": get_setting("simulate_bureau_outage") == "1",
            "auto_retrain_monthly": get_setting("auto_retrain_monthly") == "1"}


@app.put("/api/settings")
def settings_put(s: SettingsIn, request: Request, u=Depends(require("admin"))):
    with db.db() as c:
        for k, v in s.model_dump().items():
            if v is not None:
                put_setting(c, k, "1" if v else "0")
    audit("settings_change", u, s.model_dump(), request=request)
    return settings_get(u)


@app.get("/api/notifications")
def notifications(limit: int = Query(50, ge=1, le=200), u=Depends(require("admin"))):
    with db.db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]


@app.get("/metrics", response_class=PlainTextResponse)
def metrics(request: Request):
    tok = os.environ.get("ACRIS_METRICS_TOKEN")
    if tok and request.headers.get("authorization") != f"Bearer {tok}":
        raise HTTPException(401, "Unauthorized")
    return PlainTextResponse(ops.prometheus(REQS))


app.include_router(ops.router)
app.mount("/", StaticFiles(directory=os.path.join(BASE, "..", "frontend"), html=True), name="frontend")


if __name__ == "__main__":
    import socket, webbrowser
    import uvicorn
    HOST, PORT = os.environ.get("ACRIS_HOST", "127.0.0.1"), int(os.environ.get("ACRIS_PORT", "8000"))

    def open_when_ready():
        for _ in range(900):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", PORT)) == 0:
                    webbrowser.open(f"http://127.0.0.1:{PORT}")
                    return
            time.sleep(1)

    if HOST == "127.0.0.1" and os.environ.get("ACRIS_NO_BROWSER") != "1":
        threading.Thread(target=open_when_ready, daemon=True).start()
    kw = {}
    if os.environ.get("ACRIS_SSL_CERT") and os.environ.get("ACRIS_SSL_KEY"):
        kw = {"ssl_certfile": os.environ["ACRIS_SSL_CERT"], "ssl_keyfile": os.environ["ACRIS_SSL_KEY"]}
    uvicorn.run(app, host=HOST, port=PORT, access_log=False, **kw)
