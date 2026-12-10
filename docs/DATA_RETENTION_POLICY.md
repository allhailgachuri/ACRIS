# ACRIS data retention policy (SRS 3.2.5 defaults, configurable)

| Data | Default | Minimum | Action at expiry |
|---|---|---|---|
| Raw borrower inputs and applicant reference | 1,825 days (5 years) | 30 days | Anonymised (inputs emptied, reference replaced by ANONYMISED); score and explanation kept |
| Scores, tiers, decisions, SHAP explanation logs, alerts | 2,555 days (7 years) | 30 days | Permanently deleted |
| Audit log | 2,555 days (7 years) | 365 days | Deleted; the hash chain stays verifiable through a stored anchor |
| Notifications outbox | 90 days | n/a | Deleted |
| Backups | Last 14 | n/a | Oldest removed |

Rules: purges run at start-up, nightly and on demand, and are audited. No names or ID numbers are stored (a national ID becomes a keyed hash). Data-subject requests (access, erasure) are handled in Administration > Data subject requests at any time. Stored borrower data and backups are AES-256-GCM encrypted. Check the periods against the lender's regulatory duties before use.
