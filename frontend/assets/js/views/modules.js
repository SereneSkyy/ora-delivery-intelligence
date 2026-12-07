// Modules: heat map over time, the full table, and a drawer with each module's knowledge holders.

import { get } from "../api.js";
import { bindDrawer, barList, drawer, heatMap } from "../components.js";
import { emptyState, html, levelBadge, levelFor, pct, plural, riskBar, share, term } from "../dom.js";
import { href } from "../router.js";

const PRIORITY_HELP =
  "Knowledge risk weighted by how much work the module carries: full weight at an average share of the project's recent work or more, down to a quarter for minor modules.";

function moduleLevel(module) {
  if (module.orphaned) return levelBadge("high", "Orphaned");
  if (module.evidence === "limited") return html`<span class="risk-label">Limited data</span>`;
  return levelBadge(levelFor(module.priority));
}

function leadLoad(module) {
  if (!module.holders.length) return "—";
  const others = module.lead_modules_led - 1;
  return html`<span class="pill">${module.holders[0]}</span> does ${share(module.lead_work_share)} of all recent project work${others > 0 ? ` and leads ${plural(others, "other module")}` : ""}`;
}

function moduleDrawer(module, projectId) {
  const closeHref = href("modules", { projectId });
  const shares = Object.entries(module.shares).map(([code, value]) => ({
    label: code,
    value: value * 100,
    tone: "neutral",
  }));
  return drawer({
    title: module.name,
    subtitle: module.summary,
    closeHref,
    body: html`<dl class="facts">
        <div><dt>${term("Priority", PRIORITY_HELP)}</dt><dd>${pct(module.priority)} ${moduleLevel(module)}</dd></div>
        <div><dt>${term("Knowledge risk", "0–100: how much of the module's recent activity rests on very few people, whatever its size")}</dt><dd>${pct(module.risk_score)}</dd></div>
        <div><dt>Share of project work</dt><dd>${share(module.work_share)} <span class="metric-foot">(${module.work_level})</span></dd></div>
        <div><dt>${term("People needed", "How many of the top contributors together cover 80% of recent activity (the 'bus factor')")}</dt><dd>${module.bus_factor || "—"}</dd></div>
        <div><dt>Commits analysed</dt><dd>${module.commit_count}</dd></div>
        <div><dt>Changes in last 90 days</dt><dd>${module.recent_commits}</dd></div>
        <div><dt>Days since anyone else changed it</dt><dd>${module.days_since_other_contributor ?? "—"}</dd></div>
      </dl>
      <h3 class="section-title">The lead's wider load</h3>
      <p>${leadLoad(module)}.</p>
      <h3 class="section-title">Who holds the knowledge</h3>
      <p class="metric-foot">Share of recent, recency-weighted activity. Codes only; names are never stored.</p>
      ${shares.length ? barList(shares.slice(0, 10), { format: (v) => pct(v), max: 100 }) : emptyState("No recorded activity.")}
      ${shares.length > 10 ? html`<p class="metric-foot">${plural(shares.length - 10, "more contributor")} with smaller shares.</p>` : ""}
      <p class="drawer-actions"><a class="button soft" href="${href("simulator", { param: module.holders[0] || "", projectId })}">Simulate the lead contributor leaving</a></p>`,
  });
}

export const modulesView = {
  id: "modules",
  title: "Modules",
  subtitle: "Where project knowledge is concentrated, weighted by how much work each area carries.",
  icon: "▦",
  needsProject: true,
  async render({ projectId, param }) {
    const [modules, trend] = await Promise.all([
      get(`/projects/${projectId}/modules`),
      get(`/projects/${projectId}/modules/trend?months=12`),
    ]);
    const byName = Object.fromEntries(modules.map((m) => [m.name, m]));
    const selected = param ? modules.find((m) => m.id === param) : null;
    const sorted = modules.slice().sort((a, b) => b.priority - a.priority || b.risk_score - a.risk_score);
    return html`<div class="notice">A module is a folder of the code base. Its ${term("knowledge risk", "0–100: 65% from how few people cover the module, 35% from how concentrated their shares are")} is high when a few contributors account for most recent activity. One person owning a small, quiet module is normal, so modules are ranked by ${term("priority", PRIORITY_HELP)}: concentration that matters because the module carries real work. Click a module for details.</div>
      ${trend.modules.length
        ? html`<section class="card"><div class="section-head"><h2 class="section-title">Risk over the last 12 months</h2><span class="section-note">Highest-priority modules first</span></div>
            ${heatMap(trend, { linkFor: (name) => href("modules", { param: byName[name]?.id || "", projectId }) })}</section>`
        : ""}
      <section class="card table-card">
        <div class="table-tools">
          <label class="field-label inline">Find a module <input class="control" type="search" id="module-filter" placeholder="e.g. django/db" /></label>
          <span class="section-note">${plural(modules.length, "module")}</span>
        </div>
        <div class="table-scroll"><table>
          <caption class="visually-hidden">Modules by priority</caption>
          <thead><tr><th scope="col">Module</th><th scope="col">Priority</th><th scope="col">Knowledge risk</th><th scope="col">Share of work</th><th scope="col">People needed</th><th scope="col">Lead contributors</th><th scope="col">In plain words</th><th scope="col">Level</th></tr></thead>
          <tbody>${sorted.length
            ? sorted.map(
                (m) => html`<tr data-name="${m.name.toLowerCase()}">
                  <th scope="row"><a href="${href("modules", { param: m.id, projectId })}">${m.name}</a></th>
                  <td class="bar-cell">${riskBar(m.priority, `${m.name}: priority ${Math.round(m.priority)} of 100`)}<span class="score">${pct(m.priority)}</span></td>
                  <td>${pct(m.risk_score)}</td>
                  <td>${share(m.work_share)}</td>
                  <td>${m.bus_factor || "—"}</td>
                  <td>${m.holders.length ? m.holders.slice(0, 3).map((code) => html`<span class="pill">${code}</span> `) : "—"}</td>
                  <td class="reason-list">${m.summary}</td>
                  <td>${moduleLevel(m)}</td></tr>`,
              )
            : html`<tr><td colspan="8">${emptyState("No modules yet.", "Import a local Git repository to begin.")}</td></tr>`}
          </tbody></table></div>
      </section>
      <p class="footer-note">Activity is recency-weighted: a commit counts half as much after a year. Share of work counts each commit once per module it changes.</p>
      ${selected ? moduleDrawer(selected, projectId) : ""}`;
  },
  bind(root, { projectId, param }) {
    const filter = root.querySelector("#module-filter");
    filter?.addEventListener("input", () => {
      const text = filter.value.trim().toLowerCase();
      root.querySelectorAll("tbody tr[data-name]").forEach((row) => {
        row.hidden = Boolean(text) && !row.dataset.name.includes(text);
      });
    });
    if (param) bindDrawer(root, href("modules", { projectId }));
  },
};
