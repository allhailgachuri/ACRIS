# ACRIS Compliance and Technical Documentation Report

Model version **6.1-lightgbm**, trained 2026-11-24T05:57:44+00:00. Generated automatically from the trained model.

> Engineering documentation prepared for a final-year project. It is not legal advice. Verify article and section references against the official texts, and confirm the dates from which high-risk obligations apply, before relying on this for a real deployment.

## 1. General description (Annex IV, 1)

- **System:** ACRIS, AI-Powered Credit Risk Intelligence System (FastAPI service, browser front end, SQLite store).
- **Intended use:** Decision SUPPORT for credit officers assessing unsecured consumer loan applications. Not for fully automated approval or decline, not for employment, insurance or tenancy decisions, and not validated for corporate lending.
- **Classification:** Credit scoring of natural persons (assessing creditworthiness or establishing a credit score) is listed in Annex III, point 5(b) of the EU AI Act, so ACRIS is treated as a HIGH-RISK AI system. The Act applies to systems placed on the EU market or whose output is used in the EU; a Kenyan-only deployment may fall outside its direct scope, but the project adopts the high-risk requirements as its governance baseline.
- **Champion:** LightGBM + SMOTE + isotonic calibration. Benchmarked against: Logistic Regression (baseline) (CV AUC 0.874, test AUC 0.8709), Random Forest (CV AUC 0.9281, test AUC 0.9222), XGBoost (CV AUC 0.9415, test AUC 0.9367), LightGBM (CV AUC 0.9419, test AUC 0.9377), DNN (MLP) (CV AUC 0.9085, test AUC 0.9076).
- **Software:** Python 3.12.3, XGBoost 3.4.1, scikit-learn 1.9.1, pandas 3.0.6.

## 2. Development process (Annex IV, 2) and data governance (Art. 10)

- **Dataset:** credit_risk_dataset.csv, 32,581 rows; 165 duplicates removed; 5 implausible ages removed; 2 implausible employment lengths set to missing; 32,411 rows used. Default rate 21.9%.
- **Missing values:** person_emp_length: 889, loan_int_rate: 3094 (median/most-frequent imputation fitted on training data only).
- **Split:** 25,928 training, 6,483 held-out test (stratified, seed 42); 20% of training held back to calibrate probabilities (isotonic).
- **Tuning:** Bayesian optimisation (Optuna TPE), 10 trials, 5-fold stratified cross-validation on the fitting split only; the first trial is the SRS configuration. XGBoost parameters: `{'n_estimators': 500, 'learning_rate': 0.05, 'max_depth': 6, 'subsample': 0.8, 'colsample_bytree': 0.8, 'min_child_weight': 1, 'reg_lambda': 1.0}`. SMOTE applied to training folds only (never to calibration or test data).
- **Improvement over the logistic-regression baseline:** 7.67% relative AUC (baseline 0.8709); the SRS aim of 15% is not met on this dataset because the baseline is already strong.
- **Operating point:** threshold 0.3043 (chosen on the calibration split): precision 0.8542, recall 0.7687, F1 0.8092.
- **Cross-validation AUC:** 0.9419 ± 0.0027 (folds: [0.9401, 0.9446, 0.9445, 0.9376, 0.9427]).
- **Experiment tracking:** MLflow experiment `ACRIS-credit-risk`, run `b0fe59083d0d42348398c5370e4a8acf`.
- **Method note:** preprocessing (imputation, clipping, scaling) is fitted on the training split before cross-validation; for tree models the leakage this could cause is negligible, but a strict pipeline would refit it inside each fold.

## 3. Monitoring, functioning and control (Annex IV, 3; Art. 13-14)

- Tiers (SRS): LOW PD < 5% (Approve), MEDIUM 5-15% (Conditional Approve), HIGH 15-30% (Manual Review), VERY HIGH > 30% (Decline). Thresholds are configurable by the Risk Manager and audited.
- A human officer records the final decision with a written reason; overrides are flagged and audited.
- Explanations: TreeSHAP contributions from XGBoost plus plain-language reason codes.
- Known limitations: public dataset (not Kenyan lender data); loan_grade / loan_int_rate may leak lender judgement; income_stability_proxy is synthetic (no M-PESA data); single temporal snapshot.

## 4. Performance metrics (Annex IV, 4; Art. 15)

| Metric | Value |
|---|---|
| AUC-ROC (test) | 0.9377 |
| Gini | 0.8754 |
| KS statistic | 0.732 |
| Brier score | 0.055 |
| AUC-ROC (5-fold CV) | 0.9419 ± 0.0027 |

Tier validation (held-out test set):

| Tier | Applicants | Actual default rate |
|---|---|---|
| LOW | 3201 | 2.6% |
| MEDIUM | 1482 | 10.1% |
| HIGH | 524 | 18.5% |
| VERY_HIGH | 1276 | 85.4% |

Subgroup performance (bias monitoring; reported, not a fairness guarantee):

| Group | Segment | n | AUC | Mean PD | Actual default | Favourable-outcome rate |
|---|---|---|---|---|---|---|
| Age band | Under 25 | 2383 | 0.9528 | 23.4% | 23.7% | 71.8% |
| Age band | 25-34 | 3248 | 0.9244 | 21.8% | 21.3% | 72.0% |
| Age band | 35-49 | 779 | 0.9435 | 20.1% | 18.6% | 73.9% |
| Age band | 50+ | 73 | 0.927 | 19.2% | 20.5% | 78.1% |
| Home ownership | MORTGAGE | 2687 | 0.8574 | 12.8% | 12.7% | 80.9% |
| Home ownership | OWN | 528 | 0.9999 | 8.9% | 8.7% | 90.1% |
| Home ownership | RENT | 3240 | 0.9534 | 32.1% | 31.6% | 62.2% |

Age disparate-impact ratio (favourable-outcome rate, lowest / highest age band): **0.9705** against a gate of 0.8 (passed). Not available in the dataset: gender, geographic location, employment sector.

## 5. Risk management (Annex IV, 5; Art. 9)

| Risk | Mitigation | Level |
|---|---|---|
| Training data not representative of Kenyan borrowers | Re-validate on local lender data before real decisions; monitor drift (PSI). | High |
| Possible target leakage through loan_grade and loan_int_rate | Disclosed; test removing them and compare AUC; ensure they exist at application time. | Medium |
| Synthetic income-stability proxy mistaken for M-PESA data | Labelled as a proxy everywhere; replace with real mobile-money features when available. | Medium |
| Age used as a model input may create unfair outcomes for age groups | Subgroup slices reported; legal review of use of age; consider removal. | Medium |
| Automation bias (officers rubber-stamping recommendations) | Mandatory written reason; override-rate monitoring; training. | Medium |
| Model drift after deployment | PSI monitor and scheduled retraining with MLflow tracking. | Medium |
| Unauthorised access to applicant data | RBAC, password policy, throttling, audit log, retention limits, AES-256-GCM encryption of stored borrower data. | Medium |

## 6. Lifecycle changes (Annex IV, 6)

| Version | Change |
|---|---|
| 3.0 | Gradient-boosting model, JWT login, history |
| 4.0 | XGBoost + calibration, model-based explanations, validation tab, throttling |
| 5.0 | Password change, batch scoring, audit log, retention and DSAR, human review, MLflow, 5-fold CV and tuning, monitoring, compliance documentation |
| 6.0 | SRS/SDS alignment: five roles, SRS tiers and 0-1000 score, five candidate models with SMOTE and Bayesian tuning, SHAP TreeExplainer, early-warning alerts, drift monitoring with champion-challenger (DeLong), PostgreSQL option, encryption at rest, backups, reports |

## 7. Standards applied (Annex IV, 7)

OWASP ASVS-style controls for authentication and input validation; SR 11-7 style model-validation practice (benchmarking, calibration, back-testing). No harmonised EU standard is claimed.

## 8. Declaration of conformity (Annex IV, 8)

Organisational: not applicable until the system is placed on the EU market.

## 9. Post-market monitoring plan (Annex IV, 9)

Monitor PSI of the score distribution (alert at 0.25), p95 latency against the 100 ms target, override rate, and subgroup approval rates; retrain and re-document when PSI is high or on a schedule agreed with the model owner.

## 10. EU AI Act requirement mapping

| Ref | Requirement | Status | How ACRIS meets it | Remaining gap |
|---|---|---|---|---|
| Art. 9 | Risk management system | PARTIAL | Documented risk register (below), known-limitation disclosure in the app, tiered routing to human review, population-drift (PSI) and latency monitoring, and audit trail of overrides. | A formal, periodically reviewed risk-management procedure owned by the deploying organisation. |
| Art. 10 | Data and data governance | PARTIAL | Automated data-quality report (duplicates, outliers, missing values), documented cleaning rules, train/calibration/test split, subgroup performance slices (age band, home ownership) in the model report. | The public dataset is not Kenyan lender data, so representativeness is not established. Re-validate on local data. |
| Art. 11 / Annex IV | Technical documentation | IMPLEMENTED | This report is generated from the live trained model (metrics, tuning, CV, data quality, slices) and downloadable from the Compliance tab and docs/COMPLIANCE_REPORT.md. MLflow keeps every training run. | Must be reviewed and kept up to date by the provider after each retraining. |
| Art. 12 | Record-keeping (logging) | IMPLEMENTED | Tamper-evident audit log (SHA-256 hash chain, verifiable in the UI) covering logins, scoring, batch runs, overrides, exports, password changes, admin actions and retention purges. Each prediction stores the model version. | Ship logs to write-once storage in production. |
| Art. 13 | Transparency and information to deployers | IMPLEMENTED | Model & Governance tab (metrics, limitations), plain-language reason codes with every score, printable decision notice, intended-use statement in this report. | - |
| Art. 14 | Human oversight | IMPLEMENTED | The score gives a recommended action only. HIGH tier routes to manual review and MEDIUM to conditional approval. An officer records the final decision and must write a reason (minimum 10 characters); overrides are flagged and audited. Override rate is monitored. | Operator training and competence requirements (see the User Training Manual). |
| Art. 15 | Accuracy, robustness and cybersecurity | PARTIAL | Accuracy declared (AUC, Gini, KS, Brier, calibration, 5-fold CV). Strict input validation, role-based access control, salted PBKDF2 password hashes, password policy, login throttling, token revocation on password change, security headers (CSP), CSV-injection protection. | No adversarial or penetration testing; HTTPS termination and secret management are deployment tasks. |
| Art. 17 | Quality management system | ORGANISATIONAL | Automated tests, MLflow run history and versioned artifacts support a QMS. | Policies, roles, change-control and incident procedures must be written by the organisation. |
| Art. 26 / 27 | Deployer obligations; fundamental-rights impact assessment | ORGANISATIONAL | Logs are retained under a configurable policy; roles are separated (admin, officer, auditor). | The lender must perform and file its own impact assessment. |
| Art. 43 / 47 / 49 | Conformity assessment, declaration and registration | ORGANISATIONAL | Technical documentation (Annex IV) is the main input. | Required only if the system is placed on the EU market. |
| Art. 86 | Right to explanation of individual decision-making | IMPLEMENTED | Every score returns TreeSHAP-based drivers and plain-language reasons; a printable decision notice states the outcome, the main factors and the right to human review. | - |

## 11. Kenya Data Protection Act 2019 mapping

| Ref | Topic | Status | How ACRIS meets it | Remaining gap |
|---|---|---|---|---|
| s. 25 | Principles of data protection | IMPLEMENTED | Purpose limited to credit risk assessment; only the ten model inputs are stored; optional pseudonymous applicant reference (no names or national IDs); retention limits enforced automatically; access control and audit logging. | - |
| s. 26 | Rights of a data subject (access, rectification, erasure, objection) | PARTIAL | Administrators can export (access) and permanently erase all records for an applicant reference; both actions are audited (the reference is stored only as a short hash). Re-scoring after correction is supported by submitting a new assessment. | No in-place edit of a stored record, and no self-service portal for applicants. |
| s. 31 | Data protection impact assessment (DPIA) | ORGANISATIONAL | Section 'DPIA inputs' below lists the facts a DPIA needs from this system. | The controller must complete and file the DPIA. |
| s. 35 | Automated individual decision-making | IMPLEMENTED | The system recommends; a human officer records the final decision. Reasons are provided and an applicant can ask for review. | - |
| s. 41 | Data protection by design and by default | IMPLEMENTED | Closed self-registration by default, forced password change, role separation, minimal storage, retention by default, consent/privacy-notice confirmation before each assessment. | - |
| s. 43 | Notification of personal data breach | ORGANISATIONAL | The tamper-evident audit log supports detection and reconstruction of what was accessed. | A breach-response procedure and contact points. |
| s. 18 / 24 | Registration as data controller; Data Protection Officer | ORGANISATIONAL | - | Organisational filing. |
| ss. 48-50 | Cross-border transfer | PARTIAL | All data stays in the local database and model files; no third-party calls are made (fonts aside, loaded by the browser). | Apply safeguards if the deployment uses a cloud region outside Kenya. |

## 12. DPIA inputs

- Purpose: credit risk assessment of loan applicants (decision support).
- Data categories: age, income, home ownership, employment length, loan purpose, grade, amount, interest rate, previous default flag, credit-history length; optional pseudonymous applicant reference.
- Data subjects: loan applicants. No special-category data is collected.
- Recipients: authorised users of the lender only (roles: admin, officer, auditor).
- Retention (SRS 3.2.5): raw inputs anonymised after 5 years; scores and SHAP explanation logs deleted after 7 years; audit log kept 7 years (all configurable).
- Automated decisions: recommendation only; human final decision with recorded reason.
- Security measures: see Art. 15 row; data stays on the deployment host.
- Residual risks: see the risk register in this report.
