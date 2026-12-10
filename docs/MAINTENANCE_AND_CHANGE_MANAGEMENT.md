# Maintenance and change management (Implementation Plan sections 6 and 7)

## Routine tasks
| When | Task | How |
|---|---|---|
| Nightly (automatic, 02:00 local) | Re-score active loans, drift snapshot, encrypted backup, retention purge, monthly challenger check | Administration > Backups & settings > "Run nightly pipeline now" to test. Failures notify data scientists and admins |
| Weekly | Review open alerts, awaiting decisions, drift chart, override rate | Risk Manager dashboard |
| Monthly | Review users, roles, audit log (verify integrity), dependency updates, restore test | `pip list --outdated`; `python restore_backup.py` on a copy |
| Before every release | Run `python -m pytest tests -q` (SQLite) and `ACRIS_TEST_PG=1 python -m pytest tests -q` (only if you use PostgreSQL; needs `pip install pgserver`) | run by hand |
| After retraining | Regenerate documents | `cd backend && python build_docs.py` |

## Change control
Standard (text only), Normal (code, schema, threshold, dependency) and Major (new data source, new model family, tier change) as in the Plan. Normal and Major changes: raise a request, test on a branch, compare the candidate with the current champion, get developer and supervisor approval, record version and operator, update the model card, and monitor after release. Model changes follow the registry: train a challenger, check the DeLong result, a Data Scientist promotes it (audited), and the previous version stays available for rollback. Threshold changes by the Risk Manager are audited too.

## Versioning
Each model file `models/model_<version>.pkl`, each MLflow run and each prediction (`model_version`) is traceable. Keep the database, `models/` and `.secret` (or `ACRIS_SECRET`/`ACRIS_DATA_KEY`) together: encrypted data and backups cannot be read without the same secret.
