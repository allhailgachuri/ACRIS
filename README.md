# ACRIS v6 — Credit Risk Intelligence System

ACRIS is a credit-risk decision-support prototype that brings assessment,
model explanations, portfolio monitoring, and human review into one workspace.
It is designed to help authorized teams examine risk signals and record their
reasoning; the model does not make the final lending decision.

The public landing page is the first screen. Visitors can sign in or request an
account, after which authenticated users see pages appropriate to their role.
The interface uses the ACRIS logo, the Organic Tech design system, and a
locally served Lucide SVG icon sprite. The frontend is responsive and built
with plain JavaScript, HTML, and CSS rather than a separate JavaScript
framework.

## How the application is organized

- **Frontend:** `frontend/` contains the public landing page, authentication
  screens, shared workspace shell, role dashboards, styles, and local images
  and icons.
- **Backend:** `backend/` contains the FastAPI API, authentication and role
  checks, scoring, explanations, audit/compliance tools, and scheduled
  monitoring tasks.
- **Storage and models:** SQLite is used by default. The database, encryption
  secret, backups, and trained model files must be kept together and stored
  durably when hosted.
- **Training data:** `data/credit_risk_dataset.csv` is used for model training.
  It is public benchmark data, not a local lender's validated applicant data.
- **Deployment:** FastAPI serves both the frontend and API on the same origin.
  Do not deploy only the frontend as a static site; the sign-in flow depends on
  the API. Follow [deploy.md](deploy.md) for a beginner-friendly Render guide.

See [improvements.md](improvements.md) for the implementation summary,
prioritized backlog, and operational limitations.

## Run ACRIS locally

1. Install Python 3.11 and open a terminal in the project folder (the folder
   containing `start.py`).
2. Start the application:

   ```sh
   python start.py
   ```

   On Windows, you can also double-click `run.bat`. The launcher installs
   missing Python packages, selects a free local port, and opens the app in
   your browser. To select a port yourself, use `python start.py --port 8080`;
   use `--no-browser` to keep it from opening a browser automatically.
3. On the first run, ACRIS initializes the database and trains its models.
   This can take a few minutes; progress appears in the terminal. The
   `--quick` option makes a smaller model for a faster local trial.
4. Sign in with the local administrator account described in
   [Administrator sign-in](#administrator-sign-in) and follow the password
   change prompt.

`python start.py` works from any folder. If VS Code's Run button has trouble
with a folder name containing spaces or brackets, use the terminal command,
`run.bat`, or open this folder in VS Code and press **F5**. See
`START_HERE.txt` for another local setup walkthrough.

### Administrator sign-in

The initial username is `admin`. On a fresh local database, the application
uses its local-only fallback password if `ACRIS_ADMIN_PASSWORD` is not set; it
requires the administrator to change that password after signing in.

For a hosted first sign-in, use:

| Field | Value |
|---|---|
| Username | `admin` |
| Password | The private value configured as `ACRIS_ADMIN_PASSWORD` in the hosting provider |

Set `ACRIS_ADMIN_PASSWORD` to a unique password in the host's private
environment/secrets settings **before the first startup**. The hosted password
is intentionally not written in this public README or committed to the
repository. Keep it in a password manager and change it at first sign-in. If
the database already contains users, changing this environment variable does
not change the existing admin password.

Never use demo credentials or the local fallback password on a public service.
Keep self-registration closed unless it is specifically needed, and create
individual role-based accounts for assessors.

## Try the demo

For a local-only sample workspace, run:

```sh
python start.py --demo
```

This seeds demo users and sample assessments on first setup. Demo account
credentials are intended only for a local demonstration; do not seed them into
a public hosted service or use them with real data. For a clean local
installation, stop the app and remove the `backend/acris.db`, `backend/.secret`,
and `backend/models/` files. Deleting these files removes local users,
assessments, and model artifacts.

The landing page's **Create account** action follows the registration policy.
Self-registration is closed by default. An administrator can create role-based
accounts in Administration, or deliberately enable registration in settings.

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

The supplied ACRIS mark is used throughout the public navigation, footer, authenticated workspace header, and browser favicon. The FastAPI app serves `frontend/`, `logo.png`, and its `icons.svg` sprite from the same origin. UI icons come from Lucide (`lucide-static`, pinned in `package-lock.json`); the application references the local SVG sprite, so Node.js is not needed to run ACRIS. To regenerate the sprite after changing the icon list, install the locked development dependency and run:

```sh
npm ci
npm run icons:build
```

The responsive layout supports narrow phones through desktop widths: navigation scrolls horizontally when needed, data tables remain readable in their own horizontal scrollers, dashboard grids collapse, and dialogs and notifications account for mobile viewport and safe-area insets. Touch inputs use a 16px minimum font size to avoid iOS focus zoom; keyboard focus and reduced-motion behavior are retained. Before an assessment, check the deployed service at phone, tablet, and desktop sizes and confirm on a physical phone as well as a browser.

## Tests
`python -m pip install -r requirements-dev.txt` then `python -m pytest tests -q` (about a minute).

## Configuration

These settings are supplied as environment variables. Local development can
use the built-in defaults; a hosted deployment should configure secrets and
durable storage in the host's private settings. See [deploy.md](deploy.md) for
the Render values and setup steps.

| Variable | What it controls |
|---|---|
| `ACRIS_ADMIN_PASSWORD` | Password used only to create the first admin when the database has no users. Set it privately before first startup; changing it later does not reset an existing account. |
| `ACRIS_SECRET` | Stable signing secret. When `ACRIS_DATA_KEY` is not set, ACRIS also derives its data-encryption key from this value. Keep it unchanged and backed up securely. |
| `ACRIS_DATA_KEY` | Optional separate 32-byte hexadecimal key for encrypting stored applicant inputs. Keep it stable; changing it can make existing encrypted data unreadable. |
| `ACRIS_DB` | SQLite database file location; by default it is `backend/acris.db`. Point it to durable storage when hosted. |
| `ACRIS_MODEL_DIR` | Trained model artifact directory; by default it is `backend/models`. Persist this directory across hosted restarts. |
| `ACRIS_BACKUP_DIR` | Backup directory; by default it is `backend/backups`. Store backups durably and test recovery procedures. |
| `ACRIS_DATABASE_URL` | Optional PostgreSQL connection URL. Install `psycopg2-binary` from `requirements-optional.txt` when using PostgreSQL. |
| `ACRIS_OPEN_REGISTRATION` | Set to `1` to allow self-registration. It is closed by default; create named accounts in Administration for an assessment. |
| `ACRIS_STRICT_RBAC` | Set to `1` to limit the admin role to administration and require separate accounts for operational roles. |
| `ACRIS_SCHEDULER` | Set to `1` to run scheduled monitoring jobs. Keep one app instance when enabled. |
| `ACRIS_RATE_LIMIT` | General API request limit per time window. |
| `ACRIS_SMTP_HOST`, `ACRIS_SMTP_PORT`, `ACRIS_SMTP_USER`, `ACRIS_SMTP_PASSWORD`, `ACRIS_SMTP_FROM` | Optional SMTP settings for email delivery, including password-reset messages. |
| `ACRIS_NIGHTLY_HOUR` | Hour of day used by scheduled maintenance tasks. |
| `ACRIS_HSTS` | Set to `1` when HTTPS is correctly configured in front of the service. |
| `ACRIS_SSL_CERT`, `ACRIS_SSL_KEY` | Certificate and private-key paths for a directly TLS-terminated deployment; most hosted platforms terminate HTTPS themselves. |

## Known limitations
Public dataset, not Kenyan lender data, 28 model inputs (the SRS asks for 50+); bureau and mobile-money connectors are simulated and not used by the model; the 100 ms target at 100 concurrent requests was not reached on a 1-CPU test machine; no penetration test; accessibility checked by an automated scanner only.

Do not use this prototype as the sole basis for lending decisions or with real applicant data. Production deployment needs validated local data, independent model/fairness and security reviews, operational monitoring, and appropriate legal approval.
