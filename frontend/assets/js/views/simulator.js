// Leaver simulator: "what if this contributor's knowledge were no longer available?"

import { get, post } from "../api.js";
import { announce, emptyState, html, mount, pct, plural } from "../dom.js";

function results(data) {
  const s = data.summary;
  return html`<div class="grid metric-grid three">
      <article class="card"><div class="metric-label">Modules affected</div><div class="metric-value">${s.modules_affected}</div></article>
      <article class="card ${s.orphaned_modules ? "alert" : ""}"><div class="metric-label">Left with nobody</div><div class="metric-value">${s.orphaned_modules}</div><div class="metric-foot">No remaining contributor has worked on these</div></article>
      <article class="card"><div class="metric-label">Left with one person</div><div class="metric-value">${s.single_holder_modules}</div></article>
    </div>
    <div class="table-scroll"><table>
      <caption class="visually-hidden">Module risk before and after</caption>
      <thead><tr><th scope="col">Module</th><th scope="col">Risk before</th><th scope="col">Risk after</th><th scope="col">Change</th><th scope="col">People needed after</th><th scope="col">Suggested handover lead</th></tr></thead>
      <tbody>${data.modules_affected.map(
        (item) => html`<tr>
          <th scope="row">${item.module}</th>
          <td>${pct(item.before.risk_score)}</td>
          <td>${item.orphaned ? html`<strong class="delta-up">Orphaned</strong>` : pct(item.after.risk_score)}</td>
          <td class="${item.risk_change > 0 ? "delta-up" : "delta-down"}">${item.risk_change > 0 ? "+" : ""}${item.risk_change} points</td>
          <td>${item.orphaned ? "nobody" : item.after.bus_factor || "—"}</td>
          <td>${item.next_holder ? html`<span class="pill">${item.next_holder}</span>` : html`<span class="metric-foot">Nobody yet: plan a handover</span>`}</td></tr>`,
      )}</tbody></table></div>
    <p class="footer-note">The handover lead is the remaining contributor with the most recent activity in that module.</p>`;
}

export const simulatorView = {
  id: "simulator",
  title: "Leaver simulator",
  subtitle: "Explore how losing one contributor’s knowledge would affect each module.",
  icon: "↗",
  needsProject: true,
  async render({ projectId, param }) {
    const people = await get(`/projects/${projectId}/contributors`);
    if (!people.length) return html`<div class="card">${emptyState("No contributor history yet.", "Import Git history for this project first.")}</div>`;
    const chosen = people.some((p) => p.code === param) ? param : people[0].code;
    return html`<div class="notice">A hypothetical scenario: it removes one contributor code’s activity from the calculation. It does not predict that anyone will leave and does not rate individuals. Each run is recorded in the audit log.</div>
      <section class="card">
        <form id="simulator-form" class="toolbar">
          <label class="field-label">Contributor code
            <select class="control" name="code" required>${people.map(
              (p) => html`<option value="${p.code}" ${p.code === chosen ? "selected" : ""}>${p.code} · leads ${p.modules_led} of ${plural(p.modules, "module")}</option>`,
            )}</select>
          </label>
          <button class="button primary" type="submit">Run scenario</button>
        </form>
        <div id="simulation-result" aria-live="polite"></div>
      </section>`;
  },
  bind(root, { projectId, param }) {
    const form = root.querySelector("#simulator-form");
    if (!form) return;
    const run = async () => {
      const button = form.querySelector("button[type=submit]");
      const target = root.querySelector("#simulation-result");
      button.disabled = true;
      try {
        const code = new FormData(form).get("code");
        const data = await post(`/projects/${projectId}/simulate-leaver`, { contributor_code: code });
        mount(target, html`<h2 class="section-title result-title">Scenario: ${code} is no longer available</h2>${results(data)}`);
      } catch (error) {
        announce(error.message, "error");
      } finally {
        button.disabled = false;
      }
    };
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      run();
    });
    if (param) run();
  },
};
