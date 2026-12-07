// Administration: project data, access, alerts, people and the audit log.

import { get, patch, post, put } from "../api.js";
import { announce, dateTime, emptyState, html, plural, ROLE_LABELS, roleLabel } from "../dom.js";
import { currentProject, state } from "../state.js";

const roleOptions = (selected) =>
  Object.entries(ROLE_LABELS).map(
    ([value, label]) => html`<option value="${value}" ${value === selected ? "selected" : ""}>${label}</option>`,
  );

const grantBox = html`<label class="check"><input type="checkbox" name="grant_access_to_all" />
  Give every project manager and team lead access now <small>(otherwise only administrators see it until you grant access)</small></label>`;

function dataSection(project, rejected) {
  const canImportTasks = project && project.source_type !== "demo";
  return html`<h2 class="admin-heading">Project data</h2>
    <div class="grid admin-grid">
      <form id="demo-form" class="card form-card">
        <h3>Create a demonstration project</h3>
        <p class="muted">Synthetic commits and tasks, clearly labelled as demo data.</p>
        <label class="field-label">Project name<input class="control" name="name" value="Django Demo" required minlength="2" maxlength="120" /></label>
        <label class="field-label">Synthetic tasks<input class="control" name="task_count" type="number" min="30" max="1000" value="400" required /></label>
        ${grantBox}
        <button class="button primary" type="submit">Create demonstration project</button>
      </form>
      <form id="import-form" class="card form-card">
        <h3>Import Git history</h3>
        <p class="muted">Reads commit dates, authors (turned into codes) and changed paths from a clone under <code>data/repos</code>. Never file contents.</p>
        <label class="field-label">Project name<input class="control" name="name" placeholder="Django" required minlength="2" maxlength="120" /></label>
        <div class="form-row">
          <label class="field-label">Folder under data/repos<input class="control" name="repo_path" placeholder="django" required /></label>
          <label class="field-label">History · months<input class="control" name="months" type="number" min="1" max="60" value="36" required /></label>
        </div>
        ${grantBox}
        <button class="button soft" type="submit">Import repository history</button>
      </form>
      <form id="tasks-form" class="card form-card">
        <h3>Import tasks${project ? html` · ${project.name}` : ""}</h3>
        <p class="muted">Upload a CSV export (for example from Jira). Re-uploading a newer export updates existing tasks. Assignee columns are ignored.</p>
        <label class="field-label">CSV file<input class="control file" name="file" type="file" accept=".csv,text/csv" ${canImportTasks ? "" : "disabled"} required /></label>
        <p class="metric-foot">Needs columns for key, title (summary), status and created date; estimate, time spent, component and resolved date are used when present.</p>
        <button class="button soft" type="submit" ${canImportTasks ? "" : "disabled"}>Upload tasks</button>
        ${project && !canImportTasks ? html`<p class="metric-foot">Choose a Git project: demonstration projects keep their synthetic tasks.</p>` : ""}
      </form>
      <section class="card form-card">
        <h3>Train models${project ? html` · ${project.name}` : ""}</h3>
        <p class="muted">Fits the delay and effort models on completed tasks (at least 29), using earlier tasks to train and later ones to test.</p>
        <button class="button primary" type="button" data-action="train" ${project ? "" : "disabled"}>Train project models</button>
        ${rejected
          ? html`<div class="rejected"><strong>${plural(rejected.total, "record")} rejected during imports</strong>
              ${rejected.total
                ? html`<ul>${Object.entries(rejected.reasons).map(([reason, count]) => html`<li>${count} × ${reason}</li>`)}</ul>`
                : html`<p class="metric-foot">Nothing was rejected.</p>`}</div>`
          : ""}
      </section>
    </div>`;
}

function accessSection(project, members) {
  if (!project) return "";
  return html`<h2 class="admin-heading">Project access · ${project.name}</h2>
    <form id="members-form" class="card form-card">
      <p class="muted">Only the people ticked here (and administrators) can see this project. Everyone else gets “not found”.</p>
      <div class="grid two-col">${members.length
        ? members.map(
            (person) => html`<label class="member-choice"><input type="checkbox" name="email" value="${person.email}" ${person.assigned ? "checked" : ""} ${person.is_active ? "" : "disabled"} />
              <span><strong>${person.full_name}</strong><small>${roleLabel(person.role)} · ${person.email}${person.is_active ? "" : " · disabled"}</small></span></label>`,
          )
        : html`<span class="metric-foot">Create a project manager or team lead account first.</span>`}</div>
      <button class="button soft" type="submit">Save project access</button>
    </form>`;
}

function alertsSection(settings, alerts) {
  return html`<h2 class="admin-heading">Alerts and planning</h2>
    <div class="grid admin-grid">
      <form id="settings-form" class="card form-card">
        <h3>Alert threshold</h3>
        <p class="muted">Open tasks at or above this overrun risk are e-mailed once to each project's managers (fallback: ${settings.alert_recipient}).</p>
        <label class="field-label">Threshold · 30–95<input class="control" name="alert_threshold" type="number" min="30" max="95" value="${settings.alert_threshold}" required /></label>
        <h3>Team capacity</h3>
        <p class="muted">Productive hours one person spends on planned work per working day. Used to say whether open tasks are likely to miss their due date.</p>
        <label class="field-label">Hours per person per day · 1–12<input class="control" name="capacity_hours_per_day" type="number" min="1" max="12" step="0.5" value="${settings.capacity_hours_per_day}" required /></label>
        <div class="button-row">
          <button class="button soft" type="submit">Save settings</button>
          <button class="button" type="button" data-action="alerts">Check and send alerts now</button>
          <a class="link" href="${settings.mailbox_url}" target="_blank" rel="noreferrer">Open mailbox ↗</a>
        </div>
      </form>
      <section class="card table-card">
        <div class="table-tools"><h3 class="section-title">Recently sent</h3><span class="section-note">${plural(alerts.length, "alert")}</span></div>
        <div class="table-scroll"><table><thead><tr><th scope="col">Sent</th><th scope="col">Project</th><th scope="col">Task</th><th scope="col">Risk</th></tr></thead>
          <tbody>${alerts.length
            ? alerts.slice(0, 8).map((a) => html`<tr><td>${dateTime(a.sent_at)}</td><td>${a.project}</td><td><strong>${a.task_key}</strong> ${a.title}</td><td>${Math.round(a.risk_score)}%</td></tr>`)
            : html`<tr><td colspan="4">${emptyState("No alerts sent yet.")}</td></tr>`}</tbody></table></div>
      </section>
    </div>`;
}

function peopleSection(users) {
  return html`<h2 class="admin-heading">People</h2>
    <div class="grid admin-grid">
      <form id="user-form" class="card form-card">
        <h3>Add a team member</h3>
        <label class="field-label">Full name<input class="control" name="full_name" required minlength="2" /></label>
        <label class="field-label">Email address<input class="control" name="email" type="email" required /></label>
        <div class="form-row">
          <label class="field-label">Role<select class="control" name="role">${roleOptions("project_manager")}</select></label>
          <label class="field-label">Temporary password<input class="control" name="password" type="password" minlength="12" autocomplete="new-password" required /></label>
        </div>
        <button class="button soft" type="submit">Create account</button>
      </form>
      <section class="card table-card">
        <div class="table-tools"><h3 class="section-title">Accounts</h3><span class="section-note">${plural(users.length, "person", "people")}</span></div>
        <div class="table-scroll"><table><thead><tr><th scope="col">Name</th><th scope="col">Role</th><th scope="col">Last sign-in</th><th scope="col">Status</th></tr></thead>
          <tbody>${users.map((person) => {
            const self = person.id === state.user?.id;
            return html`<tr><th scope="row">${person.full_name}<div class="metric-foot">${person.email}</div></th>
              <td><label class="visually-hidden" for="role-${person.id}">Role for ${person.full_name}</label>
                <select class="control compact" id="role-${person.id}" data-role-user="${person.id}" ${self ? "disabled" : ""}>${roleOptions(person.role)}</select></td>
              <td>${dateTime(person.last_login_at)}</td>
              <td><button class="button ${person.is_active ? "" : "soft"}" type="button" data-toggle-user="${person.id}" data-active="${person.is_active}" ${self ? "disabled" : ""}>${person.is_active ? "Disable" : "Enable"}</button></td></tr>`;
          })}</tbody></table></div>
      </section>
    </div>`;
}

function auditSection(audit) {
  return html`<h2 class="admin-heading">Audit log</h2>
    <section class="card table-card"><div class="table-scroll"><table>
      <thead><tr><th scope="col">When</th><th scope="col">Action</th><th scope="col">By</th><th scope="col">Address</th><th scope="col">Details</th></tr></thead>
      <tbody>${audit.length
        ? audit.map((entry) => html`<tr><td>${dateTime(entry.at)}</td><td><strong>${entry.action.replaceAll("_", " ")}</strong></td><td>${entry.user || "—"}</td><td>${entry.ip || "—"}</td>
            <td class="reason-list">${entry.details ? Object.entries(entry.details).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ") : ""}</td></tr>`)
        : html`<tr><td colspan="5">${emptyState("No events yet.")}</td></tr>`}</tbody></table></div></section>`;
}

const formData = (form) => Object.fromEntries(new FormData(form));
const checked = (form, name) => Boolean(form.querySelector(`[name=${name}]`)?.checked);

async function busy(button, label, action) {
  const original = button.textContent;
  button.disabled = true;
  button.textContent = label;
  try {
    await action();
  } catch (error) {
    announce(error.message, "error");
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

export const adminView = {
  id: "admin",
  title: "Administration",
  subtitle: "Project data, access, alerts and accounts. Every change is recorded in the audit log.",
  icon: "⚙",
  adminOnly: true,
  needsProject: false,
  async render({ projectId }) {
    const project = currentProject();
    const [users, settings, members, audit, alerts, rejected] = await Promise.all([
      get("/admin/users"),
      get("/admin/settings"),
      projectId ? get(`/admin/projects/${projectId}/members`) : Promise.resolve([]),
      get("/admin/audit?limit=25"),
      get("/admin/alerts?limit=25"),
      projectId ? get(`/admin/projects/${projectId}/rejected`) : Promise.resolve(null),
    ]);
    return html`${dataSection(project, rejected)}${accessSection(project, members)}${alertsSection(settings, alerts)}${peopleSection(users)}${auditSection(audit)}`;
  },
  bind(root, { projectId, reload, openProject }) {
    root.querySelector("#demo-form")?.addEventListener("submit", (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const data = formData(form);
      busy(form.querySelector("button[type=submit]"), "Creating…", async () => {
        const created = await post("/admin/demo-project", {
          name: data.name,
          task_count: Number(data.task_count),
          grant_access_to_all: checked(form, "grant_access_to_all"),
        });
        announce(`Created “${created.name}”; ${plural(created.members_granted, "person", "people")} given access.`);
        await openProject(created.id, "admin");
      });
    });
    root.querySelector("#import-form")?.addEventListener("submit", (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const data = formData(form);
      busy(form.querySelector("button[type=submit]"), "Importing… this can take a minute", async () => {
        const result = await post("/admin/ingest", {
          name: data.name,
          repo_path: data.repo_path,
          months: Number(data.months),
          grant_access_to_all: checked(form, "grant_access_to_all"),
        });
        announce(`Imported ${result.commits_imported} commits into ${result.modules_found} modules; ${result.rejected_records} records rejected.`);
        await openProject(result.id, "admin");
      });
    });
    root.querySelector("#tasks-form")?.addEventListener("submit", (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const file = form.querySelector("input[type=file]").files[0];
      if (!file) return announce("Choose a CSV file first.", "error");
      busy(form.querySelector("button[type=submit]"), "Uploading…", async () => {
        const result = await post(`/admin/projects/${projectId}/tasks/import`, { csv: await file.text() });
        announce(`${result.created} created, ${result.updated} updated, ${result.rejected} rejected.`, result.rejected ? "warn" : "info");
        reload();
      });
    });
    root.querySelector("[data-action=train]")?.addEventListener("click", (event) => {
      busy(event.currentTarget, "Training…", async () => {
        const result = await post(`/admin/train?project_id=${projectId}`);
        announce(`Trained on ${result.training_count} tasks, tested on ${result.sample_count}. See Model evaluation.`);
        reload();
      });
    });
    root.querySelector("#members-form")?.addEventListener("submit", (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const emails = new FormData(form).getAll("email");
      busy(form.querySelector("button[type=submit]"), "Saving…", async () => {
        const result = await put(`/admin/projects/${projectId}/members`, { emails });
        announce(`Access saved for ${plural(result.assigned_count, "person", "people")}.`);
      });
    });
    root.querySelector("#settings-form")?.addEventListener("submit", (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      busy(form.querySelector("button[type=submit]"), "Saving…", async () => {
        const values = formData(form);
        await put("/admin/settings", {
          alert_threshold: Number(values.alert_threshold),
          capacity_hours_per_day: Number(values.capacity_hours_per_day),
        });
        announce("Settings saved.");
      });
    });
    root.querySelector("[data-action=alerts]")?.addEventListener("click", (event) => {
      busy(event.currentTarget, "Checking…", async () => {
        const result = await post("/admin/alerts/check");
        announce(`${plural(result.new_alerts, "new alert")} in ${plural(result.emails_sent, "e-mail")}.`);
        reload();
      });
    });
    root.querySelector("#user-form")?.addEventListener("submit", (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      busy(form.querySelector("button[type=submit]"), "Creating…", async () => {
        await post("/admin/users", formData(form));
        announce("Account created. Grant project access below.");
        reload();
      });
    });
    root.querySelectorAll("[data-toggle-user]").forEach((button) =>
      button.addEventListener("click", () =>
        busy(button, "Saving…", async () => {
          await patch(`/admin/users/${button.dataset.toggleUser}`, { is_active: button.dataset.active !== "true" });
          announce("Account updated.");
          reload();
        }),
      ),
    );
    root.querySelectorAll("[data-role-user]").forEach((select) =>
      select.addEventListener("change", async () => {
        try {
          await patch(`/admin/users/${select.dataset.roleUser}`, { role: select.value });
          announce(`Role changed to ${roleLabel(select.value)}.`);
        } catch (error) {
          announce(error.message, "error");
        }
        reload();
      }),
    );
  },
};
