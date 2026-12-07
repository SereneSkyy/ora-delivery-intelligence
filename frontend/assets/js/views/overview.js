// Overview: the top risks of one project, two clicks from any detail.

import { get } from "../api.js";
import { emptyState, html, levelBadge, pct, plural, riskBar, share, term } from "../dom.js";
import { href } from "../router.js";

function modelCard(model) {
  if (!model) {
    return html`<article class="card status-card">
      <div class="metric-label">Task scoring</div>
      <div class="status-line">${levelBadge("medium", "Rules")} Transparent rule set</div>
      <p class="metric-foot">No model has been trained for this project yet. An administrator can train one when enough completed tasks exist.</p>
    </article>`;
  }
  const age = model.age_days === 0 ? "today" : `${plural(model.age_days, "day")} ago`;
  if (!model.in_use) {
    return html`<article class="card status-card">
      <div class="metric-label">Task scoring</div>
      <div class="status-line">${levelBadge("medium", "Rules")} Model trained ${age}, not used</div>
      <p class="metric-foot">${model.decision_reason} Retrain when more tasks have finished (${plural(model.tasks_finished_since, "task")} since training).</p>
    </article>`;
  }
  return html`<article class="card status-card">
    <div class="metric-label">Task scoring</div>
    <div class="status-line">${model.stale ? levelBadge("medium", "Retrain due") : levelBadge("low", "Current")} Trained model, ${age}</div>
    <p class="metric-foot">${plural(model.tasks_finished_since, "task")} finished since training.
      ${model.stale ? "Retrain so the model learns from recent outcomes." : ""}</p>
  </article>`;
}

function keyPeople(people, projectId) {
  if (!people.length) return "";
  return html`<section class="card" aria-labelledby="people-title">
    <div class="section-head"><h2 class="section-title" id="people-title">${term("Key-person load", "How much of the project depends on one contributor code: their share of recent work and the busy modules where nobody else is a real expert. A planning signal for spreading knowledge, not a performance rating.")}</h2>
      <a class="link" href="${href("simulator", { projectId })}">Scenarios →</a></div>
    <ul class="task-mini">${people.map(
      (p) => html`<li><a href="${href("simulator", { param: p.code, projectId })}">
        <span>${p.key_person ? levelBadge("high", "Key") : levelBadge("low", share(p.work_share))}</span>
        <span><strong>${p.code}</strong> does ${share(p.work_share)} of recent work
          <small>${p.sole_expert_busy_modules
            ? `Only expert for ${plural(p.sole_expert_busy_modules, "busy module")}: ${p.modules.slice(0, 3).join(", ")}${p.modules.length > 3 ? "…" : ""}`
            : `Leads ${plural(p.busy_modules_led, "busy module")}, with others who know them`}</small></span></a></li>`,
    )}</ul>
  </section>`;
}

export const overviewView = {
  id: "overview",
  title: "Overview",
  subtitle: "The top delivery risks in this project, in plain language.",
  icon: "◫",
  needsProject: true,
  async render({ projectId }) {
    const data = await get(`/projects/${projectId}/overview`);
    const s = data.summary;
    const cards = [
      ["Project modules", s.module_count, "Areas of the code with recorded activity"],
      ["Knowledge hotspots", s.high_risk_modules, "Busy modules that depend on very few people"],
      ["Open tasks", s.open_tasks, "Work still in progress"],
      ["Tasks to review", s.at_risk_tasks, `${s.review_tasks} more worth a look`],
      ["Likely late", s.likely_late_tasks, "Open tasks with more work left than time before the due date"],
    ];
    const notice = data.has_demo_tasks
      ? html`<div class="notice"><strong>Demonstration project.</strong> Commits, contributors and tasks are synthetic and not connected to a real tracker.</div>`
      : html`<div class="notice">Uses commit dates, contributor codes and changed file paths${data.data_label.includes("tasks") ? " plus imported task records" : ""}. Source code and developer names are never stored.</div>`;
    return html`${notice}
      <div class="grid metric-grid">
        ${cards.map(([label, value, note]) => html`<article class="card"><div class="metric-label">${label}</div><div class="metric-value">${value}</div><div class="metric-foot">${note}</div></article>`)}
      </div>
      <div class="grid overview-grid">
        <section class="card" aria-labelledby="hotspots-title">
          <div class="section-head"><h2 class="section-title" id="hotspots-title">Knowledge hotspots</h2>
            <a class="link" href="${href("modules", { projectId })}">All modules →</a></div>
          ${data.top_modules.length
            ? html`<div class="risk-list">${data.top_modules.map(
                (m) => html`<a class="risk-row" href="${href("modules", { param: m.id, projectId })}">
                  <span class="module-name">${m.name}</span>${riskBar(m.priority, `${m.name}: priority ${Math.round(m.priority)} of 100`)}
                  <span class="score">${pct(m.priority)}</span>
                  <span class="row-note">${m.summary}</span></a>`,
              )}</div>`
            : emptyState("No module history yet.", "Import Git history to see where knowledge is concentrated.")}
        </section>
        <div class="stack">
          ${keyPeople(data.key_people, projectId)}
          ${modelCard(data.model)}
          <section class="card" aria-labelledby="tasks-title">
            <div class="section-head"><h2 class="section-title" id="tasks-title">Highest-risk open work</h2>
              <a class="link" href="${href("tasks", { projectId })}">All tasks →</a></div>
            ${data.top_tasks.length
              ? html`<ul class="task-mini">${data.top_tasks.map(
                  (t) => html`<li><a href="${href("tasks", { param: t.id, projectId })}">
                    <span>${levelBadge(t.risk_level, pct(t.probability))}</span>
                    <span><strong>${t.key}</strong> ${t.title}<small>${t.module} · ${t.source === "model" ? "model score" : "rule score"}</small></span></a></li>`,
                )}</ul>`
              : emptyState("No open tasks.", "Import task data to see which work may overrun.")}
          </section>
        </div>
      </div>
      <p class="footer-note">Scores are team planning signals, not individual performance ratings. ${term("Knowledge risk", "0–100: how much of a module's recent activity rests on very few contributors")} is explained on the Modules page.</p>`;
  },
};
