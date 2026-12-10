"""Regenerate docs/COMPLIANCE_REPORT.md and docs/MODEL_CARD.md from the trained champion model:  cd backend && python build_docs.py"""
import os, glob
import ml, compliance

files = sorted(glob.glob(os.path.join(ml.MODEL_DIR, "model_*.pkl")), key=os.path.getmtime)
if not files:
    raise SystemExit("No trained model found. Start the app once (python main.py) to train it, then run this again.")
art = ml.load_art(files[-1])
m = art["metrics"]
docs = os.path.join(ml.BASE, "..", "docs")
open(os.path.join(docs, "COMPLIANCE_REPORT.md"), "w", encoding="utf-8").write(compliance.to_markdown(m))
T = m["targets"]; op = m["operating"]
row = lambda n, v, ok, g: f"| {n} | {v} | {g} | {'Met' if ok else 'Not met'} |"
card = f"""# ACRIS Model Card: {m['version']} ({m['champion']})

Generated {m['trained_at']} from the trained model. Decision-support model for unsecured consumer-loan credit risk; **not** for automated approval or decline.

## Intended use and users
Credit officers assess applicants; risk managers monitor the portfolio. A human records every final decision. Out of scope: corporate lending, insurance, employment, or any use without human review.

## Data
credit_risk_dataset.csv ({m['data_quality']['rows_raw']:,} rows; {m['data_quality']['rows_used']:,} used after cleaning; default rate {m['data_quality']['class_balance_default']:.1%}). Public dataset, not Kenyan lender data.
Cleaning: {m['data_quality']['duplicates_removed']} duplicates removed; {m['data_quality']['age_over_100_removed']} implausible ages removed; {m['data_quality']['employment_over_60_set_missing']} implausible employment lengths set missing; `loan_percent_income` recomputed for {m['data_quality']['loan_percent_income_recomputed']} rows so training matches the API.
Model inputs after encoding: {m['features']['n_model_inputs']} (the SRS asks for 50 or more; that needs real bureau and alternative data).

## Training
80/20 stratified split; SMOTE applied inside training folds only; {m['cv']['folds']}-fold stratified CV; XGBoost tuned by Bayesian optimisation (Optuna TPE, SRS configuration as trial 1); isotonic calibration on a held-out split; PD clipped to [0.2%, 99.8%].
Candidates: {', '.join(r['name'] for r in m['candidates'])}. Champion rule: tree-based, CV AUC >= 0.80, passes the age bias gate, best CV AUC.

## Performance (held-out test set)
| Metric | Value | Goal | Result |
|---|---|---|---|
{row('AUC-ROC', m['auc'], m['auc'] >= T['auc'], '>= 0.80')}
{row('Precision (default class)', op['precision'], op['precision'] > T['precision'], '> 0.85')}
{row('Recall (default class)', op['recall'], op['recall'] > T['recall'], '> 0.75')}
{row('F1-score', op['f1'], op['f1'] > T['f1'], '> 0.80')}
{row('Brier score', m['brier'], m['brier'] < T['brier'], '< 0.15')}
{row('Improvement over logistic baseline (relative AUC)', str(m['improvement_over_baseline_pct']) + '%', m['improvement_over_baseline_pct'] >= 15, '>= 15% (SRS aim)')}
{row('Model input features', m['features']['n_model_inputs'], m['features']['n_model_inputs'] >= 50, '>= 50')}

Cross-validated AUC {m['cv']['mean']} ± {m['cv']['std']}. Gini {m['gini']}, KS {m['ks']}. Operating threshold {op['threshold']} (chosen on the calibration split, not on test data).
Tier check on test data: {', '.join(f"{k} n={v['n']} actual default {v['actual_default_rate']:.1%}" for k, v in m['tier_validation'].items() if v['actual_default_rate'] is not None)}.

## Fairness
Age disparate-impact ratio {m['bias_audit']['age_disparate_impact']} (gate {m['bias_audit']['age_di_threshold']}); age TPR gap {m['bias_audit']['age_tpr_gap']}. Gender, location and employment sector are not in the data, so they could not be audited. Age is a model input and needs a legal fairness review before real use.

## Limitations
Not Kenyan data; amounts labelled KSh come from a dataset in its own currency; `loan_grade` and `loan_int_rate` may leak lender judgement; `income_stability_proxy` is synthetic; no real M-Pesa or bureau signal; SHAP explanations can shift slightly after retraining; performance on a different population is unknown until re-validated.

## Monitoring and change control
Score PSI, per-feature PSI and KS, Jensen-Shannon divergence, label drift and rolling AUC are tracked nightly. A rolling AUC more than 2% below baseline starts a challenger training job; a challenger is promoted only if its AUC is higher and the DeLong test gives p < 0.05, with human approval. Every version is tracked in MLflow and the model registry, and any earlier version can be rolled back.
"""
open(os.path.join(docs, "MODEL_CARD.md"), "w", encoding="utf-8").write(card)
print("Wrote COMPLIANCE_REPORT.md and MODEL_CARD.md for", m["version"])
