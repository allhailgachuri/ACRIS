# Deploy ACRIS on Render

This is a beginner-friendly guide for putting ACRIS online for a supervised
demonstration. It uses Render because ACRIS is a Python/FastAPI application
that serves its own frontend, and Render can attach persistent storage.

> **Important:** This is a prototype deployment, not a production lending
> system. Use synthetic demonstration data only. Do not enter real applicant
> information or use ACRIS as the sole basis for a lending decision. The model
> has not been validated for real lending use.

## What you are deploying

Deploy ACRIS as **one Python Web Service**, not as a static website. FastAPI
serves both the API and the files in `frontend/`; the browser expects the API
on the same origin. You do not need a separate frontend host or a Node build
step.

This guide uses SQLite on a Render persistent disk for a small, single-instance
demonstration. It also keeps trained model files and backups on that disk. A
longer-lived pilot should use managed PostgreSQL and a reviewed backup and
recovery process.

## Before you start

You will need:

- A GitHub account with access to
  [allhailgachuri/ACRIS](https://github.com/allhailgachuri/ACRIS).
- A Render account. Render's persistent disks require a **paid web service**.
- A computer with Python available, for generating secrets.
- A password manager or another secure place to store the deployment secrets.

The current deployment source is the `main` branch. Do not put passwords,
secret keys, real applicant data, database files, or model artifacts in GitHub.

### Generate the two deployment secrets

Open PowerShell or a terminal on your computer and run each command separately:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

Save the output as the value for `ACRIS_SECRET` in your password manager. This
is a private signing/encryption secret; keep it stable between deploys.

Generate a different value for the first administrator password:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(24))"
```

Save this second output as the value for `ACRIS_ADMIN_PASSWORD`. You will use
it for the first administrator sign-in, then ACRIS will ask you to change it.
Do not paste either value into this guide, source code, a screenshot, or a
GitHub commit.

> Set these values **before the first service startup**. ACRIS creates its
> initial admin account only when the database has no users. Changing
> `ACRIS_ADMIN_PASSWORD` later does not change an existing account's password.
> Changing `ACRIS_SECRET` can invalidate sessions and make previously
> encrypted data unreadable.

## Step 1: Connect GitHub to Render

1. Sign in to [Render](https://dashboard.render.com/).
2. If asked, authorize Render to access your GitHub account and the ACRIS
   repository.
3. In the Render dashboard, choose **New** → **Web Service**.
4. Select `allhailgachuri/ACRIS` and click **Connect**.

If you cannot see the repository, return to Render's Git-provider settings and
grant access to that repository.

## Step 2: Configure the web service

In the service setup form, use these values:

| Render setting | Value |
|---|---|
| Name | `acris-demo` (or another available name) |
| Branch | `main` |
| Language / Runtime | `Python 3` |
| Root Directory | Leave blank (the repository root) |
| Build Command | `python -m pip install -r requirements.txt` |
| Start Command | `cd backend && python -m uvicorn main:app --host 0.0.0.0 --port $PORT --workers 1` |
| Instance count | One |
| Python version | `3.11.11` |

The start command is for Render's Linux environment; copy it exactly, including
`$PORT`. Render supplies that port automatically. Do not set a fixed port.
Python 3.11.11 is specified rather than relying on Render's changing default.

Choose a **paid** instance with enough memory for the first model
initialization. That first startup can take several minutes. A free web service
can sleep when idle and loses local filesystem changes on restart or deploy, so
it is not suitable for this SQLite-and-disk setup.

## Step 3: Attach persistent storage

In the service setup form, open **Advanced** and add a persistent disk:

1. Set the mount path to `/var/data`.
2. Choose a size with room for the SQLite database, trained model files, and
   backups.
3. Keep the instance count at one. This demo uses SQLite and process-local
   scheduling/rate-limit state.

Only files stored under `/var/data` will survive service restarts and deploys.
The next step configures ACRIS to store its writable data there.

## Step 4: Add environment variables before creating the service

In the service setup form's environment-variable section, add these values
before clicking **Create Web Service**:

| Key | Value | Purpose |
|---|---|---|
| `PYTHON_VERSION` | `3.11.11` | Select the Python runtime explicitly. |
| `ACRIS_SECRET` | The first generated secret | Keeps session signing and derived data encryption stable. |
| `ACRIS_ADMIN_PASSWORD` | The second generated secret | Sets the initial admin password on a new database. |
| `ACRIS_DB` | `/var/data/acris.db` | Stores the SQLite database on the persistent disk. |
| `ACRIS_MODEL_DIR` | `/var/data/models` | Keeps trained model files across deploys. |
| `ACRIS_BACKUP_DIR` | `/var/data/backups` | Keeps application backups on the persistent disk. |
| `ACRIS_OPEN_REGISTRATION` | `0` | Keeps public self-registration closed. |
| `ACRIS_SCHEDULER` | `1` | Runs scheduled work on the single service instance. |
| `ACRIS_HSTS` | `1` | Enables HSTS when Render is serving the app over HTTPS. |

Do not add a `PORT` variable; Render sets it. You can leave `ACRIS_DATA_KEY`
unset: ACRIS derives it from `ACRIS_SECRET`. If you already choose to set
`ACRIS_DATA_KEY`, generate a separate 32-byte hex secret and keep it stable too.

`ACRIS_STRICT_RBAC=1` is optional. It limits the admin role to administration,
so turn it on only if you will create and test separate officer, risk-manager,
data-scientist, and compliance accounts.

Review the two secret values carefully. If the service starts with missing
secrets and creates its first database, fixing the environment variables later
will not reset the already-created admin account.

## Step 5: Create and deploy

1. Recheck the branch, commands, disk, and environment variables.
2. Click **Create Web Service**.
3. Open the service's **Events** or **Logs** view and follow the first deploy.
4. Wait for dependency installation and model initialization to finish. The
   first launch is slower than later launches.
5. If the deploy fails, read the first error in the build or runtime logs and
   use the troubleshooting section below.

## Step 6: Set the health check

After the service has been created:

1. Open the service's **Settings** page.
2. Find **Health Checks**, click **Edit**, and set the path to:

   ```text
   /api/health
   ```

3. Save the setting and allow Render to check the running service.

Open `https://<your-service-name>.onrender.com/api/health` in a browser,
replacing `<your-service-name>` with the name shown in Render. Confirm the
JSON includes `"status":"ok"`. An HTTP success page by itself is not enough:
ACRIS can return HTTP 200 with `"status":"degraded"` if its database or model
is not ready.

## Step 7: Sign in and secure the demo

1. Open `https://<your-service-name>.onrender.com/`.
2. Choose **Sign in** and enter username `admin` and the value you set for
   `ACRIS_ADMIN_PASSWORD`.
3. Change the password when prompted and store the new one securely.
4. In Administration, create individual accounts for the people assessing
   the demo. Give each person only the role they need.
5. Keep registration closed unless you deliberately need public account
   creation. Do not create public demo accounts or share credentials in a
   public document.

If this database has been used before, an existing admin account keeps its
existing password; the environment variable only bootstraps a new database.
Use that existing admin account rather than expecting a redeploy to reset it.

## Step 8: Run a demonstration smoke test

Use synthetic or built-in sample information only. Confirm each of the
following on the hosted URL:

- The landing page loads and its sign-in action opens authentication.
- Admin sign-in works, and the password-change prompt completes.
- A synthetic assessment returns a result and explanation.
- A saved assessment appears in history, and a human review can be recorded.
- Batch scoring and the dashboards load.
- Logout returns you to the public entry page.
- The health endpoint still reports `"status":"ok"`.
- The layout is usable at phone, tablet, and desktop sizes. Confirm touch and
  keyboard behavior on a physical phone as well as in a desktop browser.

If a page fails, check Render's runtime logs and the browser's developer
console. Do not diagnose a successful deployment from the landing page alone;
also verify the API and a complete signed-in workflow.

## Step 9: Share the deployment safely

Share the public service URL and assessor instructions through the channel
your assessment team uses. Share passwords privately, never in this file, a
GitHub issue, a screenshot, or a public chat. Explain that:

- ACRIS is a demonstration prototype, not a validated lending decision system.
- Its model and training data have not been validated for the assessor's
  lending context.
- Only synthetic demonstration records should be entered.

## Deploy future updates

Render can automatically deploy new commits pushed to the connected `main`
branch. From the project folder, after reviewing and testing your changes, run:

```sh
git add <the-files-you-intend-to-publish>
git commit -m "Describe the change"
git push origin main
```

Watch the Render **Events** and **Logs** for the new deploy, then repeat the
health check and smoke test. Database contents and model files under `/var/data`
are separate from the GitHub source and should persist across code deploys.

## Troubleshooting

| Problem | What to check |
|---|---|
| Repository is missing in Render | Re-authorize GitHub access for `allhailgachuri/ACRIS`. |
| Dependency installation fails | Confirm the root directory is blank and the build command is exactly `python -m pip install -r requirements.txt`. |
| `main` cannot be imported | Confirm the start command includes `cd backend &&` and uses `main:app`. |
| Service cannot bind to a port | Confirm the command uses `--host 0.0.0.0 --port $PORT`; do not hard-code a port. |
| Health JSON says `degraded` | Read runtime logs; verify the model initialized and `/var/data` is mounted and writable. |
| Login fails on a first deploy | Confirm `ACRIS_ADMIN_PASSWORD` was set before first startup. If the database already has an admin, the environment value will not replace that user's password. |
| Data or models disappear after a restart | Confirm the disk mount is `/var/data` and `ACRIS_DB`, `ACRIS_MODEL_DIR`, and `ACRIS_BACKUP_DIR` point under it. |
| First deploy runs out of time or memory | Check startup logs and use a paid instance with more memory; model initialization happens on first startup. |
| Service sleeps during the demo | Confirm the service is on a paid instance; free web services sleep when idle. |

## Further reading

- [Render: Deploy a FastAPI app](https://render.com/docs/deploy-fastapi)
- [Render: Persistent disks](https://render.com/docs/disks)
- [Render: Health checks](https://render.com/docs/health-checks)
- [Render: Environment variables and secrets](https://render.com/docs/configure-environment-variables)
- [Render: Python version selection](https://render.com/docs/python-version)
- [ACRIS improvements and operational limitations](improvements.md)
