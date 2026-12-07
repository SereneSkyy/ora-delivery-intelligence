# Design (Weeks 3–5 reports) versus the working prototype

Use this when writing the final report, so every claim matches the software. "Done" means implemented and covered by an automated test or a recorded manual check. Updated for version 0.2.0.

| Design commitment | Status | Note |
|---|---|---|
| Metadata-only Git ingestion, no source contents | Done | Tested against a real temporary Git repository. Commit times are stored in UTC. |
| Pseudonymized contributors (keyed hash) | Done | Tests confirm names/e-mails never appear in any API response. |
| Validation + rejected-records queue | Done | Git: bots, future dates, no author, bulk (>300 files). Task CSV: missing fields, impossible dates, duplicates, unknown modules. Summarised on the Administration page. |
| Merging one person's several e-mail addresses | Partly | `.mailmap` and GitHub no-reply forms are honoured; other aliases are not detected. |
| Recency-weighted authorship, bus factor, 0–100 risk | Done | Thresholds in one place (`core/risk_policy.py`), served to the dashboard via `/meta`. |
| Leaver simulation | Done | Orphaned modules score 100; each affected module names a suggested handover lead. |
| "Recent change rate" and "months since another person touched it" | Done | Both are model features (`recent_commits_90d`, `days_since_other_contributor`) and shown in plain words. |
| Task delay + effort models, time split, baselines, SHAP | Done | Purged chronological split, rolling-origin check, Brier score, confusion matrix, model card. Shuffled-label test guards against leakage. |
| "75% of estimate consumed" baseline | Done (0.3.0) | Shown as a warning on each open task, alongside remaining work against the due date. |
| Heat map | Done | 12-month module risk heat map on the Modules page (`/projects/{id}/modules/trend`). |
| E-mail alert to the project manager | Done | One digest per project to its project managers; Mailpit in the demo. |
| Automatic retraining / feedback loop | Partly | Model age is tracked and shown as "out of date" after 30 days; tasks opened after training are scored live; retraining runs on a schedule via the CLI. |
| Role-based access, project-level access, audit log | Done | Deny-by-default project access; role changes; append-only audit log enforced by the database. |
| Least-privilege database roles | Done | Migrations run as the owner; the API uses `ora_app` (rows only, insert-only audit log). Verified on PostgreSQL 17. |
| React/Vite front end | Not done (by choice) | Plain ES modules served by FastAPI, no build step; same screens plus heat map, detail drawers and shareable links. Browser-tested with Playwright. |
| Jira / Ora task connector | Partly | CSV import of Jira-style exports with validation and upsert. A live API connector is the next step. |
| Real-world accuracy of delay models | Not shown | Demo outcomes are synthetic. Train on real task exports before making accuracy claims. |
