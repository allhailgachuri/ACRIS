# ACRIS improvements and Saturday deployment plan

**Target:** ready for a supervised demonstration and assessment by Saturday, December 12, 2026
**Prepared:** Thursday, December 10, 2026

## What ACRIS is today

ACRIS is a Python/FastAPI credit-risk prototype. FastAPI serves the plain-JavaScript frontend and the API from the same origin; the current UI includes underwriting, batch scoring, alerts, risk and model dashboards, compliance, and administration. The model estimates risk and exposes explanations, while a credit officer records the actual decision.

The public entry experience has an Organic Tech landing page, separate sign-in/registration flow, responsive feature previews, and a consistent moss, clay, cream, and charcoal design system across the existing workspace. This update adds a locally served Lucide icon sprite and a responsive pass across the public, authentication, and role-based screens. The landing previews are explicitly marked illustrative; their values are not live service data. The existing Python and browser-JavaScript stack is intentionally retained rather than replaced with a new framework before the assessment.

ACRIS is still a prototype. Its public training data is not Kenyan lender data, the documented model uses 28 features, integrations are simulated, and it has not had a penetration test. The changes below target a safe, reliable demonstration, not production lending approval.

## Highest-priority improvements

| Priority | Improvement | Why it matters | Target |
|---|---|---|---|
| P0 | Deploy one same-origin web service with persistent storage, stable secrets, and a health check | The frontend calls relative `/api` paths; the API, static files, authentication, and session state work best together | Friday |
| P0 | Run the automated API tests and a complete browser walkthrough on the deployed build | Catches auth, role, scoring, dashboard, and deployment regressions before assessment | Friday |
| P0 | Create named assessor accounts, verify role access, and rotate the initial administrator password | Prevents use of shared/default credentials during the demonstration | Friday |
| P0 | Keep real applicant and production lender data out of this prototype | The current dataset and model have not been validated for that use | Before any real use |
| P1 | Verify the landing, authentication, forms, tables, dialogs, and dashboards at phone, tablet, and desktop sizes | Responsive layouts and touch/safe-area behavior are implemented; rendered-browser and physical-device verification remains | Friday |
| P1 | Add frontend interaction tests for routing and sample controls | Existing tests focus on backend/API behavior, not browser flows | After the assessment |
| P1 | Add deployment automation, dependency pinning, and a staging environment | Makes future releases repeatable and easier to roll back | After the assessment |
| P2 | Validate the model on representative, consented local data and document calibration/fairness limits | A public benchmark does not establish local or future performance | Before any pilot |
| P2 | Obtain independent security, privacy, accessibility, and legal reviews | Automated checks are not a substitute for expert review | Before any pilot |

## Frontend improvement backlog

### Completed in this update

- Made the landing page the first screen, with clear sign-in and create-account actions.
- Added responsive sections for risk assessment, portfolio monitoring, human review, product principles, and the ACRIS workflow.
- Added small, clearly labelled illustrative interactions rather than presenting mock values as live portfolio data.
- Applied Preset A colors and typography to both the public pages and existing role-based screens; added reduced-motion handling, visible keyboard focus, touch-sized controls, and an accessible skip link.
- Added a pinned Lucide static icon dependency and generated same-origin SVG sprite for the landing page, app navigation, authentication controls, warnings, risk factors, status feedback, and administration navigation. No icon CDN is needed at runtime.
- Added cross-screen responsive behavior: horizontally scrollable role navigation and data tables, wrapping filters and actions, single-column dashboard grids, mobile-sized controls, safe-area-aware headers/dialogs/toasts, a stable mobile landing preview, and pointer-capability-gated hover styling.
- Preserved the existing no-build JavaScript application and its API behavior.

### Before Saturday

1. Walk through each role with realistic but non-sensitive demo records. Confirm that restricted navigation is hidden and direct API requests remain protected.
2. Verify 360 px mobile, tablet, and desktop widths in a browser. Specifically inspect the underwriting form, wide data tables, chart labels, dialogs, and alert filters; the CSS changes alone do not prove every rendered state fits.
3. Check keyboard-only navigation, screen-reader labels, password visibility controls, contrast, and the reduced-motion preference.
4. Confirm remote fonts and the Unsplash hero image load on the deployed host. The gradient overlay remains the visual fallback if the image is unavailable.
5. Test registration-open and registration-closed states. Keep closed registration as the default for an assessor-only deployment.
6. Confirm touch feedback, safe-area padding, software-keyboard resizing, and absence of sticky hover on a physical iOS or Android phone; browser emulation cannot verify these device behaviors.

### After the assessment

- Add browser-level tests for landing-to-auth navigation, closed/open registration, login/logout, role-based navigation, and the key underwriting flow.
- Run an accessibility audit against the rendered pages and manually resolve findings; pay particular attention to dashboard charts and tables.
- Review the design after real-device use and tune spacing, chart readability, focus behavior, and mobile data-table navigation based on observed issues.

## Backend and operations improvement backlog

### Before Saturday

- Keep the service to one application process/instance while the built-in scheduler is enabled. Multiple instances can duplicate background work and do not share in-memory rate-limit state.
- Use a persistent database and model-artifact directory. ACRIS trains a model during first startup when it cannot find a registered champion artifact; first startup is therefore slower than later starts.
- Set a long, unique `ACRIS_SECRET`; preserve it across restarts. If `ACRIS_DATA_KEY` is set, preserve that too. Losing or rotating the encryption key can make previously encrypted inputs unreadable.
- Leave `ACRIS_OPEN_REGISTRATION=0` unless open account creation is specifically needed. Use administrator-created accounts for the assessment.
- Verify `/api/health`, login, password change, one saved and one simulated assessment, batch scoring, dashboards, export, and logout after deployment.
- Do not seed demo users into a public service: demo credentials are intentionally documented and are not suitable for a hosted environment.

### After the assessment / before a pilot

- Add CI for API tests, JavaScript syntax checks, dependency/security scanning, and a build/deploy smoke test.
- Pin and review dependencies; define supported Python versions and a tested deploy image.
- Review token storage, session expiration, reset delivery, rate-limit behavior across instances, logs, backups, audit retention, and key rotation with a security reviewer.
- Establish tested database backups and model-artifact recovery. Document restore and rollback procedures, and rehearse them.
- Validate the model using appropriately governed local data. Review calibration, subgroup performance, drift, explainability, adverse-action obligations, consent, data retention, and human override policy with qualified stakeholders.
- Replace or explicitly scope simulated bureau/mobile-money connectors before describing them as integrations.

## Deployment recommendation

### Preferred for the Saturday assessment: one same-origin service

Deploy the existing FastAPI application as a single web service on a host that supports persistent storage (for example, a paid Render web service with a persistent disk). The backend already serves `frontend/` and the browser calls `/api`, so this avoids introducing a separate frontend host, cross-origin configuration, or an API-base-URL change.

For a longer-lived pilot, use managed PostgreSQL for application records and a persistent mounted directory for trained model files. ACRIS supports PostgreSQL through `ACRIS_DATABASE_URL`; install `psycopg2-binary` as part of the deployment build when using it. For a small, supervised assessment, SQLite is possible only when its database, encryption secret, and model directory are on durable storage and there is a single application instance.

### Example host configuration

Configure a Python 3.11 web service from the repository root.

**Build command**

```sh
python -m pip install -r requirements.txt
```

For PostgreSQL, also install the optional driver:

```sh
python -m pip install psycopg2-binary
```

**Start command**

```sh
cd backend && python -m uvicorn main:app --host 0.0.0.0 --port $PORT --workers 1
```

Use one worker/instance for the assessment because the scheduler and rate-limit counters are process-local. Configure the host's health check to `GET /api/health`. Keep the service awake during assessment; the first startup can take several minutes while the model is trained.

### Environment and storage

Set these as host-side secrets/settings, never in the repository:

| Setting | Assessment guidance |
|---|---|
| `ACRIS_SECRET` | Required operationally: generate a long random value and keep it stable between deploys. |
| `ACRIS_DATA_KEY` | Optional 32-byte hex key; if set, keep it stable and backed up separately from the database. |
| `ACRIS_ADMIN_PASSWORD` | Set a unique, strong first-admin bootstrap password before first startup. The local-only fallback remains `Admin@123`; the initial admin must still change it at first login. |
| `ACRIS_DATABASE_URL` | Prefer the host's managed PostgreSQL URL for a continuing deployment; omit only for SQLite. |
| `ACRIS_DB` | For SQLite, point to the database file on the persistent disk. |
| `ACRIS_MODEL_DIR` | Point to a persistent directory so registered model files survive restarts. |
| `ACRIS_OPEN_REGISTRATION` | `0` by default; create assessor accounts through the administrator. |
| `ACRIS_STRICT_RBAC` | Set to `1` when demonstrating least-privilege role separation; create separate role accounts first. |
| `ACRIS_SCHEDULER` | `1` for the one-instance assessment. Disable if deploying multiple web instances and arrange a single dedicated scheduler before doing so. |
| `ACRIS_HSTS` | Set to `1` when the service is behind correctly configured HTTPS. |
| `ACRIS_SMTP_*` | Configure a real SMTP provider if password-reset email delivery is required. |

Generate two distinct values locally and add them to the host's secret manager:

```sh
python -c "import secrets; print(secrets.token_hex(32))"
```

For the first-admin bootstrap, use a separate random password (for example, generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`). Keep the service private or access-restricted until that password has been used and changed, then share the assessment URL and role accounts privately.

If using SQLite, mount persistent storage and set `ACRIS_DB` and `ACRIS_MODEL_DIR` to paths on that mount. If using PostgreSQL, still persist `ACRIS_MODEL_DIR`: the database stores the model registry, while the registered model files are stored separately. Confirm both paths are writable by the service user. Do not copy the development `backend/acris.db`, `.secret`, backups, or personal assessment records to the hosted service.

### Frontend/API deployment boundary

The current deployment should serve the frontend and API on the same origin. If they are split onto separate hosts later, the frontend's relative `/api` requests, CORS allowlist, Content Security Policy, cookies/token handling, and deployment smoke tests must all be updated together. Do not just publish the static files separately and assume authentication will work.

## Saturday release checklist

### Thursday, December 10

- [x] Add Preset A landing page and route the public entry to authentication.
- [x] Apply the design system across existing frontend pages without changing the app stack.
- [x] Update the README and add this deployment/improvement plan.
- [x] Run the full API test suite and inspect any failures (54 passed).
- [ ] Complete local mobile and desktop smoke checks.

### Friday, December 11

- [ ] Push only reviewed source, documentation, tests, and public data; exclude database files, secrets, backups, model/run artifacts, and local configuration.
- [ ] Configure the hosted service, managed/persistent storage, secrets, and health check.
- [ ] Wait for first model initialization, then confirm a successful health check and login.
- [ ] Create separate assessor accounts and verify the required role screens.
- [ ] Test an assessment, explanation, review decision, batch upload, dashboard, and logout on the deployed URL.
- [ ] Record the deployment URL, test accounts through a private channel, known limitations, and a rollback contact for the assessor.

### Saturday, December 12

- [ ] Confirm the service is awake and `/api/health` is successful before the assessment.
- [ ] Re-run the short login → assessment → human review → dashboard walkthrough.
- [ ] Confirm no test data, credentials, or personal information are visible in screenshots or shared links.
- [ ] Keep the application labelled as a prototype and explain that its risk outputs are not validated lending decisions.

## Scope boundary

The Saturday target is a working, supervised assessment environment. It is not a production-readiness claim. Do not process real credit applications until the model, data governance, security, fairness, privacy, legal, performance, backup, and operational requirements have been independently reviewed and approved.
