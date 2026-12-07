// Charts and the detail drawer. Plain HTML and CSS: no chart library, no inline styles.

import { html, levelFor } from "./dom.js";

/** Module × month heat map. Each cell is coloured by a 10-point bucket and labelled for
 *  screen readers; empty months (no history yet) are hatched. */
export function heatMap(trend, { linkFor } = {}) {
  if (!trend.modules.length) return "";
  const monthLabel = (period) => {
    const [year, month] = period.split("-").map(Number);
    return new Date(Date.UTC(year, month - 1, 1)).toLocaleString(undefined, { month: "short", year: "2-digit", timeZone: "UTC" });
  };
  return html`<div class="heatmap" role="table" aria-label="Module knowledge risk by month">
    <div class="heat-row heat-head" role="row">
      <span role="columnheader" class="heat-module">Module</span>
      ${trend.periods.map((period) => html`<span role="columnheader" class="heat-month">${monthLabel(period)}</span>`)}
    </div>
    ${trend.modules.map(
      (row) => html`<div class="heat-row" role="row">
        <span role="rowheader" class="heat-module">${linkFor ? html`<a href="${linkFor(row.module)}">${row.module}</a>` : row.module}</span>
        ${row.scores.map((score, index) =>
          score === null
            ? html`<span role="cell" class="heat-cell heat-none" title="${trend.periods[index]}: no history yet"><span class="visually-hidden">no data</span></span>`
            : html`<span role="cell" class="heat-cell heat-${Math.min(9, Math.floor(score / 10))} ${levelFor(score)}"
                title="${trend.periods[index]}: risk ${Math.round(score)}/100"><span class="visually-hidden">${Math.round(score)}</span></span>`,
        )}
      </div>`,
    )}
    <div class="heat-legend" aria-hidden="true">
      <span>Shared knowledge</span>
      ${[0, 2, 4, 6, 8, 9].map((bucket) => html`<span class="heat-cell heat-${bucket}"></span>`)}
      <span>Concentrated</span>
    </div>
    ${trend.hidden_modules ? html`<p class="metric-foot">${trend.hidden_modules} lower-risk module(s) not shown.</p>` : ""}
  </div>`;
}

/** Horizontal bars for a list of {label, value} with a shared maximum. */
export function barList(items, { format = (value) => value, max } = {}) {
  const top = max ?? Math.max(...items.map((item) => item.value), 0.0001);
  return html`<div class="bar-list">${items.map(
    (item) => html`<div class="bar-list-row">
      <span class="bar-list-label">${item.label}</span>
      <div class="bar"><div class="bar-fill ${item.tone || "neutral"}" data-width="${(100 * item.value) / top}"></div></div>
      <span class="score">${format(item.value)}</span>
    </div>`,
  )}</div>`;
}

/** A 2×2 confusion matrix with plain-language labels. */
export function confusion(matrix, title) {
  if (!matrix) return "";
  const cell = (count, label, tone) => html`<div class="cm-cell ${tone}"><strong>${count}</strong><span>${label}</span></div>`;
  return html`<figure class="confusion">
    <figcaption>${title}</figcaption>
    <div class="cm-grid">
      ${cell(matrix.tp, "Flagged, did overrun", "good")}
      ${cell(matrix.fp, "Flagged, was on time", "warn")}
      ${cell(matrix.fn, "Missed overrun", "warn")}
      ${cell(matrix.tn, "Not flagged, on time", "good")}
    </div>
  </figure>`;
}

/** A side panel for details. Closing it returns to `closeHref`. */
export function drawer({ title, subtitle = "", body, closeHref }) {
  return html`<div class="drawer-backdrop" data-close-drawer></div>
    <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title">
      <header class="drawer-head">
        <div><h2 id="drawer-title">${title}</h2>${subtitle ? html`<p class="page-subtitle">${subtitle}</p>` : ""}</div>
        <a class="button" href="${closeHref}" data-close-drawer aria-label="Close details">Close ✕</a>
      </header>
      <div class="drawer-body">${body}</div>
    </aside>`;
}

/** Focus the drawer and let Escape or the backdrop close it. */
export function bindDrawer(root, closeHref) {
  const panel = root.querySelector(".drawer");
  if (!panel) return;
  panel.querySelector("a, button")?.focus();
  const close = () => {
    window.location.hash = closeHref;
  };
  root.querySelector(".drawer-backdrop")?.addEventListener("click", close);
  const onKey = (event) => {
    if (event.key === "Escape") {
      document.removeEventListener("keydown", onKey);
      close();
    }
  };
  document.addEventListener("keydown", onKey);
  window.addEventListener("hashchange", () => document.removeEventListener("keydown", onKey), { once: true });
}
