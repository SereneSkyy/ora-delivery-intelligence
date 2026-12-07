# Ora Delivery Intelligence

Ora Delivery Intelligence shows software teams where project knowledge is concentrated in too few people and which open tasks are likely to overrun their estimate, with a plain-language reason for every score. It is privacy-aware by design: contributors appear as codes, only Git metadata is read, and scores are team planning signals, not individual performance ratings.

Version 0.2.0. See [CHANGELOG.md](CHANGELOG.md) for what changed and [docs/REVIEW-2026-12.md](docs/REVIEW-2026-12.md) for the engineering review behind it.

## What it does

**For project managers and team leads**

- **Overview**: knowledge hotspots, key-person load, the highest-risk open work, tasks likely to miss their due date and whether the task model is current, in one screen.
- **Modules**: a 12-month risk heat map and a table ranked by **priority**: knowledge risk weighted by how much of the project's work the module carries, so one person owning a small, quiet module is not treated like one person owning the core. Click a module for who holds its knowledge (as contributor codes), how risk changed and a one-click departure scenario.
- **At-risk tasks**: open work ranked by overrun risk, each compared with a simple baseline and explained in up to three sentences ("Knowledge in this module is concentrated…").
- **Work left and due dates**: for each open task, the hours left (the assignee's remaining estimate, or predicted effort minus time logged), the working time before the due date at the team's capacity, a status (on track, tight, likely late, overdue), a warning once 75% of the estimate is used, and who already knows the module and could help. When only one person does, it says a helper needs ramp-up time and suggests pairing early or moving the date.
- **Leaver simulator**: what happens if a contributor leaves: modules that become orphaned or high risk, and the suggested handover lead for each.
- **Model evaluation**: the model, the transparent rules score and a naive baseline on the same later tasks; feature importance, confusion matrices, rolling-origin stability and a model card. **A model that does not beat both on those later tasks is not used**; tasks are scored by the rules, and the reason is shown.

**For administrators**

- Git history import (metadata only; bots, bulk changes and future-dated commits are rejected and counted).
- **Task CSV import** (Jira-style exports): estimates, time spent, component and dates; re-uploading updates existing tasks; assignee columns are ignored.
- Accounts and roles, **deny-by-default project access**, alert threshold, team capacity (hours per person per day) and e-mail alerts, model training and an append-only audit log.

**Engineering**

- FastAPI + PostgreSQL 17 + Alembic; Argon2id passwords; short-lived JWTs with rotating refresh tokens and reuse detection.
- The API connects with a **least-privilege database account** (rows only; cannot change the schema or alter the audit log).
- Strict Content Security Policy (no inline scripts or styles), HTTPS through Caddy, rate-limited sign-in.
- Gradient-boosting delay and effort models with a purged chronological split, SHAP explanations, model freshness tracking and live scoring of tasks opened after training.
- 107 backend tests (94% coverage, 80% enforced), mypy, ruff, bandit, pip-audit, migration round-trip on PostgreSQL and Playwright browser tests, all in CI.

## Start the complete demo

Requirements: Docker Desktop (with Compose) and a browser.

1. Copy `.env.example` to `.env`.
2. Generate three different random values with `py -c "import secrets; print(secrets.token_hex(32))"` and put them in `SECRET_KEY`, `PSEUDONYM_KEY` and `APP_DB_PASSWORD`. Change `POSTGRES_PASSWORD` too. Keep `.env` private.
3. Start everything: `docker compose up --build -d --wait`.
   The `migrate` job applies database migrations as the owner, creates the restricted `ora_app` account and exits; then the API, mailbox and HTTPS proxy start. If a secret is missing, Compose stops with a message naming it.
4. Create the demo in one step: `docker compose exec api python -m app.cli bootstrap-demo`.
   This creates an administrator, a project manager and a team lead (**passwords are printed once: save them**), a clearly labelled demonstration project the two managers can see, and a trained model.
5. Open `https://localhost` and sign in. The test mailbox is at `http://localhost:8025`, the API docs at `https://localhost/docs`.

Caddy uses a locally generated certificate, so the browser may warn until you trust it. Every port is bound to this computer only. If a port is taken, set `HTTPS_PORT`, `DB_PORT`, `MAILPIT_PORT` or `SMTP_PORT_HOST` in `.env`.

```powershell
docker compose logs -f api      # follow the API log
docker compose down             # stop (keeps data)
docker compose down -v          # stop and permanently delete the local database and models
```

**Upgrading an older checkout:** add `APP_DB_PASSWORD` to your existing `.env`, then run `docker compose up --build -d --wait`. Projects are now private by default; to open an existing project to its team, tick people under **Administration → Project access**.

## Use real data

**Git history.** Clone without checking out files, then import (from Administration or the command line):

```powershell
git clone --filter=blob:none --no-checkout https://github.com/django/django.git data/repos/django
docker compose exec api python -m app.cli import-git --name Django --path django --months 36
```

Only commit dates, authors (turned into codes with a keyed hash before storage) and changed paths are read; never file contents or names. New projects are visible only to administrators until access is granted (add `--grant-all` to give every manager and lead access at once).

**Tasks.** Export issues as CSV (for example Jira → *Export CSV (all fields)*) and upload it in **Administration → Import tasks**, or:

```powershell
docker compose cp tasks.csv api:/tmp/tasks.csv
docker compose exec api python -m app.cli import-tasks --project Django --file /tmp/tasks.csv
docker compose exec api python -m app.cli train --project Django
```

Required columns: key (`Issue key`), title (`Summary`), status and created date. Used when present: issue type, original estimate, time spent and remaining estimate (Jira seconds or hours), component or module, resolved date and due date. Rows that cannot be used are rejected with a reason and summarised on the Administration page. Training needs at least 29 completed tasks with estimates; around 200 or more gives dependable metrics.

## Operate it

Schedule these (Windows Task Scheduler or cron; details in [docs/runbook.md](docs/runbook.md)):

| Command | When | Runs as |
| --- | --- | --- |
| `docker compose exec api python -m app.cli check-alerts` | hourly | API account |
| `docker compose exec api python -m app.cli train --project <name>` | weekly, or when the Overview says the model is out of date | API account |
| `docker compose run --rm migrate python -m app.cli purge-expired` | daily | database owner (needed to apply audit retention) |

The Overview marks the model **out of date** 30 days after training and shows how many tasks have finished since then (each one is new training evidence); tasks opened after training are still scored by the current model. Older model files are pruned automatically (`MODEL_ARTIFACTS_TO_KEEP`, default 3).

## Develop

```powershell
docker compose up -d db mailpit
cd backend
py -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
alembic upgrade head
python -m app.cli bootstrap-demo
uvicorn app.main:app --reload            # http://127.0.0.1:8000
```

Checks (the same as CI, from `backend`):

```powershell
ruff check . ; ruff format --check . ; mypy ; pytest --cov=app ; bandit -q -r app
```

Browser tests run against any running instance:

```powershell
pip install -r ..\e2e\requirements.txt; python -m playwright install chromium
$env:E2E_BASE_URL="http://127.0.0.1:8000"; $env:E2E_PASSWORD="<demo password>"
cd ..; pytest e2e --browser chromium
```

They expect the demo accounts to share one password: create them with `bootstrap-demo --password-env E2E_PASSWORD`. Optional: `pip install pre-commit; pre-commit install` runs ruff on every commit.

The dashboard is plain ES modules (no build step) in `frontend/assets/js`: `api.js` (requests, single-flight token refresh), `dom.js` (an auto-escaping `html` template and formatters), `router.js` (shareable links like `#/modules/<id>?p=<project>`) and one file per page in `views/`.

## Repository map

- `backend/app/api`: HTTP routes (auth, projects, admin), each with typed response schemas in `app/schemas`.
- `backend/app/analytics`: knowledge-risk and rules-based task scoring.
- `backend/app/ml`: features, training and evaluation, scoring, SHAP explanations.
- `backend/app/ingestion`: metadata-only Git reader, task CSV reader, synthetic demo tasks.
- `backend/app/services`: logic shared by the API and CLI (risk snapshots, imports, alerts, maintenance).
- `backend/app/core`: settings, security, roles, the risk policy (all thresholds in one place) and rate limiting.
- `backend/alembic`: schema migrations. `backend/tests`: API, analytics and model tests.
- `frontend`: the dashboard. `e2e`: Playwright browser tests. `deploy`: Caddy configuration.
- `docs`: demo script, runbook, design-vs-implementation and the review. `coursework`: original coursework documents.

## Scaling notes

Built to run as a single API container for one organisation. Before running several API replicas, move the in-memory sign-in rate limiter to a shared store (for example Redis), put model files on shared storage, and run the scheduled jobs from one place. The database layer, migrations and least-privilege role already work unchanged with a managed PostgreSQL service. Training and imports run on worker threads, so the API stays responsive while they work; for very large repositories, move them to a job queue.

## Boundaries

Not included yet: a live Jira or Ora connector (CSV import covers the data), SSO, multi-company hosting and production certificate management. The demonstration project's tasks are synthetic and generated partly from module risk, so its metrics prove the pipeline works, not real-world accuracy; train on real task exports before drawing conclusions. Contributor codes are pseudonyms, but ownership patterns remain sensitive metadata: protect the database and the pseudonymization key.
