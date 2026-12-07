# Runbook

How to run, schedule, back up and troubleshoot Ora Delivery Intelligence with Docker Compose.

## Start and stop

- Start or upgrade: `docker compose up --build -d --wait` (returns when every service is healthy).
- Status: `docker compose ps`. `migrate` shows *exited (0)*: that is expected, since it is a one-shot job.
- API logs: `docker compose logs -f api`. Migration logs: `docker compose logs migrate`.
- Stop, keeping data: `docker compose down`. Reset everything: `docker compose down -v` (permanently deletes the database and model files).

## What happens at start-up

1. `db` (PostgreSQL 17) becomes healthy.
2. `migrate` connects as the **database owner** (`POSTGRES_USER`), runs `alembic upgrade head`, then `python -m app.cli provision-db-role`. That command creates or updates the restricted account `APP_DB_USER` (default `ora_app`) with password `APP_DB_PASSWORD`. Its rights:
   - read, insert, update and delete rows in application tables;
   - **insert only** into `audit_log` (no update, delete or truncate);
   - no rights to create, alter or drop tables, and no writes to `alembic_version`.
3. `api` starts only after `migrate` succeeded and connects as the restricted account.
4. `caddy` starts when the API is healthy and serves `https://localhost`.

If `migrate` fails, the API does not start; read `docker compose logs migrate`. Changing `APP_DB_PASSWORD` takes effect on the next `up`: the job updates the role's password.

## First-run setup

`docker compose exec api python -m app.cli bootstrap-demo` creates the three demo accounts (passwords printed once), a demonstration project visible to the demo manager and lead, and a trained model. It is safe to run again: existing accounts and projects are left unchanged and the model is retrained.

For real use, create accounts individually instead:

```powershell
docker compose exec api python -m app.cli create-user --email ana@ora.example --name "Ana Shrestha" --role project_manager
```

Then import data (README → *Use real data*) and grant access under **Administration → Project access**. New projects are visible only to administrators until access is granted.

## Scheduled jobs

All jobs are plain commands, so any scheduler works. Example cron lines (Linux server):

```
0 * * * *    cd /srv/ora-di && docker compose exec -T api python -m app.cli check-alerts
0 2 * * 0    cd /srv/ora-di && docker compose exec -T api python -m app.cli train --project "Django"
30 3 * * *   cd /srv/ora-di && docker compose run --rm -T migrate python -m app.cli purge-expired
```

On Windows, create Task Scheduler actions running `docker` with the same arguments and "Start in" set to the repository folder.

- `check-alerts` is safe to repeat: a task is never alerted twice, and a failed mail delivery records nothing so the next run retries.
- `train` must run in the `api` container, which holds the model files volume. It keeps the newest `MODEL_ARTIFACTS_TO_KEEP` (default 3) model files per project and deletes older ones.
- `purge-expired` deletes refresh tokens that expired or were revoked more than `REVOKED_TOKEN_RETENTION_DAYS` ago, and audit entries older than `AUDIT_RETENTION_DAYS`. It must run as the owner (through `migrate`). Run in `api`, it still cleans tokens but keeps audit entries, prints why and exits with code 2.

## Backups and recovery

- Database: `docker compose exec -T db pg_dump -U ora -Fc ora_di > ora_di.dump`. Restore into an empty database with `pg_restore`, then run `docker compose up -d --wait` so `migrate` re-applies the restricted role.
- Model files live in the `models_data` volume. They can always be recreated with `train`, so backing them up is optional.
- Keep `.env` (especially `PSEUDONYM_KEY`) with the backup. Without the same key, existing contributor codes remain but future imports would produce different codes for the same people.

## Troubleshooting

- **Forgotten password or locked account:** `docker compose exec api python -m app.cli reset-password --email you@example.com` prints a new password once, unlocks the account and signs it out everywhere.
- **Compose stops with "Set APP_DB_PASSWORD in .env"** (or SECRET_KEY / PSEUDONYM_KEY): add the value to `.env` (README step 2). There are deliberately no defaults.
- **"ports are not available" on Windows:** another program, or a Windows-reserved range (`netsh interface ipv4 show excludedportrange protocol=tcp`), uses the port. Set `HTTPS_PORT`, `DB_PORT`, `MAILPIT_PORT` or `SMTP_PORT_HOST` in `.env`.
- **Git import says "Git is not installed" or "dubious ownership":** rebuild with `docker compose up --build -d`. The image installs Git and marks the read-only mount as safe.
- **"No usable commits":** the history window may be too short for the clone, or every record was rejected (bots or bulk changes). The message says how many were rejected.
- **Task CSV rejected rows:** the Administration page lists reasons such as missing created date, resolved before created, or an unknown module. Map the component or path column to module names that exist in the Git import.
- **Model "out of date":** retrain (Administration → Train, or the `train` command).
- **Everyone gets "too many attempts":** sign-in allows `LOGIN_ATTEMPTS_PER_WINDOW` (default 10) per `LOGIN_WINDOW_SECONDS` (300) per client address. The API trusts Caddy's forwarded address, so one person cannot lock out the team.
- **Signed out unexpectedly:** reusing an old refresh token is treated as theft and ends every session for that account. The dashboard refreshes once per browser (across tabs), so this should only happen if a token really was copied.

## Health and checks

- Health: `https://localhost/health`. Version and risk thresholds: `https://localhost/meta`.
- API reference (development only): `https://localhost/docs`.
- Mailbox: `http://localhost:8025`.
- Code checks, from `backend`: `ruff check .`, `ruff format --check .`, `mypy`, `pytest --cov=app`, `bandit -q -r app`.
- Migrations against a running PostgreSQL: `alembic upgrade head` then `alembic check` (should say "No new upgrade operations detected").

## Security boundary

This setup is suitable for an internal pilot on one machine or VM:
- secrets come from `.env`;
- the API uses a least-privilege database account;
- the audit trail is append-only;
- the CSP is strict;
- all ports bind to localhost.

Before exposing it beyond that:
- put it behind the organisation's TLS certificate and single sign-on;
- use a managed mail relay instead of Mailpit;
- move secrets into a secret store;
- have the deployment reviewed. It has not had an external security audit.
