# ACRIS v6: AI-Powered Credit Risk Intelligence System

ACRIS now opens on a responsive public landing page, then routes users to sign-in or account registration before the role-based workspace. The frontend remains plain JavaScript and is served by the FastAPI backend. See [improvements.md](improvements.md) for the prioritized upgrade and deployment plan for Saturday, December 12, 2026.

The public and authenticated screens use the Organic Tech design system, a locally served Lucide SVG icon sprite, and shared mobile/tablet layouts. Icons do not require a third-party CDN at runtime. See **Frontend assets and responsive behavior** below for regenerating the sprite and the supported checks.

## Run it (3 steps)
1. Open a terminal **in this folder** (the one containing `start.py`).
2. Run: `python start.py`
   - Windows alternative: double-click `run.bat`.
   - It installs any missing packages, picks a free port, and opens your browser.
   - **First start only:** it trains the models (about 2 to 5 minutes; progress lines are shown). Add `--quick` for a smaller model in about a minute when you just want to try the app.
3. Log in at http://127.0.0.1:8000 as `admin` / `Admin@123`, choose a new password, and you land on **New assessment**.

The landing page's **Create account** action follows the configured registration policy. Self-registration is closed by default; an administrator can enable it in Administration → Settings, or create role-based accounts directly.

Other options: `python start.py --demo` (also creates demo users and 60 sample assessments, first run only; password for demo users `Demo@Acris2026!`: `officer1`, `risk1`, `scientist1`, `compliance1`), `--port 8080`, `--no-browser`.
`python start.py` works from any folder. VS Code's top-right Run button can fail on folder names with spaces or brackets (for example `acris_app_v6 (6)`): use `run.bat`, the terminal command, or open this folder in VS Code and press **F5**. See `START_HERE.txt`.
To retrain from scratch (for example after `--quick`): stop the app and delete the `backend/models` folder.

## If training fails at start-up
Copy the last lines of the error. The usual cause is mismatched library versions; this often fixes it: `python -m pip install -U scikit-learn imbalanced-learn xgboost lightgbm`, then run `python start.py` again. (Models that cannot be trained are skipped automatically; the app needs at least the logistic baseline and one tree model.)

## Keep these together
`backend/acris.db` (the data) and `backend/.secret` (its encryption key) belong together. If you copy a database to a new folder, copy `.secret` with it, otherwise old assessments cannot be read (ACRIS warns at start-up and shows them as empty instead of failing). To start clean, delete `backend/acris.db`.

## Test data
New assessment: **Prime / Average / Risky** buttons. Batch scoring: **Load sample data** or **Download template**. Full dashboards: `python start.py --demo`.

## The role dashboards
| Role | Screens |
|---|---|
| Credit Officer | New assessment, Batch scoring, Alert inbox |
| Risk Manager | Risk Manager dashboard, Alert inbox, Data Scientist (read), Compliance |
| Data Scientist | Data Scientist dashboard, Risk Manager (read), Compliance |
| Compliance Officer | Compliance, Risk Manager (read), Data Scientist (read), Administration (audit, retention) |
| Administrator | **Every screen**, starting at New assessment. Set `ACRIS_STRICT_RBAC=1` to limit admin to administration |

## What is built
Scoring with SRS tiers (PD < 5 / 15 / 30%), 0-1000 score, SHAP explanations and counterfactual suggestions; five candidate models with SMOTE, 5-fold CV and calibration, champion-challenger promotion (DeLong test); early-warning alerts, drift monitoring, stress tests, PDF/CSV reports; five roles, lockout, password reset, audit log with tamper check, retention, data-subject requests, encrypted storage and backups. See `docs/REQUIREMENTS_TRACEABILITY.md` for what is met and what is not.

## Optional extras
`python -m pip install -r requirements-optional.txt` adds Optuna (Bayesian tuning; random search is used without it), MLflow (experiment tracking page) and psycopg2 (PostgreSQL via `ACRIS_DATABASE_URL`).

## Frontend assets and responsive behavior

The FastAPI app serves `frontend/` and its `icons.svg` sprite from the same origin. UI icons come from Lucide (`lucide-static`, pinned in `package-lock.json`); the application references the local SVG sprite, so Node.js is not needed to run ACRIS. To regenerate the sprite after changing the icon list, install the locked development dependency and run:

```sh
npm ci
npm run icons:build
```

The responsive layout supports narrow phones through desktop widths: navigation scrolls horizontally when needed, data tables remain readable in their own horizontal scrollers, dashboard grids collapse, and dialogs and notifications account for mobile viewport and safe-area insets. Touch inputs use a 16px minimum font size to avoid iOS focus zoom; keyboard focus and reduced-motion behavior are retained. Before an assessment, check the deployed service at phone, tablet, and desktop sizes and confirm on a physical phone as well as a browser.

## Tests
`python -m pip install -r requirements-dev.txt` then `python -m pytest tests -q` (about a minute).

## Settings (environment variables, all optional)
`ACRIS_STRICT_RBAC`, `ACRIS_ADMIN_PASSWORD` (hosted first-admin bootstrap password; local default remains `Admin@123`), `ACRIS_SECRET`, `ACRIS_DATA_KEY`, `ACRIS_DATABASE_URL`, `ACRIS_RATE_LIMIT`, `ACRIS_SMTP_HOST/PORT/USER/PASSWORD/FROM`, `ACRIS_NIGHTLY_HOUR`, `ACRIS_OPEN_REGISTRATION=1`, `ACRIS_SSL_CERT` / `ACRIS_SSL_KEY`.

## Known limitations
Public dataset, not Kenyan lender data, 28 model inputs (the SRS asks for 50+); bureau and mobile-money connectors are simulated and not used by the model; the 100 ms target at 100 concurrent requests was not reached on a 1-CPU test machine; no penetration test; accessibility checked by an automated scanner only.

Do not use this prototype as the sole basis for lending decisions or with real applicant data. Production deployment needs validated local data, independent model/fairness and security reviews, operational monitoring, and appropriate legal approval.
