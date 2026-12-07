// At-risk tasks: the list, and a drawer explaining one task's score.

import { get } from "../api.js";
import { barList, bindDrawer, drawer } from "../components.js";
import { dateOnly, dateTime, emptyState, hours, html, levelBadge, pct, plural, share, term } from "../dom.js";
import { href } from "../router.js";

let showAll = false;

const SCHEDULE_LEVEL = { "likely late": "high", overdue: "high", tight: "medium", "on track": "low" };
const SCHEDULE_TEXT = { "likely late": "Likely late", overdue: "Overdue", tight: "Tight", "on track": "On track" };
const CAPACITY_HELP =
  "Working days (Mon–Fri) to the due date × productive hours per person per day, set by an administrator. Assumes one person working on the task.";

function scheduleBadge(schedule) {
  if (!schedule) return "—";
  const level = SCHEDULE_LEVEL[schedule.status];
  if (!level) return html`<span class="risk-label">${schedule.status === "unknown" ? "No estimate" : "No due date"}</span>`;
  return levelBadge(level, SCHEDULE_TEXT[schedule.status]);
}

function scheduleSection(task) {
  const s = task.schedule;
  if (!s) return "";
  return html`<h3 class="section-title">Work left and the calendar</h3>
    <div class="status-line">${scheduleBadge(s)}</div>
    <p>${s.advice}</p>
    ${s.warnings.length ? html`<ul class="reasons">${s.warnings.map((w) => html`<li>${w}</li>`)}</ul>` : ""}
    <dl class="facts">
      <div><dt>Work left</dt><dd>${hours(s.remaining_hours)} <span class="metric-foot">(${s.remaining_basis})</span></dd></div>
      <div><dt>Due</dt><dd>${s.due_at ? dateOnly(s.due_at) : "No due date"}</dd></div>
      <div><dt>${term("Time available", CAPACITY_HELP)}</dt><dd>${s.hours_available === null ? "—" : html`${hours(s.hours_available)} <span class="metric-foot">(${plural(s.working_days_left, "working day")} × ${s.capacity_hours_per_day} h)</span>`}</dd></div>
      <div><dt>Estimate used</dt><dd>${s.budget_used_pct === null ? "—" : `${s.budget_used_pct}%`}</dd></div>
      ${s.extra_people ? html`<div><dt>Extra help needed</dt><dd>About ${plural(s.extra_people, "person", "people")}, before learning time</dd></div>` : ""}
    </dl>
    ${s.experts.length
      ? html`<p class="metric-foot">People who already know ${task.module}: ${s.experts.map((e) => html`<span class="pill">${e.code}</span> ${share(e.share)} `)}${s.ramp_up === "high" ? " — only one real expert, so a helper needs ramp-up time." : ""}</p>`
      : ""}`;
}

function sourceBadge(task) {
  return task.source === "model"
    ? html`<span class="pill" title="Gradient-boosting model with SHAP explanations">Model</span>`
    : html`<span class="pill" title="Transparent rule set used before a model is trained">Rules</span>`;
}

function taskDrawer(task, projectId) {
  const comparison = [
    { label: task.source === "model" ? "This score (model)" : "This score (rules)", value: task.probability, tone: task.risk_level },
    { label: "Simple baseline", value: task.baseline_probability, tone: "neutral" },
  ];
  return drawer({
    title: `${task.key} · ${task.title}`,
    subtitle: `${task.module} · ${task.task_type} · ${task.status === "done" ? "completed" : "open"}`,
    closeHref: href("tasks", { projectId }),
    body: html`
      <div class="status-line">${levelBadge(task.risk_level, `${pct(task.probability)} chance of overrunning`)} ${sourceBadge(task)}</div>
      ${scheduleSection(task)}
      <h3 class="section-title">Compared with the baseline</h3>
      ${barList(comparison, { format: pct, max: 100 })}
      <p class="metric-foot">The baseline assumes large estimates overrun more often; it ignores knowledge risk.</p>
      <h3 class="section-title">Why it was flagged</h3>
      <ul class="reasons">${task.reasons.map((reason) => html`<li>${reason}</li>`)}</ul>
      <dl class="facts">
        <div><dt>Estimate</dt><dd>${hours(task.estimate_hours)}</dd></div>
        <div><dt>Logged so far</dt><dd>${hours(task.logged_hours)}</dd></div>
        <div><dt>Predicted effort</dt><dd>${task.predicted_effort_hours === null ? "Available after model training" : hours(task.predicted_effort_hours)}</dd></div>
        <div><dt>Scored</dt><dd>${task.scored_at ? dateTime(task.scored_at) : "Just now"}</dd></div>
      </dl>
      ${task.is_demo ? html`<p class="notice">Synthetic demonstration task.</p>` : ""}
      <p class="metric-foot">A planning prompt for the team, not a verdict. Apply your own context.</p>`,
  });
}

export const tasksView = {
  id: "tasks",
  title: "At-risk tasks",
  subtitle: "Open work that may take longer than estimated or miss its due date, with the reasons.",
  icon: "◷",
  needsProject: true,
  async render({ projectId, param }) {
    const [tasks, selected] = await Promise.all([
      get(`/projects/${projectId}/tasks/at-risk${showAll ? "?include_low=true" : ""}`),
      param ? get(`/projects/${projectId}/tasks/${param}`) : Promise.resolve(null),
    ]);
    return html`<div class="notice">Scores combine estimate size, task type and the knowledge risk of the task’s module. Tasks that are likely to miss their due date are listed too, whatever their risk score. Click a task to see why it was flagged, how much work is left, and who could help.</div>
      <section class="card table-card">
        <div class="table-tools">
          <label class="check"><input type="checkbox" id="show-all" ${showAll ? "checked" : ""} /> Include low-risk open tasks</label>
          <span class="section-note">${plural(tasks.length, "task")}</span>
        </div>
        <div class="table-scroll"><table>
          <caption class="visually-hidden">Open tasks by overrun risk</caption>
          <thead><tr><th scope="col">Task</th><th scope="col">Module</th><th scope="col">Overrun risk</th><th scope="col">Estimate</th><th scope="col">Predicted effort</th><th scope="col">Work left</th><th scope="col">Due</th><th scope="col">Schedule</th><th scope="col">Main reason</th></tr></thead>
          <tbody>${tasks.length
            ? tasks.map(
                (t) => html`<tr>
                  <th scope="row"><a href="${href("tasks", { param: t.id, projectId })}">${t.key} · ${t.title}</a>${t.is_demo ? html`<div class="metric-foot">Synthetic demo task</div>` : ""}</th>
                  <td>${t.module}</td>
                  <td>${levelBadge(t.risk_level, pct(t.probability))} ${sourceBadge(t)}<div class="metric-foot">Baseline ${pct(t.baseline_probability)}</div></td>
                  <td>${hours(t.estimate_hours)}</td>
                  <td>${t.predicted_effort_hours === null ? "—" : hours(t.predicted_effort_hours)}</td>
                  <td>${hours(t.schedule?.remaining_hours)}</td>
                  <td>${t.due_at ? dateOnly(t.due_at) : "—"}</td>
                  <td>${scheduleBadge(t.schedule)}</td>
                  <td class="reason-list">${t.reasons[0] || ""}</td></tr>`,
              )
            : html`<tr><td colspan="9">${emptyState("No open tasks need review.", showAll ? "There are no open tasks." : "Tick “Include low-risk open tasks” to see everything.")}</td></tr>`}
          </tbody></table></div>
      </section>
      ${selected ? taskDrawer(selected, projectId) : ""}`;
  },
  bind(root, { projectId, param, reload }) {
    root.querySelector("#show-all")?.addEventListener("change", (event) => {
      showAll = event.target.checked;
      reload();
    });
    if (param) bindDrawer(root, href("tasks", { projectId }));
  },
};
