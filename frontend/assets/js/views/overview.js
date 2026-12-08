// Overview: the top risks of one project, two clicks from any detail.

import { get } from "../api.js";
import { emptyState, hint, html, levelBadge, pct, plural, riskBar, segments, share, term } from "../dom.js";
import { icon } from "../icons.js";
import { href } from "../router.js";

function tile({ label, value, foot, glyph, tone = "", extra = "" }) {
  return html`<article class="card"><div class="metric-top"><div class="metric-label">${label}</div>
      <span class="metric-icon ${tone}" aria-hidden="true">${icon(glyph)}</span></div>
    <div class="metric-value">${value}</div>${extra}<div class="metric-foot">${foot}</div></article>`;
}

function modelCard(model) {
  if (!model) {
    return html`<article class="card status-card">
      <div class="metric-label">Task scoring</div>
      <div class="status-line">${levelBadge("medium", "Rules")} Transparent rule set</div>
      <p class="metric-foot">No trained model yet.</p>
    </article>`;
  }
  const age = model.age_days === 0 ? "today" : `${plural(model.age_days, "day")} ago`;
  if (!model.in_use) {
    return html`<article class="card status-card" title="${model.decision_reason}">
      <div class="metric-label">Task scoring</div>
      <div class="status-line">${levelBadge("medium", "Rules")} Model not used</div>
      <p class="metric-foot">Trained ${age} · lost to the rules on later tasks</p>
    </article>`;
  }
  return html`<article class="card status-card">
    <div class="metric-label">Task scoring</div>
    <div class="status-line">${model.stale ? levelBadge("medium", "Retrain due") : levelBadge("low", "Current")} Trained model, ${age}</div>
    <p class="metric-foot">${plural(model.tasks_finished_since, "task")} finished since</p>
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
        <span><strong>${p.code}</strong> · ${share(p.work_share)} of work
          <small>${p.sole_expert_busy_modules
            ? `Sole expert: ${p.modules.slice(0, 2).join(", ")}${p.modules.length > 2 ? "…" : ""}`
            : `Leads ${plural(p.busy_modules_led, "busy module")}`}</small></span></a></li>`,
    )}</ul>
  </section>`;
}

export const overviewView = {
  id: "overview",
  title: "Overview",
  subtitle: "The top delivery risks in this project.",
  icon: "◫",
  needsProject: true,
  async render({ projectId }) {
    const data = await get(`/projects/${projectId}/overview`);
    const s = data.summary;
    const low = Math.max(0, s.open_tasks - s.at_risk_tasks - s.review_tasks);
    const taskMix = segments([
      { value: s.at_risk_tasks, tone: "high", label: "High risk" },
      { value: s.review_tasks, tone: "medium", label: "Review" },
      { value: low, tone: "low", label: "Low risk" },
    ]);
    const hotspotMix = segments([
      { value: s.high_risk_modules, tone: "high", label: "Hotspots" },
      { value: Math.max(0, s.module_count - s.high_risk_modules), tone: "neutral", label: "Other modules" },
    ]);
    const tiles = [
      tile({ label: "Project modules", value: s.module_count, foot: "Areas of the code", glyph: "modules" }),
      tile({ label: "Knowledge hotspots", value: s.high_risk_modules, foot: `of ${s.module_count} modules`, glyph: "flame", tone: s.high_risk_modules ? "high" : "", extra: hotspotMix }),
      tile({ label: "Open tasks", value: s.open_tasks, foot: `${s.at_risk_tasks} high · ${s.review_tasks} review · ${low} low`, glyph: "list", extra: taskMix }),
      tile({ label: "Tasks to review", value: s.at_risk_tasks, foot: `+${s.review_tasks} worth a look`, glyph: "flag", tone: s.at_risk_tasks ? "medium" : "" }),
      tile({ label: "Likely late", value: s.likely_late_tasks, foot: "Due date at risk", glyph: "calendar", tone: s.likely_late_tasks ? "high" : "" }),
    ];
    const about = data.has_demo_tasks
      ? html`<p><strong>Demonstration project.</strong> Commits, contributors and tasks are synthetic and not connected to a real tracker.</p>`
      : html`<p>Uses commit dates, contributor codes and changed file paths${data.data_label.includes("tasks") ? " plus imported task records" : ""}. Source code and developer names are never stored.</p>`;
    return html`${hint(html`${about}
        <p>Scores are team planning signals, not individual performance ratings. ${term("Knowledge risk", "0–100: how much of a module's recent activity rests on very few contributors")} is explained on the Modules page. Hover a hotspot for a one-line summary.</p>`, "About this data")}
      <div class="grid metric-grid">${tiles}</div>
      <div class="grid overview-grid">
        <section class="card" aria-labelledby="hotspots-title">
          <div class="section-head"><h2 class="section-title" id="hotspots-title">Knowledge hotspots</h2>
            <a class="link" href="${href("modules", { projectId })}">All modules →</a></div>
          ${data.top_modules.length
            ? html`<div class="risk-list">${data.top_modules.map(
                (m) => html`<a class="risk-row" href="${href("modules", { param: m.id, projectId })}" title="${m.summary}">
                  <span class="module-name">${m.name}</span>${riskBar(m.priority, `${m.name}: priority ${Math.round(m.priority)} of 100`)}
                  <span class="score">${pct(m.priority)}</span></a>`,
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
                    <span><strong>${t.key}</strong> ${t.title}<small>${t.module}</small></span></a></li>`,
                )}</ul>`
              : emptyState("No open tasks.", "Import task data to see which work may overrun.")}
          </section>
        </div>
      </div>`;
  },
};
