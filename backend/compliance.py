"""Compliance content for ACRIS: EU AI Act (high-risk AI system) and Kenya Data Protection Act 2019.
Single source of truth: the API serves it to the Compliance tab and build_docs.py renders it to Markdown.

Status values: IMPLEMENTED (delivered by this software), PARTIAL (software support, more work needed),
ORGANISATIONAL (cannot be met by code: the deploying organisation must act).
This is engineering documentation for a student project, not legal advice. Article and section numbers
should be checked against the current official texts before submission or deployment."""

DISCLAIMER = ("Engineering documentation prepared for a final-year project. It is not legal advice. Verify article and "
              "section references against the official texts, and confirm the dates from which high-risk obligations "
              "apply, before relying on this for a real deployment.")

CLASSIFICATION = ("Credit scoring of natural persons (assessing creditworthiness or establishing a credit score) is listed in "
                  "Annex III, point 5(b) of the EU AI Act, so ACRIS is treated as a HIGH-RISK AI system. The Act applies to "
                  "systems placed on the EU market or whose output is used in the EU; a Kenyan-only deployment may fall outside "
                  "its direct scope, but the project adopts the high-risk requirements as its governance baseline.")

EU_AI_ACT = [
    {"ref": "Art. 9", "title": "Risk management system", "status": "PARTIAL",
     "requirement": "A continuous, documented risk management process across the lifecycle.",
     "how": "Documented risk register (below), known-limitation disclosure in the app, tiered routing to human review, "
            "population-drift (PSI) and latency monitoring, and audit trail of overrides.",
     "gap": "A formal, periodically reviewed risk-management procedure owned by the deploying organisation."},
    {"ref": "Art. 10", "title": "Data and data governance", "status": "PARTIAL",
     "requirement": "Training/validation/test data governed, relevant, representative, examined for bias.",
     "how": "Automated data-quality report (duplicates, outliers, missing values), documented cleaning rules, "
            "train/calibration/test split, subgroup performance slices (age band, home ownership) in the model report.",
     "gap": "The public dataset is not Kenyan lender data, so representativeness is not established. Re-validate on local data."},
    {"ref": "Art. 11 / Annex IV", "title": "Technical documentation", "status": "IMPLEMENTED",
     "requirement": "Up-to-date technical documentation before the system is placed on the market.",
     "how": "This report is generated from the live trained model (metrics, tuning, CV, data quality, slices) and "
            "downloadable from the Compliance tab and docs/COMPLIANCE_REPORT.md. MLflow keeps every training run.",
     "gap": "Must be reviewed and kept up to date by the provider after each retraining."},
    {"ref": "Art. 12", "title": "Record-keeping (logging)", "status": "IMPLEMENTED",
     "requirement": "Automatic recording of events over the system's lifetime.",
     "how": "Tamper-evident audit log (SHA-256 hash chain, verifiable in the UI) covering logins, scoring, batch runs, "
            "overrides, exports, password changes, admin actions and retention purges. Each prediction stores the model version.",
     "gap": "Ship logs to write-once storage in production."},
    {"ref": "Art. 13", "title": "Transparency and information to deployers", "status": "IMPLEMENTED",
     "requirement": "Instructions for use, capabilities, limitations and accuracy disclosed to deployers.",
     "how": "Model & Governance tab (metrics, limitations), plain-language reason codes with every score, printable decision notice, "
            "intended-use statement in this report.", "gap": ""},
    {"ref": "Art. 14", "title": "Human oversight", "status": "IMPLEMENTED",
     "requirement": "Effective oversight by natural persons; ability to override or disregard the output.",
     "how": "The score gives a recommended action only. HIGH tier routes to manual review and MEDIUM to conditional approval. An officer records the final "
            "decision and must write a reason (minimum 10 characters); overrides are flagged and audited. Override rate is monitored.",
     "gap": "Operator training and competence requirements (see the User Training Manual)."},
    {"ref": "Art. 15", "title": "Accuracy, robustness and cybersecurity", "status": "PARTIAL",
     "requirement": "Appropriate accuracy, resilience and cybersecurity, declared in the documentation.",
     "how": "Accuracy declared (AUC, Gini, KS, Brier, calibration, 5-fold CV). Strict input validation, role-based access control, "
            "salted PBKDF2 password hashes, password policy, login throttling, token revocation on password change, "
            "security headers (CSP), CSV-injection protection.",
     "gap": "No adversarial or penetration testing; HTTPS termination and secret management are deployment tasks."},
    {"ref": "Art. 17", "title": "Quality management system", "status": "ORGANISATIONAL",
     "requirement": "Documented QMS covering design, testing, change control and incident handling.",
     "how": "Automated tests, MLflow run history and versioned artifacts support a QMS.",
     "gap": "Policies, roles, change-control and incident procedures must be written by the organisation."},
    {"ref": "Art. 26 / 27", "title": "Deployer obligations; fundamental-rights impact assessment", "status": "ORGANISATIONAL",
     "requirement": "Deployers use the system per instructions, assign oversight, keep logs, and (for credit scoring) assess fundamental-rights impact.",
     "how": "Logs are retained under a configurable policy; roles are separated (admin, officer, auditor).",
     "gap": "The lender must perform and file its own impact assessment."},
    {"ref": "Art. 43 / 47 / 49", "title": "Conformity assessment, declaration and registration", "status": "ORGANISATIONAL",
     "requirement": "Conformity assessment, EU declaration of conformity, CE marking, EU database registration.",
     "how": "Technical documentation (Annex IV) is the main input.", "gap": "Required only if the system is placed on the EU market."},
    {"ref": "Art. 86", "title": "Right to explanation of individual decision-making", "status": "IMPLEMENTED",
     "requirement": "Affected persons can obtain a clear explanation of the role of the system in a decision.",
     "how": "Every score returns TreeSHAP-based drivers and plain-language reasons; a printable decision notice states the outcome, "
            "the main factors and the right to human review.", "gap": ""},
]

DPA_2019 = [
    {"ref": "s. 25", "title": "Principles of data protection", "status": "IMPLEMENTED",
     "requirement": "Lawful, fair, purpose-limited, minimised, accurate, time-limited and secure processing.",
     "how": "Purpose limited to credit risk assessment; only the ten model inputs are stored; optional pseudonymous applicant reference "
            "(no names or national IDs); retention limits enforced automatically; access control and audit logging.", "gap": ""},
    {"ref": "s. 26", "title": "Rights of a data subject (access, rectification, erasure, objection)", "status": "PARTIAL",
     "requirement": "Data subjects may access, correct, delete data and object to processing.",
     "how": "Administrators can export (access) and permanently erase all records for an applicant reference; both actions are audited "
            "(the reference is stored only as a short hash). Re-scoring after correction is supported by submitting a new assessment.",
     "gap": "No in-place edit of a stored record, and no self-service portal for applicants."},
    {"ref": "s. 31", "title": "Data protection impact assessment (DPIA)", "status": "ORGANISATIONAL",
     "requirement": "A DPIA where processing is likely to pose a high risk to rights and freedoms.",
     "how": "Section 'DPIA inputs' below lists the facts a DPIA needs from this system.", "gap": "The controller must complete and file the DPIA."},
    {"ref": "s. 35", "title": "Automated individual decision-making", "status": "IMPLEMENTED",
     "requirement": "A person should not be subject to a decision based solely on automated processing that significantly affects them.",
     "how": "The system recommends; a human officer records the final decision. Reasons are provided and an applicant can ask for review.", "gap": ""},
    {"ref": "s. 41", "title": "Data protection by design and by default", "status": "IMPLEMENTED",
     "requirement": "Build safeguards in from the start.",
     "how": "Closed self-registration by default, forced password change, role separation, minimal storage, retention by default, "
            "consent/privacy-notice confirmation before each assessment.", "gap": ""},
    {"ref": "s. 43", "title": "Notification of personal data breach", "status": "ORGANISATIONAL",
     "requirement": "Notify the Data Commissioner (within 72 hours of becoming aware) and affected persons.",
     "how": "The tamper-evident audit log supports detection and reconstruction of what was accessed.",
     "gap": "A breach-response procedure and contact points."},
    {"ref": "s. 18 / 24", "title": "Registration as data controller; Data Protection Officer", "status": "ORGANISATIONAL",
     "requirement": "Register with the Office of the Data Protection Commissioner; designate a DPO where required.",
     "how": "-", "gap": "Organisational filing."},
    {"ref": "ss. 48-50", "title": "Cross-border transfer", "status": "PARTIAL",
     "requirement": "Safeguards before personal data leaves Kenya.",
     "how": "All data stays in the local database and model files; no third-party calls are made (fonts aside, loaded by the browser).",
     "gap": "Apply safeguards if the deployment uses a cloud region outside Kenya."},
]

RISKS = [
    ("Training data not representative of Kenyan borrowers", "Re-validate on local lender data before real decisions; monitor drift (PSI).", "High"),
    ("Possible target leakage through loan_grade and loan_int_rate", "Disclosed; test removing them and compare AUC; ensure they exist at application time.", "Medium"),
    ("Synthetic income-stability proxy mistaken for M-PESA data", "Labelled as a proxy everywhere; replace with real mobile-money features when available.", "Medium"),
    ("Age used as a model input may create unfair outcomes for age groups", "Subgroup slices reported; legal review of use of age; consider removal.", "Medium"),
    ("Automation bias (officers rubber-stamping recommendations)", "Mandatory written reason; override-rate monitoring; training.", "Medium"),
    ("Model drift after deployment", "PSI monitor and scheduled retraining with MLflow tracking.", "Medium"),
    ("Unauthorised access to applicant data", "RBAC, password policy, throttling, audit log, retention limits, AES-256-GCM encryption of stored borrower data.", "Medium"),
]

INTENDED_USE = ("Decision SUPPORT for credit officers assessing unsecured consumer loan applications. Not for fully automated "
                "approval or decline, not for employment, insurance or tenancy decisions, and not validated for corporate lending.")

DPIA_INPUTS = [
    "Purpose: credit risk assessment of loan applicants (decision support).",
    "Data categories: age, income, home ownership, employment length, loan purpose, grade, amount, interest rate, previous default flag, credit-history length; optional pseudonymous applicant reference.",
    "Data subjects: loan applicants. No special-category data is collected.",
    "Recipients: authorised users of the lender only (roles: admin, officer, auditor).",
    "Retention (SRS 3.2.5): raw inputs anonymised after 5 years; scores and SHAP explanation logs deleted after 7 years; audit log kept 7 years (all configurable).",
    "Automated decisions: recommendation only; human final decision with recorded reason.",
    "Security measures: see Art. 15 row; data stays on the deployment host.",
    "Residual risks: see the risk register in this report.",
]

ANNEX_IV = [
    "1. General description (intended purpose, version, hardware/software, interaction with other systems)",
    "2. Development process (data, design choices, training methodology, tuning, validation and testing)",
    "3. Monitoring, functioning and control (capabilities, limitations, human oversight measures)",
    "4. Appropriateness of performance metrics",
    "5. Risk management system",
    "6. Changes made through the lifecycle",
    "7. Standards applied",
    "8. EU declaration of conformity (organisational)",
    "9. Post-market monitoring plan",
]


def build(m):
    """Structured compliance payload for the API (m = model metrics dict)."""
    return {"disclaimer": DISCLAIMER, "classification": CLASSIFICATION, "intended_use": INTENDED_USE,
            "eu_ai_act": EU_AI_ACT, "dpa_2019": DPA_2019, "risks": [{"risk": r, "mitigation": x, "level": l} for r, x, l in RISKS],
            "dpia_inputs": DPIA_INPUTS, "annex_iv": ANNEX_IV,
            "model": {"version": m["version"], "trained_at": m["trained_at"], "auc": m["auc"]}}


def to_markdown(m):
    """Technical documentation (Annex IV structure) generated from the live model metrics."""
    L = []
    w = L.append
    w("# ACRIS Compliance and Technical Documentation Report\n")
    w(f"Model version **{m['version']}**, trained {m['trained_at']}. Generated automatically from the trained model.\n")
    w(f"> {DISCLAIMER}\n")
    w("## 1. General description (Annex IV, 1)\n")
    w(f"- **System:** ACRIS, AI-Powered Credit Risk Intelligence System (FastAPI service, browser front end, SQLite store).")
    w(f"- **Intended use:** {INTENDED_USE}")
    w(f"- **Classification:** {CLASSIFICATION}")
    w(f"- **Champion:** {m['algorithm']}. Benchmarked against: " + ", ".join(f"{r['name']} (CV AUC {r['cv_mean']}, test AUC {r['test_auc']})" for r in m["candidates"]) + ".")
    env = m.get("environment", {})
    w(f"- **Software:** Python {env.get('python')}, XGBoost {env.get('xgboost')}, scikit-learn {env.get('scikit_learn')}, pandas {env.get('pandas')}.\n")
    dq = m["data_quality"]
    w("## 2. Development process (Annex IV, 2) and data governance (Art. 10)\n")
    w(f"- **Dataset:** credit_risk_dataset.csv, {dq['rows_raw']:,} rows; {dq['duplicates_removed']:,} duplicates removed; "
      f"{dq['age_over_100_removed']} implausible ages removed; {dq['employment_over_60_set_missing']} implausible employment lengths set to missing; "
      f"{dq['rows_used']:,} rows used. Default rate {dq['class_balance_default']:.1%}.")
    w(f"- **Missing values:** {', '.join(f'{k}: {v}' for k, v in dq['missing_values'].items()) or 'none'} (median/most-frequent imputation fitted on training data only).")
    w(f"- **Split:** {m['n_train']:,} training, {m['n_test']:,} held-out test (stratified, seed 42); 20% of training held back to calibrate probabilities (isotonic).")
    t = m["tuning"]
    w(f"- **Tuning:** {t['method']}, {t.get('n_trials', 0)} trials, {m['cv']['folds']}-fold stratified cross-validation on the fitting split only; the first trial is the SRS configuration. XGBoost parameters: `{t['best_params']}`. {t['smote']}.")
    w(f"- **Improvement over the logistic-regression baseline:** {m['improvement_over_baseline_pct']}% relative AUC (baseline {m['baseline_auc']}); the SRS aim of 15% is {'met' if m['improvement_over_baseline_pct'] >= 15 else 'not met on this dataset because the baseline is already strong'}.")
    w(f"- **Operating point:** threshold {m['operating']['threshold']} (chosen on the calibration split): precision {m['operating']['precision']}, recall {m['operating']['recall']}, F1 {m['operating']['f1']}.")
    w(f"- **Cross-validation AUC:** {m['cv']['mean']} ± {m['cv']['std']} (folds: {m['cv']['fold_scores']}).")
    if m.get("mlflow"):
        w(f"- **Experiment tracking:** MLflow experiment `{m['mlflow']['experiment']}`, run `{m['mlflow']['run_id']}`.")
    w("- **Method note:** preprocessing (imputation, clipping, scaling) is fitted on the training split before cross-validation; "
      "for tree models the leakage this could cause is negligible, but a strict pipeline would refit it inside each fold.\n")
    w("## 3. Monitoring, functioning and control (Annex IV, 3; Art. 13-14)\n")
    w("- Tiers (SRS): LOW PD < 5% (Approve), MEDIUM 5-15% (Conditional Approve), HIGH 15-30% (Manual Review), VERY HIGH > 30% (Decline). Thresholds are configurable by the Risk Manager and audited.")
    w("- A human officer records the final decision with a written reason; overrides are flagged and audited.")
    w("- Explanations: TreeSHAP contributions from XGBoost plus plain-language reason codes.")
    w("- Known limitations: public dataset (not Kenyan lender data); loan_grade / loan_int_rate may leak lender judgement; "
      "income_stability_proxy is synthetic (no M-PESA data); single temporal snapshot.\n")
    w("## 4. Performance metrics (Annex IV, 4; Art. 15)\n")
    w("| Metric | Value |\n|---|---|")
    for k, lab in [("auc", "AUC-ROC (test)"), ("gini", "Gini"), ("ks", "KS statistic"), ("brier", "Brier score")]:
        w(f"| {lab} | {m[k]} |")
    w(f"| AUC-ROC ({m['cv']['folds']}-fold CV) | {m['cv']['mean']} ± {m['cv']['std']} |\n")
    w("Tier validation (held-out test set):\n")
    w("| Tier | Applicants | Actual default rate |\n|---|---|---|")
    for k, v in m["tier_validation"].items():
        w(f"| {k} | {v['n']} | {'-' if v['actual_default_rate'] is None else format(v['actual_default_rate'], '.1%')} |")
    w("\nSubgroup performance (bias monitoring; reported, not a fairness guarantee):\n")
    w("| Group | Segment | n | AUC | Mean PD | Actual default | Favourable-outcome rate |\n|---|---|---|---|---|---|---|")
    for s in m["bias_audit"]["slices"]:
        w(f"| {s['group']} | {s['segment']} | {s['n']} | {s['auc']} | {s['mean_pd']:.1%} | {s['actual_default_rate']:.1%} | {s['favourable_rate']:.1%} |")
    ba = m["bias_audit"]
    w(f"\nAge disparate-impact ratio (favourable-outcome rate, lowest / highest age band): **{ba['age_disparate_impact']}** against a gate of {ba['age_di_threshold']} ({'passed' if ba['passes'] else 'FAILED'}). Not available in the dataset: {', '.join(ba['not_available'])}.")
    w("\n## 5. Risk management (Annex IV, 5; Art. 9)\n")
    w("| Risk | Mitigation | Level |\n|---|---|---|")
    for r, x, l in RISKS:
        w(f"| {r} | {x} | {l} |")
    w("\n## 6. Lifecycle changes (Annex IV, 6)\n")
    w("| Version | Change |\n|---|---|\n| 3.0 | Gradient-boosting model, JWT login, history |\n"
      "| 4.0 | XGBoost + calibration, model-based explanations, validation tab, throttling |\n"
      "| 5.0 | Password change, batch scoring, audit log, retention and DSAR, human review, MLflow, 5-fold CV and tuning, monitoring, compliance documentation |\n"
      "| 6.0 | SRS/SDS alignment: five roles, SRS tiers and 0-1000 score, five candidate models with SMOTE and Bayesian tuning, SHAP TreeExplainer, early-warning alerts, drift monitoring with champion-challenger (DeLong), PostgreSQL option, encryption at rest, backups, reports |\n")
    w("## 7. Standards applied (Annex IV, 7)\n")
    w("OWASP ASVS-style controls for authentication and input validation; SR 11-7 style model-validation practice (benchmarking, calibration, back-testing). No harmonised EU standard is claimed.\n")
    w("## 8. Declaration of conformity (Annex IV, 8)\n")
    w("Organisational: not applicable until the system is placed on the EU market.\n")
    w("## 9. Post-market monitoring plan (Annex IV, 9)\n")
    w("Monitor PSI of the score distribution (alert at 0.25), p95 latency against the 100 ms target, override rate, and subgroup approval rates; "
      "retrain and re-document when PSI is high or on a schedule agreed with the model owner.\n")
    w("## 10. EU AI Act requirement mapping\n")
    w("| Ref | Requirement | Status | How ACRIS meets it | Remaining gap |\n|---|---|---|---|---|")
    for x in EU_AI_ACT:
        w(f"| {x['ref']} | {x['title']} | {x['status']} | {x['how']} | {x['gap'] or '-'} |")
    w("\n## 11. Kenya Data Protection Act 2019 mapping\n")
    w("| Ref | Topic | Status | How ACRIS meets it | Remaining gap |\n|---|---|---|---|---|")
    for x in DPA_2019:
        w(f"| {x['ref']} | {x['title']} | {x['status']} | {x['how']} | {x['gap'] or '-'} |")
    w("\n## 12. DPIA inputs\n")
    for d in DPIA_INPUTS:
        w(f"- {d}")
    w("")
    return "\n".join(L)
