"""Create demo users (one per SDS role) and realistic sample data so every dashboard has content.
Usage (app stopped):  cd backend && python seed_demo.py       Logins: officer1 / risk1 / scientist1 / compliance1 / admin
Passwords are printed. Demo users are NOT forced to change their password; delete them before any real use."""
import os, random, json
os.environ.setdefault("ACRIS_SCHEDULER", "0")
import db, ml, ops, main
from core import *

PW = "Demo@Acris2026!"


def mkuser(c, name, role, pw=PW, must_change=0):
    if not c.execute("SELECT 1 AS x FROM users WHERE username=?", (name,)).fetchone():
        c.insert("INSERT INTO users(username,pw,role,active,must_change,pv,created,failed_attempts,locked) VALUES(?,?,?,?,?,?,?,?,?)", (name, hash_pw(pw), role, 1, must_change, 0, now(), 0, 0))


def main_seed():
    main.init_app_db()
    ops.startup()
    with db.db() as c:
        for n, r in [("officer1", "officer"), ("officer2", "officer"), ("risk1", "risk_manager"), ("scientist1", "data_scientist"), ("compliance1", "compliance")]:
            mkuser(c, n, r)
        c.execute("UPDATE users SET pw=?, must_change=0 WHERE username='admin' AND must_change=1", (hash_pw(PW),))
        officers = [r["id"] for r in c.execute("SELECT id FROM users WHERE role='officer'").fetchall()]
        if c.execute("SELECT COUNT(*) AS n FROM predictions").fetchone()["n"] > 20:
            print("Sample data already present."); return
    rnd = random.Random(7)
    intents = ["PERSONAL", "EDUCATION", "MEDICAL", "VENTURE", "DEBTCONSOLIDATION", "HOMEIMPROVEMENT"]
    n_alert = 0
    for i in range(60):
        age = rnd.randint(21, 62); inc = rnd.randint(18, 140) * 1000; grade = rnd.choices("ABCDEFG", [22, 24, 20, 14, 10, 6, 4])[0]
        rate = {"A": 7.5, "B": 10.5, "C": 13, "D": 15.5, "E": 18, "F": 21, "G": 23}[grade] + rnd.uniform(-1, 1)
        row = {"person_age": age, "person_income": float(inc), "person_home_ownership": rnd.choice(["RENT", "MORTGAGE", "OWN", "RENT"]), "person_emp_length": float(rnd.randint(0, 20)),
               "loan_intent": rnd.choice(intents), "loan_grade": grade, "loan_amnt": float(rnd.randint(3, 35) * 1000), "loan_int_rate": round(rate, 2),
               "cb_person_default_on_file": "Y" if rnd.random() < 0.18 else "N", "cb_person_cred_hist_length": rnd.randint(1, 20)}
        X, p = ml.score_rows([row], S.art)
        p = float(p[0]); tier = ml.tier_of_pd(p); drivers = ml.explain(X, S.art)
        stored = dict(row, loan_tenure_months=rnd.choice([12, 24, 36, 48]), consent_alt_data=rnd.random() < 0.6)
        uid = rnd.choice(officers); ts = ago(rnd.uniform(0.1, 40))
        dec_ = {"LOW": "APPROVED", "MEDIUM": "APPROVED", "HIGH": rnd.choice(["MANUAL_REVIEW", "APPROVED", "DECLINED", None]), "VERY_HIGH": rnd.choice(["DECLINED", "DECLINED", "APPROVED", None])}[tier]
        with db.db() as c:
            pid = c.insert("INSERT INTO predictions(user_id,created,inputs,probability,band,applicant_ref,model_version,explanation,last_pd,last_scored,final_decision,review_note,reviewed_by,reviewed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (uid, ts, enc(json.dumps(stored)), p, tier, f"DEMO-{i + 1:03d}", S.art["version"], json.dumps({"drivers": drivers[:10], "reasons": ml.reason_codes(drivers), "model": S.art["version"], "thresholds": ml.get_thresholds()}), p, ts,
                            dec_, "Demo decision recorded by the seed script." if dec_ else None, "officer1" if dec_ else None, ts if dec_ else None))
    ops.run_early_warning(None, trigger="seed")
    with db.db() as c:       # close some loans with plausible outcomes so NPL rate, alert accuracy and drift have data
        for r in c.execute("SELECT id, probability FROM predictions WHERE final_decision='APPROVED'").fetchall()[:30]:
            c.execute("UPDATE predictions SET outcome=?, outcome_at=? WHERE id=?", ("DEFAULTED" if rnd.random() < r["probability"] * 1.1 else "REPAID", now(), r["id"]))
    ops.compute_drift(True, False)
    ops.make_backup()
    print(f"Seeded. Password for all demo users: {PW}")


if __name__ == "__main__":
    main_seed()
