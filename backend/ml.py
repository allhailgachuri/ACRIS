"""ACRIS ML core (v6): cleaning, features, SMOTE, five candidate models (LR baseline, Random Forest, XGBoost,
LightGBM, MLP "DNN"), Bayesian hyper-parameter search (Optuna TPE) with 5-fold CV, isotonic calibration, champion
selection (AUC gate + bias gate), SHAP TreeExplainer, bias audit, drift statistics (PSI, KS, Jensen-Shannon),
DeLong test for champion-challenger, counterfactual search, and a fast numpy scoring path."""
import os, pickle, time, platform, warnings
import numpy as np, pandas as pd
from datetime import datetime, timezone
from scipy import stats
from scipy.spatial.distance import jensenshannon
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import MinMaxScaler, OneHotEncoder
from sklearn.model_selection import train_test_split, StratifiedKFold
from joblib import Parallel, delayed
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.metrics import roc_auc_score, brier_score_loss, roc_curve, precision_score, recall_score, f1_score
from imblearn.over_sampling import SMOTE
from xgboost import XGBClassifier
from lightgbm import LGBMClassifier
import xgboost, sklearn

warnings.filterwarnings("ignore")
BASE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.environ.get("ACRIS_MODEL_DIR", os.path.join(BASE, "models"))
CSV_PATH = os.environ.get("ACRIS_CSV", os.path.join(BASE, "..", "data", "credit_risk_dataset.csv"))
FAST = os.environ.get("ACRIS_FAST") == "1"
USE_MLFLOW = os.environ.get("ACRIS_MLFLOW", "1") != "0"
N_JOBS = max(1, min(os.cpu_count() or 1, 4))
APP_VERSION = "6.0"
TARGETS = {"auc": 0.80, "precision": 0.85, "recall": 0.75, "f1": 0.80, "brier": 0.15, "latency_ms": 100}

# ── Tiers, actions, alert levels (SRS 2.2.5 / 2.2.6: PD < 5%, 5-15%, 15-30%, > 30%) ──
TIER_NAMES = ["LOW", "MEDIUM", "HIGH", "VERY_HIGH"]
ACTION = {"LOW": "Approve", "MEDIUM": "Conditional Approve", "HIGH": "Manual Review", "VERY_HIGH": "Decline"}
ALERT_OF = {"LOW": "NORMAL", "MEDIUM": "WATCH", "HIGH": "WARNING", "VERY_HIGH": "CRITICAL"}
ALERT_ACTION = {"NORMAL": "No action required", "WATCH": "Credit officer notified; enhanced monitoring recommended",
                "WARNING": "Proactive outreach recommended: financial counselling",
                "CRITICAL": "Immediate intervention: loan restructuring or repayment support"}
DEFAULT_THRESHOLDS = [0.05, 0.15, 0.30]
_TH = list(DEFAULT_THRESHOLDS)


def set_thresholds(th):
    th = [float(x) for x in th]
    if not (0 < th[0] < th[1] < th[2] < 1):
        raise ValueError("Thresholds must satisfy 0 < watch < warning < critical < 1")
    _TH[:] = th


def get_thresholds():
    return list(_TH)


def tier_of_pd(p, th=None):
    th = th or _TH
    return TIER_NAMES[0 if p < th[0] else 1 if p < th[1] else 2 if p < th[2] else 3]


def score_of(p):
    """Credit score on the SRS 0-1000 scale (higher is better)."""
    return int(round(1000 * (1 - p)))


PSI_BINS = [0, 0.02, 0.05, 0.10, 0.15, 0.20, 0.30, 0.45, 0.60, 0.80, 1.0001]
RAW_NUM = ["person_age", "person_income", "person_emp_length", "loan_amnt", "loan_int_rate", "cb_person_cred_hist_length"]
DRIFT_FEATURES = RAW_NUM + ["loan_percent_income"]

FEATURE_LABEL = {
    "loan_percent_income": "Loan size relative to income", "person_home_ownership": "Home ownership status",
    "person_income": "Annual income", "loan_grade": "Loan grade", "loan_int_rate": "Interest rate", "loan_intent": "Loan purpose",
    "person_emp_length": "Employment length", "cb_person_cred_hist_length": "Credit history length",
    "cb_person_default_on_file": "Previous default on file", "loan_amnt": "Loan amount", "person_age": "Applicant age",
    "income_stability_proxy": "Income stability (proxy)", "is_thin_file": "Thin credit file"}
REASON_UP = {
    "loan_percent_income": "The loan is large compared with the applicant's annual income",
    "person_home_ownership": "Home ownership status increased the assessed risk",
    "person_income": "Annual income level increased the assessed risk",
    "loan_grade": "The loan grade reflects higher assessed lender risk",
    "loan_int_rate": "The interest rate on the loan is high",
    "loan_intent": "The loan purpose is associated with higher default rates",
    "person_emp_length": "Employment history is short",
    "cb_person_cred_hist_length": "Credit history is short",
    "cb_person_default_on_file": "A previous default is recorded on the credit file",
    "loan_amnt": "The requested loan amount is high",
    "person_age": "Applicant age profile increased the assessed risk",
    "income_stability_proxy": "Income-stability indicators are limited",
    "is_thin_file": "The credit file is thin (little history)"}
REASON_DOWN = {
    "loan_percent_income": "The loan is modest compared with annual income",
    "person_home_ownership": "Home ownership status reduced the assessed risk",
    "person_income": "Annual income level reduced the assessed risk",
    "loan_grade": "The loan grade reflects lower assessed lender risk",
    "loan_int_rate": "The interest rate on the loan is moderate",
    "loan_intent": "The loan purpose is associated with lower default rates",
    "person_emp_length": "Employment history is established",
    "cb_person_cred_hist_length": "Credit history is established",
    "cb_person_default_on_file": "No previous default is recorded on the credit file",
    "loan_amnt": "The requested loan amount is modest",
    "person_age": "Applicant age profile reduced the assessed risk",
    "income_stability_proxy": "Income-stability indicators are strong",
    "is_thin_file": "The credit file has sufficient history"}


# ── Data preparation ──
def build_features(f):
    """Derived features. income_stability_proxy is a synthetic proxy (no M-Pesa data in this dataset)."""
    f = f.copy()
    f["income_stability_proxy"] = (f["cb_person_cred_hist_length"] * 0.40 + (f["person_income"] / 10000) * 0.30 + f["person_emp_length"] * 0.30).round(2)
    f["is_thin_file"] = (f["cb_person_cred_hist_length"] <= 2).astype(int)
    return f


def clean(raw):
    df = raw.drop_duplicates()
    n_dup = len(raw) - len(df)
    n_age = int((df["person_age"] > 100).sum())
    df = df[df["person_age"] <= 100].reset_index(drop=True)
    n_emp = int((df["person_emp_length"] > 60).sum())
    df.loc[df["person_emp_length"] > 60, "person_emp_length"] = np.nan
    calc = (df["loan_amnt"] / df["person_income"]).round(2)       # training/serving consistency: the API computes this ratio
    n_lpi = int(((calc - df["loan_percent_income"]).abs() > 0.0101).sum())
    df["loan_percent_income"] = calc
    return df, {"loan_percent_income_recomputed": n_lpi, "rows_raw": int(len(raw)), "duplicates_removed": int(n_dup), "age_over_100_removed": n_age,
                "employment_over_60_set_missing": n_emp, "rows_used": int(len(df)),
                "missing_values": {k: int(v) for k, v in df.isna().sum().items() if v > 0},
                "class_balance_default": round(float(df["loan_status"].mean()), 4)}


def fit_preprocessor(X, num_cols, cat_cols):
    num_imp = SimpleImputer(strategy="median").fit(X[num_cols])
    num = pd.DataFrame(num_imp.transform(X[num_cols]), columns=num_cols, index=X.index)
    bounds = {}
    for c in num_cols:
        if c != "is_thin_file":
            m, s = num[c].mean(), num[c].std()
            bounds[c] = (float(m - 3 * s), float(m + 3 * s))
            num[c] = num[c].clip(*bounds[c])
    scaler = MinMaxScaler().fit(num)
    cat_imp = SimpleImputer(strategy="most_frequent").fit(X[cat_cols])
    enc = OneHotEncoder(handle_unknown="ignore", sparse_output=False).fit(cat_imp.transform(X[cat_cols]))
    art = {"num_imputer": num_imp, "cat_imputer": cat_imp, "scaler": scaler, "encoder": enc, "clip_bounds": bounds, "num_cols": num_cols,
           "cat_cols": cat_cols, "feature_names": list(num_cols) + list(enc.get_feature_names_out(cat_cols))}
    art["fast"] = {"num_cols": num_cols, "min_": scaler.min_, "scale_": scaler.scale_,
                   "lo": np.array([bounds.get(c, (-np.inf, np.inf))[0] for c in num_cols]),
                   "hi": np.array([bounds.get(c, (-np.inf, np.inf))[1] for c in num_cols]),
                   "cats": [(c, list(cat)) for c, cat in zip(cat_cols, enc.categories_)]}
    return art


def apply_preprocessor(X, a):
    nc, cc = a["num_cols"], a["cat_cols"]
    num = pd.DataFrame(a["num_imputer"].transform(X[nc]), columns=nc, index=X.index)
    for c, (lo, hi) in a["clip_bounds"].items():
        num[c] = num[c].clip(lo, hi)
    num = pd.DataFrame(a["scaler"].transform(num), columns=nc, index=X.index)
    cat = pd.DataFrame(a["encoder"].transform(a["cat_imputer"].transform(X[cc])), columns=a["encoder"].get_feature_names_out(cc), index=X.index)
    return pd.concat([num, cat], axis=1)[a["feature_names"]]


def fast_matrix(rows, a):
    """Numpy-only preprocessing for the scoring path (same output as apply_preprocessor, ~10x faster)."""
    F = a["fast"]
    g = lambda k: np.fromiter((r[k] for r in rows), float, len(rows))
    age, inc, emp, amt, rate, hist = (g(k) for k in RAW_NUM)
    d = {"person_age": age, "person_income": inc, "person_emp_length": emp, "loan_amnt": amt, "loan_int_rate": rate,
         "cb_person_cred_hist_length": hist, "loan_percent_income": np.round(amt / inc, 2),
         "income_stability_proxy": np.round(hist * 0.40 + (inc / 10000) * 0.30 + emp * 0.30, 2), "is_thin_file": (hist <= 2).astype(float)}
    num = np.column_stack([d[c] for c in F["num_cols"]])
    num = np.clip(num, F["lo"], F["hi"]) * F["scale_"] + F["min_"]
    blocks = [num]
    for col, cats in F["cats"]:
        v = np.array([r[col] for r in rows])
        blocks.append((v[:, None] == np.array(cats)[None, :]).astype(float))
    return np.hstack(blocks)


PD_MIN, PD_MAX = 0.002, 0.998      # an isotonic calibrator can output exactly 0 or 1; no borrower is ever 0% or 100% certain


def calibrated(iso, raw):
    return np.clip(iso.predict(raw), PD_MIN, PD_MAX)


def predict_pd(X, a):
    X = np.asarray(X, dtype=float)
    return calibrated(a["calibrator"], a["model"].predict_proba(X)[:, 1])


def score_rows(rows, a):
    X = fast_matrix(rows, a)
    return X, predict_pd(X, a)


# ── Explanations: SHAP TreeExplainer (falls back to XGBoost native contributions) ──
_EXPL = {}


def _explainer(a):
    k = id(a["model"])
    if k not in _EXPL:
        try:
            import shap  # type: ignore
            _EXPL[k] = shap.TreeExplainer(a["model"])
        except Exception:
            _EXPL[k] = None
    return _EXPL[k]


def shap_matrix(X, a):
    X = np.asarray(X, dtype=float)
    ex = _explainer(a)
    if ex is not None:
        sv = ex.shap_values(X, check_additivity=False) if "check_additivity" in ex.shap_values.__code__.co_varnames else ex.shap_values(X)
        if isinstance(sv, list):
            sv = sv[1]
        sv = np.asarray(sv)
        return sv[:, :, 1] if sv.ndim == 3 else sv
    m = a["model"]
    if hasattr(m, "get_booster"):                      # XGBoost native contributions
        from xgboost import DMatrix
        return m.get_booster().predict(DMatrix(X), pred_contribs=True)[:, :-1]
    if hasattr(m, "booster_"):                         # LightGBM native contributions
        return m.booster_.predict(X, pred_contrib=True)[:, :-1]
    raise RuntimeError("SHAP is not installed and this model type has no built-in explanations (pip install shap)")


def contribs_merged(X, a):
    c = shap_matrix(X, a)
    bases, groups = [], {}
    for i, name in enumerate(a["feature_names"]):
        base = next((k for k in a["cat_cols"] if name.startswith(k + "_")), name)
        if base not in groups:
            groups[base] = []
            bases.append(base)
        groups[base].append(i)
    return bases, np.column_stack([c[:, groups[b]].sum(axis=1) for b in bases])


def explain(X, a, top=None):
    """Feature contributions for the first row of X, sorted by absolute impact."""
    bases, m = contribs_merged(np.asarray(X)[:1], a)
    ranked = sorted(zip(bases, m[0]), key=lambda kv: -abs(kv[1]))
    if top:
        ranked = ranked[:top]
    return [{"feature": k, "impact": round(float(v), 3), "direction": "raises risk" if v > 0 else "lowers risk"} for k, v in ranked]


def reason_codes(drivers, n=5):
    """Top positive and negative factors in plain English (SRS FR-05)."""
    up = [d for d in drivers if d["impact"] > 0.03 and d["feature"] in REASON_UP]
    dn = [d for d in drivers if d["impact"] < -0.03 and d["feature"] in REASON_DOWN]
    return {"adverse": [REASON_UP[d["feature"]] for d in up[:n]], "favourable": [REASON_DOWN[d["feature"]] for d in dn[:n]]}


def main_drivers(X, a):
    bases, m = contribs_merged(X, a)
    return [FEATURE_LABEL.get(bases[int(np.argmax(r))], "") if r.max() > 0.03 else "No dominant risk factor" for r in m]


# ── Counterfactuals (DiCE-style: smallest actionable changes that improve the tier) ──
def counterfactuals(row, a, th=None, k=3):
    th = th or _TH
    base_p = float(score_rows([row], a)[1][0])
    base_t = tier_of_pd(base_p, th)
    if base_t == "LOW":
        return {"base_pd": base_p, "tier": base_t, "suggestions": [], "note": "Already in the lowest risk tier."}
    target = TIER_NAMES[TIER_NAMES.index(base_t) - 1]
    cands = []
    for fa in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3):
        for fi in (1.0, 1.1, 1.25, 1.5, 2.0):
            for dr in (0.0, -1.0, -2.0, -3.0, -5.0):
                if (fa, fi, dr) == (1.0, 1.0, 0.0):
                    continue
                r = dict(row)
                r["loan_amnt"] = round(row["loan_amnt"] * fa)
                r["person_income"] = round(row["person_income"] * fi)
                r["loan_int_rate"] = max(0.0, round(row["loan_int_rate"] + dr, 2))
                cands.append((fa, fi, dr, r))
    X = fast_matrix([c[3] for c in cands], a)
    pds = predict_pd(X, a)
    ok = []
    for (fa, fi, dr, r), p in zip(cands, pds):
        if tier_of_pd(float(p), th) in TIER_NAMES[:TIER_NAMES.index(target) + 1]:
            effort = (1 - fa) + (fi - 1) * 0.7 + abs(dr) / 10
            ok.append((effort, fa, fi, dr, r, float(p)))
    ok.sort(key=lambda t: t[0])
    out, seen = [], set()
    # prefer single-factor changes (amount / income / rate), then combinations, each kind once
    for single_only in (True, False):
        for effort, fa, fi, dr, r, p in ok:
            kind = (fa < 1, fi > 1, dr < 0)
            if kind in seen or (single_only and sum(kind) != 1) or any(abs(o["new_pd"] - p) < 5e-4 for o in out):
                continue
            seen.add(kind)
            chg = []
            if fa < 1: chg.append(f"Reduce the loan amount from {row['loan_amnt']:,.0f} to {r['loan_amnt']:,.0f} ({(fa - 1) * 100:.0f}%)")
            if fi > 1: chg.append(f"Show verified income of {r['person_income']:,.0f} (+{(fi - 1) * 100:.0f}%, e.g. with a co-borrower)")
            if dr < 0: chg.append(f"Negotiate the interest rate down to {r['loan_int_rate']:.1f}%")
            out.append({"changes": chg, "new_pd": round(p, 4), "new_tier": tier_of_pd(p, th), "new_score": score_of(p)})
            if len(out) >= k:
                break
        if len(out) >= k:
            break
    return {"base_pd": round(base_p, 4), "tier": base_t, "target_tier": target, "suggestions": out,
            "note": "" if out else "No single combination of loan amount, income or rate reaches the next tier; a manual review is recommended."}


# ── Statistics: DeLong test, drift ──
def _midrank(x):
    J = np.argsort(x)
    Z = x[J]
    N = len(x)
    T = np.zeros(N)
    i = 0
    while i < N:
        j = i
        while j < N and Z[j] == Z[i]:
            j += 1
        T[i:j] = 0.5 * (i + j - 1) + 1
        i = j
    T2 = np.empty(N)
    T2[J] = T
    return T2


def delong_test(y, p1, p2):
    """Two-sided DeLong test for two correlated ROC AUCs (champion vs challenger on the same test rows)."""
    y = np.asarray(y).astype(int)
    order = (-y).argsort(kind="stable")
    y = y[order]
    P = np.vstack([np.asarray(p1, float), np.asarray(p2, float)])[:, order]
    m, n = int(y.sum()), int(len(y) - y.sum())
    pos, neg = P[:, :m], P[:, m:]
    tx = np.array([_midrank(r) for r in pos])
    ty = np.array([_midrank(r) for r in neg])
    tz = np.array([_midrank(r) for r in P])
    aucs = tz[:, :m].sum(1) / m / n - (m + 1.0) / (2.0 * n)
    v01 = (tz[:, :m] - tx) / n
    v10 = 1.0 - (tz[:, m:] - ty) / m
    S = np.cov(v01) / m + np.cov(v10) / n
    l = np.array([1, -1])
    var = float(l @ S @ l)
    z = (aucs[0] - aucs[1]) / np.sqrt(var) if var > 0 else 0.0
    return {"auc_a": float(aucs[0]), "auc_b": float(aucs[1]), "z": float(z), "p_value": float(2 * stats.norm.sf(abs(z)))}


def psi(live, ref_props, bins=PSI_BINS):
    counts = np.histogram(np.asarray(live, dtype=float), bins=bins)[0]
    cur = np.clip(counts / max(counts.sum(), 1), 1e-4, None)
    ref = np.clip(np.asarray(ref_props, dtype=float), 1e-4, None)
    return float(np.sum((cur - ref) * np.log(cur / ref))), (counts / max(counts.sum(), 1)).round(4).tolist()


def js_divergence(live, ref_props, bins=PSI_BINS):
    counts = np.histogram(np.asarray(live, dtype=float), bins=bins)[0].astype(float)
    if counts.sum() == 0:
        return 0.0
    return float(jensenshannon(counts / counts.sum() + 1e-9, np.asarray(ref_props) + 1e-9, base=2) ** 2)


def feature_psi_ks(ref, live_rows):
    """Per-feature PSI (decile bins of the reference) and KS statistic against the stored training sample."""
    out = {}
    for f in DRIFT_FEATURES:
        r = np.asarray(ref[f], float)
        r = r[~np.isnan(r)]
        l = np.array([x[f] for x in live_rows], float)
        l = l[~np.isnan(l)]
        if len(r) == 0 or len(l) == 0:
            continue
        edges = np.unique(np.quantile(r, np.linspace(0, 1, 11)))
        if len(edges) > 2:
            edges[0], edges[-1] = -np.inf, np.inf
            rp = np.histogram(r, bins=edges)[0] / len(r)
            v, _ = psi(l, rp, edges)
        else:
            v = 0.0                                     # (almost) constant feature: nothing to compare
        ks = stats.ks_2samp(r, l)
        out[f] = {"psi": round(float(v), 4), "ks": round(float(ks.statistic), 4), "ks_p": round(float(ks.pvalue), 4)}
    return out


# ── Metrics, bias audit ──
def _best_f1_threshold(y, p):
    """Operating threshold chosen on the calibration split (never on test data): maximise F1 among thresholds that meet the
    recall and precision targets with a safety margin; fall back to plain F1-maximisation if none qualifies."""
    ts = np.unique(np.quantile(p, np.linspace(0.05, 0.95, 181)))
    pr = [(t, precision_score(y, p >= t, zero_division=0), recall_score(y, p >= t), f1_score(y, p >= t)) for t in ts]
    ok = [r for r in pr if r[2] >= TARGETS["recall"] + 0.015 and r[1] >= TARGETS["precision"] + 0.02]
    return float(max(ok or pr, key=lambda r: r[3])[0])


def bias_audit(raw_te, y, p, thr, th):
    """Subgroup fairness at the operating threshold. Gender and location are not in the dataset (stated in the report)."""
    y = np.asarray(y)
    rows = []

    def add(group, label, mask):
        n = int(mask.sum())
        if n < 50:
            return
        yy, pp = y[mask], p[mask]
        pred = pp >= thr
        rows.append({"group": group, "segment": label, "n": n, "auc": round(float(roc_auc_score(yy, pp)), 4) if len(set(yy)) > 1 else None,
                     "mean_pd": round(float(pp.mean()), 4), "actual_default_rate": round(float(yy.mean()), 4),
                     "favourable_rate": round(float((pp < th[1]).mean()), 4),
                     "tpr": round(float(pred[yy == 1].mean()), 4) if (yy == 1).any() else None,
                     "fpr": round(float(pred[yy == 0].mean()), 4) if (yy == 0).any() else None})

    age = raw_te["person_age"].values
    for lbl, lo, hi in [("Under 25", 0, 25), ("25-34", 25, 35), ("35-49", 35, 50), ("50+", 50, 200)]:
        add("Age band", lbl, (age >= lo) & (age < hi))
    for v in sorted(raw_te["person_home_ownership"].unique()):
        add("Home ownership", v, (raw_te["person_home_ownership"] == v).values)
    ages = [r for r in rows if r["group"] == "Age band" and r["n"] >= 100]
    rates = [r["favourable_rate"] for r in ages]
    di = round(min(rates) / max(rates), 4) if len(rates) >= 2 and max(rates) > 0 else None
    tprs = [r["tpr"] for r in ages if r["tpr"] is not None]
    return {"slices": rows, "age_disparate_impact": di, "age_di_threshold": 0.80, "passes": bool(di is None or di >= 0.80),
            "age_tpr_gap": round(max(tprs) - min(tprs), 4) if len(tprs) >= 2 else None, "favourable_definition": "PD below the WARNING threshold (recommended Approve or Conditional Approve)",
            "not_available": ["gender", "geographic location", "employment sector"]}


# ── Candidate models ──
def _candidates(spw=None):
    return {
        "Logistic Regression (baseline)": lambda: LogisticRegression(max_iter=2000, C=1.0),
        "Random Forest": lambda: RandomForestClassifier(n_estimators=60 if FAST else 250, max_depth=14, min_samples_leaf=3, n_jobs=N_JOBS, random_state=42),
        "LightGBM": lambda: LGBMClassifier(n_estimators=200 if FAST else 400, learning_rate=0.05, num_leaves=31, subsample=0.8, subsample_freq=1,
                                           colsample_bytree=0.8, random_state=42, n_jobs=1, verbose=-1),
        "DNN (MLP)": lambda: MLPClassifier(hidden_layer_sizes=(64, 32), early_stopping=True, max_iter=150, random_state=42),
    }


SEARCH = {"n_estimators": (150, 500), "learning_rate": (0.02, 0.15), "max_depth": (3, 8), "subsample": (0.6, 1.0), "colsample_bytree": (0.5, 1.0),
          "min_child_weight": (1, 8), "reg_lambda": (0.5, 12.0)}
SPEC_XGB = {"n_estimators": 500, "max_depth": 6, "learning_rate": 0.05, "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 1, "reg_lambda": 1.0}


def json_safe(o):
    """Replace NaN / infinity with None and numpy types with plain Python so any value can be sent as JSON."""
    import math
    if isinstance(o, dict):
        return {str(k): json_safe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [json_safe(v) for v in o]
    if isinstance(o, np.ndarray):
        return json_safe(o.tolist())
    if isinstance(o, np.generic):
        return json_safe(o.item())
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    return o


def _fit_smote(factory, X, y):
    """SMOTE on the training data only, then fit. (Done by hand rather than through an sklearn/imblearn Pipeline, whose
    classifier detection breaks when the installed scikit-learn, imbalanced-learn and XGBoost versions do not match.)"""
    Xs, ys = SMOTE(random_state=42).fit_resample(X, y)
    clf = factory()
    clf.fit(Xs, ys)
    return clf


def _fold_auc(factory, X, y, tr, va):
    clf = _fit_smote(factory, X[tr], y[tr])
    return float(roc_auc_score(y[va], clf.predict_proba(X[va])[:, 1]))


def _cv(est_factory, X, y, folds, scoring="roc_auc"):
    """Stratified k-fold AUC with SMOTE inside each training fold. Errors are raised (never turned into NaN); if parallel
    workers fail (seen on some Windows setups) the folds are retried one after another."""
    X, y = np.asarray(X), np.asarray(y)
    splits = list(StratifiedKFold(folds, shuffle=True, random_state=42).split(X, y))
    try:
        scores = Parallel(n_jobs=N_JOBS)(delayed(_fold_auc)(est_factory, X, y, tr, va) for tr, va in splits)
    except Exception:
        scores = [_fold_auc(est_factory, X, y, tr, va) for tr, va in splits]
    return np.array(scores)


def _tune_xgb(X, y, folds, n_trials, log):
    """Bayesian optimisation (Optuna TPE) of XGBoost with SMOTE inside each CV fold. If optuna is not installed, falls back to
    random search over the same space so training still works. Returns (best, top5, method)."""
    try:
        import optuna  # type: ignore  (optional)
        optuna.logging.set_verbosity(optuna.logging.WARNING)
    except ImportError:
        optuna = None
    hist = []

    def evaluate(p):
        s = _cv(lambda: XGBClassifier(**p, eval_metric="auc", random_state=42, n_jobs=1), X, y, folds)
        hist.append({"params": p, "auc_mean": round(float(s.mean()), 4), "auc_std": round(float(s.std()), 4), "scores": s})
        log(f"  XGBoost trial {len(hist)}/{n_trials}: CV AUC {s.mean():.4f}")
        return float(s.mean())

    if optuna is None:
        log("  optuna is not installed: using random search instead (run: pip install optuna)")
        rng = np.random.RandomState(42)
        evaluate(dict(SPEC_XGB))
        for _ in range(n_trials - 1):
            evaluate({"n_estimators": int(rng.choice(range(150, 501, 50))), "learning_rate": float(np.exp(rng.uniform(np.log(0.02), np.log(0.15)))),
                      "max_depth": int(rng.randint(3, 9)), "subsample": float(rng.uniform(0.6, 1.0)), "colsample_bytree": float(rng.uniform(0.5, 1.0)),
                      "min_child_weight": int(rng.randint(1, 9)), "reg_lambda": float(np.exp(rng.uniform(np.log(0.5), np.log(12.0))))})
        method = "Random search (optuna not installed)"
    else:
        def obj(t):
            return evaluate({"n_estimators": t.suggest_int("n_estimators", *SEARCH["n_estimators"], step=50), "learning_rate": t.suggest_float("learning_rate", *SEARCH["learning_rate"], log=True),
                             "max_depth": t.suggest_int("max_depth", *SEARCH["max_depth"]), "subsample": t.suggest_float("subsample", *SEARCH["subsample"]),
                             "colsample_bytree": t.suggest_float("colsample_bytree", *SEARCH["colsample_bytree"]), "min_child_weight": t.suggest_int("min_child_weight", *SEARCH["min_child_weight"]),
                             "reg_lambda": t.suggest_float("reg_lambda", *SEARCH["reg_lambda"], log=True)})

        study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=42))
        study.enqueue_trial(dict(SPEC_XGB))      # first trial = the configuration written in the SRS
        study.optimize(obj, n_trials=n_trials)
        method = "Bayesian optimisation (Optuna TPE)"
    best = max(hist, key=lambda h: h["auc_mean"])
    return best, sorted(hist, key=lambda h: -h["auc_mean"])[:5], method


def _calibrate(factory, Xfit, yfit, Xcal, ycal):
    clf = _fit_smote(factory, Xfit, yfit)
    iso = IsotonicRegression(out_of_bounds="clip").fit(clf.predict_proba(Xcal)[:, 1], ycal)
    return clf, iso


def _op_metrics(y, p, thr):
    pr = p >= thr
    return {"threshold": round(float(thr), 4), "precision": round(float(precision_score(y, pr, zero_division=0)), 4),
            "recall": round(float(recall_score(y, pr)), 4), "f1": round(float(f1_score(y, pr)), 4)}


def _log_mlflow(rows, champion, payload, model, params):
    if not USE_MLFLOW:
        return None
    try:
        import logging, pathlib
        import mlflow  # type: ignore  (optional)
        for n in ("mlflow", "alembic"):
            logging.getLogger(n).setLevel(logging.ERROR)
    except Exception:
        return None
    try:
        uri = os.environ.get("MLFLOW_TRACKING_URI") or "sqlite:///" + os.path.join(BASE, "mlflow.db").replace("\\", "/")
        mlflow.set_tracking_uri(uri)
        name = "ACRIS-credit-risk"
        exp = mlflow.get_experiment_by_name(name)
        exp_id = exp.experiment_id if exp else mlflow.create_experiment(name, artifact_location=pathlib.Path(os.environ.get("ACRIS_MLRUNS", os.path.join(BASE, "mlruns"))).resolve().as_uri())
        with mlflow.start_run(experiment_id=exp_id, run_name=f"train-{payload['version']}") as run:
            mlflow.log_params(params)
            mlflow.log_metrics({"test_auc": payload["auc"], "test_gini": payload["gini"], "test_ks": payload["ks"], "test_brier": payload["brier"],
                                "precision": payload["operating"]["precision"], "recall": payload["operating"]["recall"], "f1": payload["operating"]["f1"],
                                "cv_auc_mean": payload["cv"]["mean"], "cv_auc_std": payload["cv"]["std"]})
            mlflow.set_tags({"model_version": payload["version"], "champion": champion, "dataset": "credit_risk_dataset.csv", "trigger": payload.get("trigger", "manual")})
            mlflow.log_dict({k: v for k, v in payload.items() if k not in ("shap_beeswarm",)}, "metrics.json")
            for r in rows:
                with mlflow.start_run(experiment_id=exp_id, run_name=r["name"], nested=True):
                    mlflow.log_metrics({"cv_auc_mean": r["cv_mean"], "test_auc": r["test_auc"], "brier": r["brier"], "f1": r["f1"]})
                    mlflow.set_tag("role", "champion" if r["name"] == champion else "benchmark")
            try:
                import mlflow.xgboost, mlflow.sklearn  # type: ignore
                (mlflow.xgboost if hasattr(model, "get_booster") else mlflow.sklearn).log_model(model, "model")
            except Exception:
                pass
            return {"tracking_uri": uri, "experiment": name, "run_id": run.info.run_id}
    except Exception as e:
        print("MLflow tracking skipped:", e)
        return None


# ── Training ──
def train(extra=None, version=None, trigger="initial", log=print):
    """Train all candidates, select the champion, build every report. `extra` = labelled outcomes appended to the TRAINING split only."""
    t0 = time.time()
    log("Training: loading and cleaning data")
    raw = pd.read_csv(CSV_PATH)
    df, dq = clean(raw)
    fe = build_features(df)
    X, y = fe.drop(columns=["loan_status"]), fe["loan_status"]
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)
    n_extra = 0
    if extra is not None and len(extra):
        ex = build_features(extra)
        Xtr = pd.concat([Xtr, ex.drop(columns=["loan_status"])[Xtr.columns]], ignore_index=True)
        ytr = pd.concat([ytr, ex["loan_status"]], ignore_index=True)
        n_extra = len(extra)
    nc = X.select_dtypes(include="number").columns.tolist()
    cc = X.select_dtypes(exclude="number").columns.tolist()
    art = fit_preprocessor(Xtr, nc, cc)
    Xp = apply_preprocessor(Xtr, art).values
    Xfit, Xcal, yfit, ycal = train_test_split(Xp, ytr.values, test_size=0.2, random_state=42, stratify=ytr.values)
    Xte_p = apply_preprocessor(Xte, art).values
    yte_v = yte.values
    folds = 3 if FAST else 5

    cands = _candidates()
    results, fitted = [], {}
    # XGBoost with Bayesian optimisation
    log("Tuning XGBoost (Bayesian optimisation, SMOTE inside each fold)")
    n_trials = 3 if FAST else 10
    tuner = "none (fast mode)"
    if FAST:
        best = {"params": dict(SPEC_XGB, n_estimators=150), "scores": _cv(lambda: XGBClassifier(**dict(SPEC_XGB, n_estimators=150), eval_metric="auc", random_state=42, n_jobs=1), Xfit, yfit, folds)}
        best["auc_mean"], best["auc_std"] = round(float(best["scores"].mean()), 4), round(float(best["scores"].std()), 4)
        top = [dict(best)]
    else:
        try:
            best, top, tuner = _tune_xgb(Xfit, yfit, folds, n_trials, log)
        except Exception as e:
            log(f"  XGBoost could not be tuned here ({type(e).__name__}: {str(e)[:120]}); it will be skipped.")
            best, top, tuner = {"params": dict(SPEC_XGB), "scores": None}, [], "XGBoost skipped (could not be trained in this environment)"
    xgb_params = best["params"]
    cands["XGBoost"] = lambda: XGBClassifier(**xgb_params, eval_metric="auc", random_state=42, n_jobs=1)
    order = ["Logistic Regression (baseline)", "Random Forest", "XGBoost", "LightGBM", "DNN (MLP)"]
    for name in order:
        if FAST and name == "DNN (MLP)":
            continue
        if name == "XGBoost" and best.get("scores") is None:
            continue
        log(f"Evaluating {name}")
        try:
            sc = best["scores"] if name == "XGBoost" else _cv(cands[name], Xfit, yfit, folds)
            clf, iso = _calibrate(cands[name], Xfit, yfit, Xcal, ycal)
        except Exception as e:
            if name.startswith("Logistic"):
                raise
            log(f"  Skipping {name}: it could not be trained here ({type(e).__name__}: {str(e)[:120]})")
            continue
        p_cal = calibrated(iso, clf.predict_proba(Xcal)[:, 1])
        thr = _best_f1_threshold(ycal, p_cal)
        pte = calibrated(iso, clf.predict_proba(Xte_p)[:, 1])
        fpr, tpr, _ = roc_curve(yte_v, pte)
        auc = float(roc_auc_score(yte_v, pte))
        op = _op_metrics(yte_v, pte, thr)
        results.append({"name": name, "tree": name in ("Random Forest", "LightGBM", "XGBoost"), "cv_mean": round(float(sc.mean()), 4), "cv_std": round(float(sc.std()), 4),
                        "cv_scores": [round(float(s), 4) for s in sc], "test_auc": round(auc, 4), "gini": round(2 * auc - 1, 4),
                        "ks": round(float((tpr - fpr).max()), 4), "brier": round(float(brier_score_loss(yte_v, pte)), 4), **op})
        fitted[name] = (clf, iso, pte, fpr, tpr, thr)

    baseline = next(r for r in results if r["name"].startswith("Logistic"))
    # Champion selection: tree-based (SHAP TreeExplainer), CV AUC >= 0.80, passes the bias gate; best CV AUC wins
    audits = {}
    for r in results:
        _, _, pte, _, _, thr = fitted[r["name"]]
        audits[r["name"]] = bias_audit(Xte, yte_v, pte, thr, DEFAULT_THRESHOLDS)
        r["bias_pass"] = audits[r["name"]]["passes"]
        r["eligible"] = bool(r["tree"] and r["cv_mean"] >= TARGETS["auc"] and r["bias_pass"])
    pool = [r for r in results if r["eligible"]] or [r for r in results if r["tree"]]
    champ = max(pool, key=lambda r: r["cv_mean"])
    for r in results:
        r["champion"] = r["name"] == champ["name"]
    clf, iso, pte, fpr, tpr, thr = fitted[champ["name"]]
    art["model"], art["calibrator"], art["model_name"] = clf, iso, champ["name"]
    art["test_pred"], art["y_test"] = pte, yte_v

    # Reports on the champion
    log("Building SHAP, bias and drift reports")
    rng = np.random.RandomState(42)
    idx = rng.choice(len(Xte_p), size=min(300, len(Xte_p)), replace=False)
    bases, sm = contribs_merged(Xte_p[idx], art)
    imp = np.abs(sm).mean(axis=0)
    topk = np.argsort(-imp)[:10]
    raw_idx = Xte.iloc[idx]
    swarm = []
    for j in topk:
        b = bases[j]
        col = raw_idx[b]
        v = col.astype(float).values if b in nc else col.astype("category").cat.codes.values.astype(float)
        v = (v - v.min()) / (v.max() - v.min()) if v.max() > v.min() else np.zeros_like(v)
        swarm.append({"feature": b, "mean_abs": round(float(imp[j]), 4), "points": [[round(float(s), 3), round(float(x), 3)] for s, x in zip(sm[:, j], v)]})
    ref_idx = rng.choice(len(Xte), size=min(1000, len(Xte)), replace=False)
    art["ref"] = {f: [x for x in Xte[f].iloc[ref_idx].astype(float).values.tolist() if x == x] for f in DRIFT_FEATURES}
    grid = np.linspace(0, 1, 41)
    ver = f"{version or APP_VERSION.split('.')[0] + '.1'}-{champ['name'].split()[0].lower()}"
    q = pd.qcut(pd.Series(pte).rank(method="first"), 10, labels=False)
    tiers = pd.Series([tier_of_pd(p) for p in pte])
    tier_tbl = {t: {"n": int((tiers == t).sum()), "actual_default_rate": round(float(yte_v[(tiers == t).values].mean()), 4) if (tiers == t).any() else None} for t in TIER_NAMES}
    metrics = {"version": ver, "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "trigger": trigger,
               "algorithm": f"{champ['name']} + SMOTE + isotonic calibration", "champion": champ["name"],
               "n_train": int(len(Xtr)), "n_extra_outcomes": n_extra, "n_test": int(len(Xte)), "base_default_rate": round(float(y.mean()), 4),
               "auc": champ["test_auc"], "gini": champ["gini"], "ks": champ["ks"], "brier": champ["brier"],
               "operating": {k: champ[k] for k in ("threshold", "precision", "recall", "f1")},
               "cv": {"folds": folds, "metric": "AUC-ROC", "mean": champ["cv_mean"], "std": champ["cv_std"], "fold_scores": champ["cv_scores"]},
               "candidates": results, "baseline_auc": baseline["test_auc"],
               "improvement_over_baseline_pct": round((champ["test_auc"] - baseline["test_auc"]) / baseline["test_auc"] * 100, 2),
               "tuning": {"method": tuner, "n_trials": n_trials if not FAST else 0,
                          "search_space": SEARCH, "best_params": xgb_params,
                          "top_trials": [{"rank": i + 1, "auc_mean": h["auc_mean"], "auc_std": h["auc_std"], "params": h["params"]} for i, h in enumerate(top)],
                          "smote": "SMOTE applied to training folds only (never to calibration or test data)"},
               "targets": TARGETS, "tier_validation": tier_tbl,
               "roc": [[round(float(x), 4), round(float(np.interp(x, fpr, tpr)), 4)] for x in grid],
               "reliability": [{"bin": int(b) + 1, "mean_pd": round(float(pte[(q == b).values].mean()), 4), "actual": round(float(yte_v[(q == b).values].mean()), 4)} for b in range(10)],
               "reference_pd": {"bins": PSI_BINS, "props": (np.histogram(pte, bins=PSI_BINS)[0] / len(pte)).round(4).tolist()},
               "bias_audit": audits[champ["name"]], "data_quality": dq,
               "features": {"numeric": nc, "categorical": cc, "n_model_inputs": len(art["feature_names"])},
               "shap_global": [{"feature": s["feature"], "mean_abs": s["mean_abs"]} for s in swarm], "shap_beeswarm": swarm,
               "top_features": [{"feature": s["feature"], "importance": s["mean_abs"]} for s in swarm[:8]],
               "environment": {"python": platform.python_version(), "xgboost": xgboost.__version__, "scikit_learn": sklearn.__version__, "pandas": pd.__version__}}
    try:
        import shap
        metrics["environment"]["shap"] = shap.__version__
    except Exception:
        pass
    metrics["training_seconds"] = round(time.time() - t0, 1)
    metrics = json_safe(metrics)
    art["test_auc"], art["metrics"], art["version"] = metrics["auc"], metrics, ver
    metrics["mlflow"] = _log_mlflow(results, champ["name"], metrics, clf, {**{f"xgb_{k}": v for k, v in xgb_params.items()}, "cv_folds": folds, "smote": True, "extra_outcomes": n_extra})
    os.makedirs(MODEL_DIR, exist_ok=True)
    art["path"] = os.path.join(MODEL_DIR, f"model_{ver}.pkl")
    with open(art["path"], "wb") as f:
        pickle.dump(art, f)
    log(f"Saved {ver}: champion {champ['name']}  test AUC {metrics['auc']}  CV {champ['cv_mean']}  ({metrics['training_seconds']}s)")
    return art


def load_art(path):
    with open(path, "rb") as f:
        return pickle.load(f)
