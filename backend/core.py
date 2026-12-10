"""Shared services: config, settings, AES-256-GCM encryption at rest, pseudonymisation, hash-chained audit log,
notifications (SMTP or in-app outbox), JWT auth with five SDS roles, assessment formatting."""
import os, json, hmac, hashlib, secrets, base64, time, threading, smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException, Depends, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import db, ml

BASE = os.path.dirname(os.path.abspath(__file__))
# Five SDS roles: Credit Officer, Risk Manager, Data Scientist, Compliance Officer, IT/System Administrator
ROLES = ("officer", "risk_manager", "data_scientist", "compliance", "admin")
ROLE_LABEL = {"officer": "Credit Officer", "risk_manager": "Risk Manager", "data_scientist": "Data Scientist", "compliance": "Compliance Officer", "admin": "IT / System Administrator"}
DEFAULT_ADMIN_PW = os.environ.get("ACRIS_ADMIN_PASSWORD") or "Admin@123"
# Default: the administrator account can use every screen (enter applicants, review, dashboards, administration), like a single-user install.
# Set ACRIS_STRICT_RBAC=1 for the SRS least-privilege mode where admin can only administer and the work is done by the role accounts.
STRICT_RBAC = os.environ.get("ACRIS_STRICT_RBAC", "0") == "1"
LOCKOUT_AFTER = 5
TOKEN_HOURS = 4


def load_secret():
    if os.environ.get("ACRIS_SECRET"):
        return os.environ["ACRIS_SECRET"]
    path = os.path.join(BASE, ".secret")
    if not os.path.exists(path):
        if not db.IS_PG and os.path.exists(db.SQLITE_PATH) and os.path.getsize(db.SQLITE_PATH) > 0:
            print("\nWARNING: an existing database was found but there is no .secret key file next to it. A new key is being created, so records "
                  "saved earlier cannot be read (they will show as empty). To keep them, copy the old backend/.secret file back and restart; "
                  "to start clean, delete backend/acris.db.\n", flush=True)
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    return open(path).read().strip()


SECRET = load_secret()
DATA_KEY = bytes.fromhex(os.environ["ACRIS_DATA_KEY"]) if os.environ.get("ACRIS_DATA_KEY") else hashlib.sha256((SECRET + "|data-at-rest").encode()).digest()
bearer = HTTPBearer(auto_error=False)


class State:
    art = None          # active champion artifacts
    lat = None          # recent scoring latencies
    scoring_count = 0


S = State()
from collections import deque
S.lat = deque(maxlen=1000)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


# ── Encryption at rest (AES-256-GCM) and pseudonymisation ──
def enc(text):
    n = os.urandom(12)
    return "v1:" + base64.urlsafe_b64encode(n + AESGCM(DATA_KEY).encrypt(n, text.encode(), None)).decode()


UNREADABLE = [0]       # records that could not be decrypted with the current key


def dec(text):
    """Decrypt stored data. A record written with a different key is treated as empty instead of crashing the page."""
    if not text or not str(text).startswith("v1:"):
        return text
    try:
        raw = base64.urlsafe_b64decode(text[3:])
        return AESGCM(DATA_KEY).decrypt(raw[:12], raw[12:], None).decode()
    except Exception:
        UNREADABLE[0] += 1
        return "{}"


def check_data_key():
    """At start-up: warn clearly if stored records were encrypted with a different key than the one in use."""
    with db.read() as c:
        rows = c.execute("SELECT inputs FROM predictions WHERE inputs LIKE 'v1:%' ORDER BY id DESC LIMIT 5").fetchall()
    bad = 0
    for r in rows:
        try:
            AESGCM(DATA_KEY).decrypt(base64.urlsafe_b64decode(r["inputs"][3:])[:12], base64.urlsafe_b64decode(r["inputs"][3:])[12:], None)
        except Exception:
            bad += 1
    if rows and bad == len(rows):
        print("\nWARNING: the saved assessments in this database were encrypted with a different key and cannot be read, so they will appear empty.\n"
              "  Fix 1: copy the .secret file from the folder that created acris.db into backend/ and restart.\n"
              "  Fix 2: start clean by deleting backend/acris.db (all saved assessments and users are lost).\n", flush=True)
    return bad == 0


def national_id_ref(nid):
    """Keyed SHA-256 (HMAC) of the national ID. The raw ID is never stored or logged (SDS: NationalIDHash)."""
    return "NID-" + hmac.new(hashlib.sha256((SECRET + "|nid").encode()).digest(), nid.strip().encode(), hashlib.sha256).hexdigest()[:20]


# ── Passwords ──
def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    return f"{salt}${hashlib.pbkdf2_hmac('sha256', pw.encode(), salt.encode(), 200_000).hex()}"


def check_pw(pw, stored):
    salt, _ = stored.split("$")
    return hmac.compare_digest(hash_pw(pw, salt), stored)


COMMON = {"password", "password1", "password123", "admin123", "admin@123", "qwerty123", "letmein123", "welcome123", "acris@123"}


def policy_errors(pw, username=""):
    import re
    e = []
    if len(pw) < 10: e.append("at least 10 characters")
    if not re.search(r"[a-z]", pw): e.append("a lowercase letter")
    if not re.search(r"[A-Z]", pw): e.append("an uppercase letter")
    if not re.search(r"\d", pw): e.append("a number")
    if not re.search(r"[^A-Za-z0-9]", pw): e.append("a symbol")
    if pw.lower() in COMMON: e.append("not a common or default password")
    if username and len(username) >= 3 and username.lower() in pw.lower(): e.append("must not contain the username")
    return e


def enforce_policy(pw, username=""):
    e = policy_errors(pw, username)
    if e:
        raise HTTPException(422, "Password needs: " + ", ".join(e) + ".")


# ── Settings ──
SETTING_DEFAULTS = {"registration_open": os.environ.get("ACRIS_OPEN_REGISTRATION", "0"), "retention_inputs_days": "1825", "retention_predictions_days": "2555",
                    "retention_audit_days": "2555", "thresholds": "0.05,0.15,0.30", "simulate_bureau_outage": "0", "auto_retrain_monthly": "1"}


def setting(c, key, default=None):
    r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def put_setting(c, key, value):
    _SCACHE.clear()
    c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


_SCACHE = {}


def get_setting(key, default=None):
    """Settings are read on hot paths (scoring), so they are cached for 10 s and the cache is cleared on every change."""
    hit = _SCACHE.get(key)
    if hit and time.time() - hit[0] < 10:
        return hit[1]
    with db.read() as c:
        v = setting(c, key, default if default is not None else SETTING_DEFAULTS.get(key))
    _SCACHE[key] = (time.time(), v)
    return v


def load_thresholds():
    ml.set_thresholds([float(x) for x in get_setting("thresholds").split(",")])


# ── Audit log (SHA-256 hash chain) ──
def audit(action, user=None, detail=None, entity=None, request=None, username=None):
    ts = now()
    uid = user["id"] if user is not None else None
    uname = (username or (user["username"] if user is not None else "system"))[:60]
    ip = request.client.host if request is not None and request.client else None
    d = json.dumps(detail or {}, sort_keys=True, separators=(",", ":"))
    with db.db(immediate=True) as c:
        last = c.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
        prev = last["hash"] if last else setting(c, "audit_anchor", "GENESIS")
        h = hashlib.sha256(f"{prev}|{ts}|{uid}|{uname}|{action}|{entity}|{d}|{ip}".encode()).hexdigest()
        c.insert("INSERT INTO audit(ts,user_id,username,action,entity,detail,ip,prev_hash,hash) VALUES(?,?,?,?,?,?,?,?,?)", (ts, uid, uname, action, entity, d, ip, prev, h))


def verify_audit():
    with db.db() as c:
        rows = c.execute("SELECT * FROM audit ORDER BY id").fetchall()
        prev = setting(c, "audit_anchor", "GENESIS")
    for r in rows:
        if r["prev_hash"] != prev:
            return {"ok": False, "checked": len(rows), "broken_at": r["id"], "reason": "chain link broken (a record was removed or reordered)"}
        h = hashlib.sha256(f"{r['prev_hash']}|{r['ts']}|{r['user_id']}|{r['username']}|{r['action']}|{r['entity']}|{r['detail']}|{r['ip']}".encode()).hexdigest()
        if h != r["hash"]:
            return {"ok": False, "checked": len(rows), "broken_at": r["id"], "reason": "record contents were modified"}
        prev = r["hash"]
    return {"ok": True, "checked": len(rows), "broken_at": None, "reason": None}


# ── Notifications: SMTP when configured, otherwise an in-app outbox ──
def notify(to_addr, subject, body, kind="info"):
    status = "queued (no SMTP configured)"
    host = os.environ.get("ACRIS_SMTP_HOST")
    if host and "@" in (to_addr or ""):
        try:
            m = EmailMessage()
            m["From"], m["To"], m["Subject"] = os.environ.get("ACRIS_SMTP_FROM", "acris@localhost"), to_addr, subject
            m.set_content(body)
            with smtplib.SMTP(host, int(os.environ.get("ACRIS_SMTP_PORT", "587")), timeout=10) as s:
                if os.environ.get("ACRIS_SMTP_USER"):
                    s.starttls()
                    s.login(os.environ["ACRIS_SMTP_USER"], os.environ.get("ACRIS_SMTP_PASSWORD", ""))
                s.send_message(m)
            status = "sent"
        except Exception as e:
            status = f"failed: {str(e)[:80]}"
    with db.db() as c:
        c.insert("INSERT INTO notifications(ts,to_addr,subject,body,kind,status) VALUES(?,?,?,?,?,?)", (now(), to_addr or "(in-app)", subject, body, kind, status))
    return status


def notify_role(role, subject, body, kind="info", user_id=None):
    with db.db() as c:
        if user_id:
            us = c.execute("SELECT username,email FROM users WHERE id=?", (user_id,)).fetchall()
        else:
            us = c.execute("SELECT username,email FROM users WHERE role=? AND active=1", (role,)).fetchall()
    for u in us:
        notify(u["email"] or f"{u['username']} (in-app)", subject, body, kind)


# ── Auth ──
def make_token(u):
    exp = datetime.now(timezone.utc) + timedelta(hours=TOKEN_HOURS)
    return jwt.encode({"sub": str(u["id"]), "pv": int(u["pv"] or 0), "exp": exp}, SECRET, algorithm="HS256")


def current_user(cred: HTTPAuthorizationCredentials = Depends(bearer)):
    if not cred:
        raise HTTPException(401, "Not authenticated")
    try:
        data = jwt.decode(cred.credentials, SECRET, algorithms=["HS256"])
        uid, pv = int(data["sub"]), int(data.get("pv", -1))
    except Exception:
        raise HTTPException(401, "Invalid or expired token")
    with db.read() as c:
        u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u or not u["active"] or u["locked"] or pv != int(u["pv"] or 0):
        raise HTTPException(401, "Session is no longer valid. Please log in again.")
    return u


def require(*roles, allow_must_change=False):
    def dep(u=Depends(current_user)):
        if u["must_change"] and not allow_must_change:
            raise HTTPException(403, "You must change your password before continuing.")
        if roles and u["role"] not in roles and not (u["role"] == "admin" and not STRICT_RBAC):
            raise HTTPException(403, "Your role is not permitted to do this.")
        return u
    return dep


# ── Assessments ──
DECISIONS = {"LOW": "APPROVED", "MEDIUM": "APPROVED", "HIGH": "MANUAL_REVIEW", "VERY_HIGH": "DECLINED"}


def tier_decision(tier):
    return ml.ACTION[tier]


def model_decision(tier):
    return DECISIONS[tier]


def fmt(r, with_explanation=False):
    p = r["probability"]
    tier = ml.tier_of_pd(p)
    inputs = json.loads(dec(r["inputs"]) or "{}")
    out = {"id": r["id"], "created": r["created"], "user": r.get("username") if hasattr(r, "get") else r["username"], "probability": round(p, 4),
           "credit_score": ml.score_of(p), "tier": tier, "action": ml.ACTION[tier], "decision": model_decision(tier), "inputs": inputs,
           "applicant_ref": r["applicant_ref"], "batch_id": r["batch_id"], "model_version": r["model_version"], "final_decision": r["final_decision"],
           "review_note": r["review_note"], "reviewed_by": r["reviewed_by"], "reviewed_at": r["reviewed_at"], "outcome": r["outcome"],
           "alert_level": r["alert_level"], "last_pd": r["last_pd"]}
    if with_explanation:
        out["explanation"] = json.loads(r["explanation"] or "null")
    return out


SELECT_P = "SELECT p.*, u.username AS username FROM predictions p JOIN users u ON u.id=p.user_id "


def sees_all(u):
    return u["role"] != "officer"


def query_rows(u, limit, offset=0, tier=None, q=None, decision=None, date_from=None, date_to=None, only_active=False):
    where, args = [], []
    if not sees_all(u):
        where.append("p.user_id=?"); args.append(u["id"])
    if tier in ml.TIER_NAMES:
        th = ml.get_thresholds()
        lo, hi = {"LOW": (0, th[0]), "MEDIUM": (th[0], th[1]), "HIGH": (th[1], th[2]), "VERY_HIGH": (th[2], 1.01)}[tier]
        where.append("p.probability>=? AND p.probability<?"); args += [lo, hi]
    if decision in ("APPROVED", "MANUAL_REVIEW", "DECLINED"):
        where.append("p.final_decision=?"); args.append(decision)
    if date_from:
        where.append("p.created>=?"); args.append(date_from)
    if date_to:
        where.append("p.created<=?"); args.append(date_to + "T23:59:59" if len(date_to) == 10 else date_to)
    if only_active:
        where.append("p.final_decision='APPROVED' AND p.outcome IS NULL")
    if q:
        like = f"%{q.strip()[:40].lower()}%"
        where.append("(LOWER(u.username) LIKE ? OR LOWER(COALESCE(p.applicant_ref,'')) LIKE ? OR CAST(p.id AS TEXT)=?)"); args += [like, like, q.strip()[:40]]
    w = ("WHERE " + " AND ".join(where) + " ") if where else ""
    base = "FROM predictions p JOIN users u ON u.id=p.user_id " + w
    with db.db() as c:
        total = c.execute("SELECT COUNT(*) AS n " + base, args).fetchone()["n"]
        rows = c.execute("SELECT p.*, u.username AS username " + base + "ORDER BY p.id DESC LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
    return total, [fmt(dict(r)) for r in rows]


def csv_safe(v):
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s
