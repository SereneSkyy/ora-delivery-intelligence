# Eight-minute demo walkthrough

Every step below is covered by the browser tests in `e2e/test_smoke.py`, so the path is known to work.

## 0:00–1:00 · Sign in and set context

Sign in as the project manager. The **Demo data** badge and banner show that commits and tasks are synthetic. The product reports team knowledge patterns; it never scores individual performance, and contributors appear only as codes such as `D001`.

## 1:00–2:00 · Overview

Read the four cards (modules, knowledge hotspots, open tasks, tasks to review). Point to **Task scoring**: it says whether the model is current and how many tasks finished since training. Click the top hotspot (`django/db`): the details open in one click. A high score is a prompt for a team conversation, not a prediction that someone will leave.

## 2:00–3:00 · Modules

Open **Modules**. The heat map shows 12 months of risk per module (amber and red = concentrated knowledge). Point to a module whose risk grew. Open its details: who holds the knowledge (codes and shares), the people-needed estimate (how many leading contributors cover ~80% of recent activity) and how long since anyone else changed it. Press Escape to close. The link in the address bar can be shared with a colleague who has access.

## 3:00–4:00 · Leaver scenario

From the module details, choose **Simulate the lead contributor leaving**: the scenario runs for that module's lead (`D001`). Alternatively, open **Leaver simulator**, where contributors are ranked by how many modules they lead. Compare risk before and after. Modules marked **orphaned** have nobody left who worked on them. For each affected module, the simulator names the **suggested handover lead**, the remaining contributor with the most recent activity there. The scenario is hypothetical and recorded in the audit log.

## 4:00–5:00 · Work that needs review

Open **At-risk tasks** and click the top task. Read **Why it was flagged** (up to three plain sentences from SHAP), the comparison with the simple baseline, the predicted effort and when it was scored. Before training, scores come from transparent rules and are labelled as such.

## 5:00–6:00 · Evaluation

Open **Model evaluation**. The model, the rules score and the baseline are all tested on the same later tasks, which the model never saw. Explain precision, recall, ROC-AUC and Brier score briefly. Show the confusion matrices, what drives the model, and the rolling-origin stability check. End on the **model card**: the data is synthetic, so these numbers show the pipeline works, not real-world accuracy.

## 6:00–7:00 · Team access

Sign in as the team lead. There is no Administration link, and opening `#/admin` directly falls back to the Overview. Projects are private by default: a lead sees only projects an administrator has granted.

## 7:00–8:00 · Administration and alerts

Sign in as administrator and open **Administration**:
- project data: demo, Git import, task CSV upload, training and the rejected-records summary;
- **Project access** checkboxes;
- the alert threshold, then **Check and send alerts now**, then the e-mail in Mailpit (`http://localhost:8025`);
- accounts with role changes;
- the audit log, which shows the leaver scenario from earlier.

Close with the boundaries in the README.

## Before presenting

- `docker compose up --build -d --wait`, then `docker compose exec api python -m app.cli bootstrap-demo`. Save the three printed passwords.
- Open `https://localhost` and `http://localhost:8025` once, so the local certificate warning is out of the way.
- Optional: import a real repository (README → *Use real data*) to show knowledge risk on genuine history. Grant the manager access to it under **Project access**.
- If Docker or e-mail is unavailable, run the app locally (README → *Develop*) and explain the alert flow from the API docs.
