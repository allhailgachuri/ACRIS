# ACRIS Model Card: 6.1-lightgbm (LightGBM)

Generated 2026-11-24T05:57:44+00:00 from the trained model. Decision-support model for unsecured consumer-loan credit risk; **not** for automated approval or decline.

## Intended use and users
Credit officers assess applicants; risk managers monitor the portfolio. A human records every final decision. Out of scope: corporate lending, insurance, employment, or any use without human review.

## Data
credit_risk_dataset.csv (32,581 rows; 32,411 used after cleaning; default rate 21.9%). Public dataset, not Kenyan lender data.
Cleaning: 165 duplicates removed; 5 implausible ages removed; 2 implausible employment lengths set missing; `loan_percent_income` recomputed for 337 rows so training matches the API.
Model inputs after encoding: 28 (the SRS asks for 50 or more; that needs real bureau and alternative data).

## Training
80/20 stratified split; SMOTE applied inside training folds only; 5-fold stratified CV; XGBoost tuned by Bayesian optimisation (Optuna TPE, SRS configuration as trial 1); isotonic calibration on a held-out split; PD clipped to [0.2%, 99.8%].
Candidates: Logistic Regression (baseline), Random Forest, XGBoost, LightGBM, DNN (MLP). Champion rule: tree-based, CV AUC >= 0.80, passes the age bias gate, best CV AUC.

## Performance (held-out test set)
| Metric | Value | Goal | Result |
|---|---|---|---|
| AUC-ROC | 0.9377 | >= 0.80 | Met |
| Precision (default class) | 0.8542 | > 0.85 | Met |
| Recall (default class) | 0.7687 | > 0.75 | Met |
| F1-score | 0.8092 | > 0.80 | Met |
| Brier score | 0.055 | < 0.15 | Met |
| Improvement over logistic baseline (relative AUC) | 7.67% | >= 15% (SRS aim) | Not met |
| Model input features | 28 | >= 50 | Not met |

Cross-validated AUC 0.9419 ± 0.0027. Gini 0.8754, KS 0.732. Operating threshold 0.3043 (chosen on the calibration split, not on test data).
Tier check on test data: LOW n=3201 actual default 2.6%, MEDIUM n=1482 actual default 10.1%, HIGH n=524 actual default 18.5%, VERY_HIGH n=1276 actual default 85.4%.

## Fairness
Age disparate-impact ratio 0.9705 (gate 0.8); age TPR gap 0.054. Gender, location and employment sector are not in the data, so they could not be audited. Age is a model input and needs a legal fairness review before real use.

## Limitations
Not Kenyan data; amounts labelled KSh come from a dataset in its own currency; `loan_grade` and `loan_int_rate` may leak lender judgement; `income_stability_proxy` is synthetic; no real M-Pesa or bureau signal; SHAP explanations can shift slightly after retraining; performance on a different population is unknown until re-validated.

## Monitoring and change control
Score PSI, per-feature PSI and KS, Jensen-Shannon divergence, label drift and rolling AUC are tracked nightly. A rolling AUC more than 2% below baseline starts a challenger training job; a challenger is promoted only if its AUC is higher and the DeLong test gives p < 0.05, with human approval. Every version is tracked in MLflow and the model registry, and any earlier version can be rolled back.
