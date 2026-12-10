# ACRIS v6: requirements traceability

Checked against the SRS (22/06/2026), the SDS (July 2026), the Implementation Plan (30/09/2026), the Work in Progress proposal and the project presentation.
Where the SDS and the Implementation Plan differ, the later Implementation Plan wins: it scopes the prototype to PostgreSQL with a SQLite fallback and leaves MongoDB, Redis, Kafka and Kubernetes as the documented target for a funded roll-out (Plan 3.1).
**Status:** Met, Partial, Not met. Evidence is a test (tests/test_api.py), a screen, or a measurement.

## SRS functional requirements
| ID | Requirement | Status | Evidence / gap |
|---|---|---|---|
| FR-01 | Authentication, JWT roles, lock after 5 failures | Met | `test_account_lockout...`; admin alert; unlock; forgot/reset password. No SSO / identity-provider integration |
| FR-02 | Ingest from bureaus and alternative data; error message and carry on | Partial | Connector interface, circuit breaker and the exact "Credit bureau API unavailable" behaviour are built and tested, but the providers are **simulated** and not used by the model. No real TransUnion, Creditinfo, M-Pesa or Airtel access; "50+ features" not met (28 model inputs) |
| FR-03 | Median/mode imputation, ±3 SD capping, SMOTE, Min-Max, engineered features | Met | `ml.fit_preprocessor`, SMOTE inside CV folds. Behavioural features (M-Pesa activity, spending volatility) cannot be built without that data |
| FR-04 | XGBoost, LightGBM, RF, DNN; 5-fold CV; Bayesian optimisation; AUC ≥ 0.80 and bias gate; MLflow | Met | Plus logistic baseline. DNN is a scikit-learn MLP (Plan: optional), not TensorFlow. Optuna TPE, SRS configuration is trial 1 |
| FR-05 | Real-time scoring: score 0–1000, PD, tier, action, top 5 + / − SHAP factors, latency; DiCE counterfactuals | Met / Partial | All fields returned; SHAP TreeExplainer. Counterfactuals are a custom DiCE-style search, not the `dice-ml` library. Redis feature store not used (Plan 3.1) |
| FR-06 | Early warning: nightly re-score, NORMAL/WATCH/WARNING/CRITICAL, alerts on WARNING/CRITICAL, officer notified | Met / Partial | Tests: alerts, no duplicates, acknowledge/resolve, auto-resolve, stress scenarios. Email needs SMTP settings (otherwise an in-app outbox). "30–90 days before a missed payment" cannot be verified without repayment-date data. Macro indicators are covered only by the stress-test scenario |
| FR-07 | Drift (KS, PSI, JS), AUC drop > 2% triggers retraining, champion-challenger with DeLong p < 0.05 | Met | `test_drift_triggers_retraining...`, `test_training_job_challenger_promotion...`. Reconciliation: the SRS says automatic retraining and the Plan says never automatic promotion, so retraining starts automatically but promotion needs a significant DeLong result **and** a human |

## SRS non-functional requirements
| Requirement | Status | Evidence / gap |
|---|---|---|
| p95 < 100 ms at up to 100 concurrent requests | **Not met on the test machine; unproven on target hardware** | Measured on a 1-CPU sandbox with the load generator on the same core: single client p95 5.6 ms; 10 concurrent p95 64 ms; 100 concurrent p95 605 ms (about 190 requests/s per core). Meeting the SDS target needs roughly 5 to 6 cores and several server processes; not measured here. `tests/perf_load.py` measures it on your server |
| Batch re-scoring < 4 h; training < 24 h | Met | Re-scoring 12 loans takes milliseconds; training 2–5 minutes |
| OAuth 2.0 with JWT; rate limiting on all endpoints | Met / Partial | JWT bearer tokens and a per-address rate limiter (`test_api_rate_limit`). Not a full OAuth 2.0 provider |
| TLS 1.3 in transit | Partial | `ACRIS_SSL_CERT` / `ACRIS_SSL_KEY` or a TLS reverse proxy in front; not tested here |
| AES-256 at rest | Met (application level) | Borrower inputs and backups are AES-256-GCM encrypted (`test_national_id_is_hashed_and_inputs_encrypted_at_rest`, backup test). The database file or disk is not itself encrypted |
| PII pseudonymised | Met | National ID stored only as keyed SHA-256; raw ID never in database or audit log |
| RBAC, least privilege, five roles | Met (strict mode) | `test_rbac_matrix` passes with `ACRIS_STRICT_RBAC=1`. **By default the admin account is full-access** so a single login can use every screen; set `ACRIS_STRICT_RBAC=1` for the SRS least-privilege behaviour |
| Immutable audit of logins, data access, overrides, deployments | Met | Hash chain, tamper test, model promote/rollback logged. Read access to lists is not logged; assessment views, exports and data-subject requests are |
| Override logged with identity, time, justification within 1 s | Met | `test_override_requires_justification_and_is_audited` |
| Penetration testing before production | **Not met** | Not performed. Parameterised SQL, input validation, CSP, lockout and RBAC tests exist |
| SHAP in plain language | Met | Reason codes in plain English; explanation log |
| WCAG 2.1 AA | Partial | Automated axe-core scan: zero violations on all dashboards. No manual or screen-reader testing |
| Dashboard load < 3 s | Met | Static pages; data loads in milliseconds locally |
| Horizontal scaling, circuit breakers, Docker, portability | Partial | Circuit breaker built. **Docker, Kubernetes and multi-worker deployment were removed from this package** (untested); PostgreSQL is supported via `ACRIS_DATABASE_URL` |
| Retention: raw data 5 years, predictions/SHAP logs 7 years | Met | Anonymise at 5 years, delete at 7 (configurable), `test_retention...` |
| Daily backups, RPO 24 h, RTO 4 h | Met / Partial | Nightly encrypted backup, `restore_backup.py`. RTO not exercised |
| 99.5% uptime | Not testable here | |
| Kafka/SNS event streaming, Tableau/Power BI | Not met | Not used; in-app charts and a nightly job instead |

## SRS / SDS user interface
| Screen | Status |
|---|---|
| Login: username/password, forgot password, inline errors, lockout | Met except the SSO button (not built) |
| Credit Officer: entry form (ID, amount KSh, tenure, purpose), gauge 0–1000, tier badge, SHAP list, action, alert inbox, override with mandatory justification | Met |
| Risk Manager: heatmap, KPI cards (AUC, precision, recall, F1, Brier, NPL rate, alert accuracy), threshold sliders, PDF/CSV reports | Met |
| Data Scientist: training job form and status, MLflow comparison, drift charts, SHAP beeswarm, bias table, registry with promote/rollback | Met |
| Compliance: bias audit viewer, searchable SHAP log with date filter, checklist, exportable audit trail | Met |
| Role-specific navigation, toasts, spinners/feedback, 1280×720 | Met |
| React or Vue + Material/Ant | Not used: plain HTML, CSS and JavaScript as you requested |

## SDS data design
| Item | Status |
|---|---|
| PostgreSQL 14+ | Met: `ACRIS_DATABASE_URL`; the whole test suite passes on PostgreSQL. SQLite is the local default (Plan 3.1) |
| MongoDB, Redis feature store, Kafka, Kubernetes | Not built (Plan 3.1 scopes them out for the prototype) |
| Entities: Borrower, CreditScore, Alert, AuditLog, User | Met in a simpler schema: `predictions` (score + explanation), `alerts`, `audit`, `users`; plus jobs, notifications, model versions, drift snapshots |
| Alert status Open / Acknowledged / Resolved | Met |
| Score 0–1000; tiers 5/15/30%; actions Approve / Conditional Approve / Manual Review / Decline | Met (thresholds configurable, defaults per SRS) |

## Performance targets (SDS 6.3, proposal, presentation), real champion model
| Target | Result |
|---|---|
| AUC-ROC ≥ 0.80 | 0.9377 (CV 0.9419) Met |
| Precision > 0.85 | 0.8542 Met (narrowly) |
| Recall > 0.75 | 0.7687 Met |
| F1 > 0.80 | 0.8092 Met |
| Brier < 0.15 | 0.0550 Met |
| 15% better than a baseline | 7.67% vs a logistic regression on the same features **Not met** (the baseline here is already strong, AUC 0.871) |
| Tier realism | Actual default rates 2.6% / 10.1% / 18.5% / 85.4% fall inside the SRS tier bands |

## Implementation Plan acceptance criteria (section 8)
| # | Criterion | Status |
|---|---|---|
| 32 | Environment recreated from documented steps | Met: `requirements.txt` and `python start.py` (installs packages, checks Python version) |
| 33 | Reproducible preparation, no unreviewed leakage | Partial: reproducible; possible leakage through `loan_grade` / `loan_int_rate` is disclosed, not removed |
| 34 | Baseline and models with AUC, Gini, KS, precision, recall, F1, Brier, calibration | Met |
| 35 | SHAP and limitations recorded | Met (`docs/MODEL_CARD.md`, Model Lab) |
| 36 | API validates input and fails safely | Met |
| 37 | Dashboard shows monitoring and alerts | Met |
| 38 | Access control, audit, backup, rollback, incident procedures tested | Met / Partial: access control, audit, backup and rollback are tested; incident procedures are documented (`docs/ROLLBACK_AND_INCIDENT_RUNBOOK.md`), not drilled |
| 39 | Pilot users trained | Not done: training is a people task; `docs/QUICK_REFERENCE_GUIDE.md` supports it |
| 40 | Defects, risks, assumptions documented | Met (this file, model card, risk register) |
| 41 | Supervisor acceptance | Pending |

## Also outstanding
User Training Manual (Final Year Project II template), No Docker, CI pipeline or SSO in this package, LIME not implemented (SHAP only), Plan references Lending Club / UCI Taiwan data while the app uses `credit_risk_dataset.csv`, and no real alternative-data fields exist.
