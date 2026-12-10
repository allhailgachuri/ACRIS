# Rollback and incident runbook (Implementation Plan 4.2 and 6.4)

## Roll back the model
Data Scientist dashboard > Model registry > "Roll back to this" on the last good version. Scoring switches immediately; the action is audited and data scientists are notified. A rolled-back version needs no statistical test.

## Roll back the whole system
Stop the app, restore the last good copy of the project folder, keep the same `backend/acris.db`, `backend/models` and `backend/.secret`. To restore data: `cd backend && python restore_backup.py backups/<file>.bak` (app stopped, same `ACRIS_SECRET`).

## Triggers for rollback
Security incident, unexplained scoring instability, data-quality failure, loss of auditability, an API failure affecting users, or AUC, calibration or a fairness measure falling below its threshold (drift alerts and the nightly job notify you).

## Incident steps
1. Contain: disable the affected user (Administration > Users) or stop scoring; preserve logs (do not purge).
2. Check audit integrity: Administration > Audit log > Verify integrity; export the audit CSV.
3. Notify the system owner and supervisor immediately; a suspected personal-data breach must also be reported to the Data Commissioner within 72 hours (DPA 2019): this is the controller's duty.
4. Fix, test (full suite), review, redeploy; record the issue (time, screen/endpoint, anonymised case reference, behaviour, severity) in the project issue log.
5. Resume only after approval; add a test for the failure.

## Account locked
The administrator is notified. Verify the person, then Users > Unlock (or Reset password). If the only administrator is locked, stop the app and run `python -c "import db; db.init_schema(); c=db.db().__enter__(); c.execute(\"UPDATE users SET locked=0, failed_attempts=0 WHERE username='admin'\")"` from the backend folder.
