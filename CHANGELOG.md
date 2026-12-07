# Changelog

## 0.3.0 — 2026-12-07

Answers three questions a delivery lead asks of a live project: does a concentration of knowledge actually matter, is this task going to be late, and would adding someone help?

### Upgrade notes

- Run `docker compose up --build -d --wait`. The `migrate` job applies migration `a7c2e9d14f30` (task `due_at` and `remaining_hours`).
- Re-train each project (`python -m app.cli train --project <name>`) so the model run records whether it beat the rules and the baseline. Older runs are treated as in use until then.
- Re-upload task CSVs that include **Due Date** or **Remaining Estimate** to fill the new columns.

### Added

- **Model safeguard.** After training, the model is used only if it ranked overruns better than both the rules and the baseline on the held-out later tasks and was no less accurate (Brier score within 0.01). Otherwise tasks are scored by the transparent rules, and Overview, Evaluation and `train` say why.
- **Workload-aware knowledge risk.** Each module gets its share of the project's recent work and a **priority**: knowledge risk × (0.25 + 0.75 × work weight), where the weight is the module's activity relative to the average module (capped at 1). Hotspots, the heat map and the modules table rank by priority; the raw knowledge risk is unchanged and still feeds the task model.
- **Key-person load.** `GET /projects/{id}/people` and an Overview card: each contributor code's share of recent work and the busy modules where it is the only real expert. A code is a key person when it is the sole expert for two or more busy modules or does at least 25% of the work.
- **Remaining work and due dates.** Task CSVs accept `Due Date` and `Remaining Estimate`. Every open task gets a schedule: hours left, working days to the due date × team capacity, a status (on track, tight, likely late, overdue), a 75%-of-estimate warning, the extra people needed and who already knows the module. Likely-late tasks appear in the at-risk list and an Overview tile.
- **Team capacity** setting (hours per person per working day, default 6, `CAPACITY_HOURS_PER_DAY`) in Administration.
- Open demo tasks have due dates (generated separately, so the rest of the demo is unchanged).

### Changed

- The rules path now also gives a predicted effort, so remaining work is available without a model.
- `PUT /admin/settings` accepts `alert_threshold`, `capacity_hours_per_day` or both.

## 0.2.0 — 2026-12-07

Makes the prototype ready for an internal pilot with real data, and for others to maintain.

### Upgrade notes

- **Add `APP_DB_PASSWORD` to `.env`** (any random value of at least 16 characters). Compose refuses to start without it.
- **Projects are now private by default.** Existing projects keep their members. New projects are visible only to administrators until access is granted (Administration → Project access, or `--grant-all` on the CLI).
- The leaver simulation endpoint takes a JSON body `{"contributor_code": "D001"}` instead of a query parameter.
- Run `docker compose up --build -d --wait`. The new `migrate` job applies migration `f1a7c3d9b210` (prediction timestamps).

### Added

- Task CSV import (Jira-style exports) with validation, rejected-row reasons and update-on-re-upload, from the UI and the `import-tasks` command.
- Module risk heat map (12 months) and `GET /projects/{id}/modules/trend`.
- Detail drawers for modules and tasks, with shareable links (`#/modules/<id>?p=<project>`).
- Suggested handover lead per module in the leaver simulation.
- Model freshness: trained date, age, tasks finished since training and an "out of date" flag. Tasks opened after training are scored live by the saved model.
- Evaluation shows model vs rules vs baseline on the same holdout, plus feature importance, confusion matrices, Brier score, rolling-origin cross-validation and a model card.
- Least-privilege database account for the API (insert-only audit log), created by the `migrate` job.
- `bootstrap-demo`, `import-tasks`, `purge-expired` and `provision-db-role` commands.
- Retention: old tokens and audit entries are purged on a schedule. Old model files are pruned automatically.
- `GET /meta` (version and risk thresholds), typed response schemas on every route, and admin role changes.
- CI: format check, mypy, coverage gate (80%), migrations up/down/check on PostgreSQL, Playwright browser tests. Pre-commit configuration.

### Changed

- Dashboard rebuilt as ES modules. No inline scripts or styles, so the CSP is strict (`script-src 'self'; style-src 'self'`). Larger text, better contrast, risk levels shown with icons as well as colours.
- All risk thresholds now live in `app/core/risk_policy.py`.
- Ports and the alert sender and mailbox address are configurable.

### Fixed

- Sign-in: two requests that expired at the same moment both refreshed the session. The second refresh looked like token theft and signed the user out. Refresh is now single-flight, across tabs too.
- Git commit times with a time-zone offset (for example Nepal, +05:45) were stored as if they were UTC. Some commits then landed in the future, and three tests failed.
- The modules list ran one database query per project. It is now a single query.
- `purge-expired` crashed under the API's database account. It now cleans tokens and explains that audit retention needs the owner account.
- The bandit CI step failed on an existing finding (B607).
- Static JavaScript could be served as `text/plain` on Windows. File types are now set explicitly.
