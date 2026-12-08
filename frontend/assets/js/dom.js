// Small DOM helpers shared by every view.
//
// `html` is a tagged template that escapes every interpolated value unless it was produced by
// `html` itself (or wrapped in `raw`). Views therefore cannot inject markup by accident.

class Raw {
  constructor(value) {
    this.value = value;
  }
  toString() {
    return this.value;
  }
}

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

export const escapeText = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ESCAPES[char]);

export const raw = (value) => new Raw(String(value));

function render(value) {
  if (value instanceof Raw) return value.value;
  if (Array.isArray(value)) return value.map(render).join("");
  if (value === null || value === undefined || value === false) return "";
  return escapeText(value);
}

export function html(strings, ...values) {
  let out = "";
  strings.forEach((part, index) => {
    out += part;
    if (index < values.length) out += render(values[index]);
  });
  return new Raw(out);
}

/** Replace an element's content with a view and apply widths set by `data-width`. */
export function mount(element, view) {
  element.innerHTML = render(view);
  applyWidths(element);
}

/** Bars carry `data-width="0..100"`; the width is set here because the CSP forbids inline styles. */
export function applyWidths(root) {
  root.querySelectorAll("[data-width]").forEach((element) => {
    const value = Math.max(0, Math.min(100, Number(element.dataset.width) || 0));
    element.style.width = `${value}%`;
  });
}

export function on(root, selector, event, handler) {
  root.querySelectorAll(selector).forEach((element) => element.addEventListener(event, handler));
}

let toastTimer;
export function announce(message, tone = "info") {
  const toast = document.querySelector("#toast");
  if (!toast) return;
  toast.textContent = message;
  toast.dataset.tone = tone;
  toast.classList.add("show");
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => toast.classList.remove("show"), 4200);
}

// ------------------------------------------------------------------ formatting
export const pct = (value) => `${Math.round(Number(value || 0))}%`;
export const hours = (value) => (value === null || value === undefined ? "—" : `${Number(value).toFixed(1).replace(/\.0$/, "")} h`);
export const dateTime = (value) => (value ? new Date(value).toLocaleString() : "—");
export const dateOnly = (value) => (value ? new Date(value).toLocaleDateString() : "—");
export const plural = (count, word, many = `${word}s`) => `${count} ${count === 1 ? word : many}`;
/** A 0..1 share as a percentage; tiny shares read "<1%" rather than a misleading "0%". */
export const share = (value) => {
  const percent = Number(value || 0) * 100;
  return percent > 0 && percent < 1 ? "<1%" : `${Math.round(percent)}%`;
};

export const ROLE_LABELS = {
  admin: "Administrator",
  project_manager: "Project manager",
  team_lead: "Team lead",
};
export const roleLabel = (role) => ROLE_LABELS[role] || role;

// ------------------------------------------------------------------ shared components
let policy = { high_level: 60, medium_level: 35 };
export function setPolicy(next) {
  policy = { ...policy, ...next };
}
export const levelFor = (score) =>
  score >= policy.high_level ? "high" : score >= policy.medium_level ? "medium" : "low";

const LEVEL_TEXT = { high: "High", medium: "Review", low: "Low" };
const LEVEL_ICON = { high: "▲", medium: "●", low: "▼" };

/** A level label always shows text and an icon, never colour alone. */
export function levelBadge(level, text = LEVEL_TEXT[level]) {
  return html`<span class="risk-label ${level}"><span aria-hidden="true">${LEVEL_ICON[level] || ""}</span> ${text}</span>`;
}

export function riskBar(score, label = "") {
  const level = levelFor(score);
  return html`<div class="bar" role="img" aria-label="${label || `Score ${Math.round(score)} of 100`}">
    <div class="bar-fill ${level}" data-width="${Math.max(2, score)}"></div>
  </div>`;
}

export function emptyState(title, text = "", action = "") {
  return html`<div class="empty-state"><div class="empty-icon" aria-hidden="true">◇</div>
    <strong>${title}</strong>${text ? html`<p>${text}</p>` : ""}${action}</div>`;
}

export function errorState(message) {
  return html`<div class="card empty-state" role="alert"><div class="empty-icon" aria-hidden="true">!</div>
    <strong>We couldn’t load this view.</strong><p>${message}</p>
    <button class="button soft" type="button" data-action="reload">Try again</button></div>`;
}

export function term(text, explanation) {
  return html`<abbr class="term" title="${explanation}" tabindex="0">${text}</abbr>`;
}

/** A collapsed "how to read this page" explanation: the detail stays one click away. */
export function hint(body, summary = "How to read this page") {
  return html`<details class="hint"><summary><span class="hint-i" aria-hidden="true">i</span>${summary}</summary>
    <div class="hint-body">${body}</div></details>`;
}

/** A thin bar split into coloured parts: [{ value, tone, label }]. */
export function segments(parts) {
  const total = parts.reduce((sum, part) => sum + Math.max(0, part.value), 0) || 1;
  return html`<div class="seg" role="img" aria-label="${parts.map((p) => `${p.label}: ${p.value}`).join(", ")}">${parts.map(
    (p) => html`<span class="seg-part ${p.tone}" data-width="${(100 * Math.max(0, p.value)) / total}" title="${p.label}: ${p.value}"></span>`,
  )}</div>`;
}
