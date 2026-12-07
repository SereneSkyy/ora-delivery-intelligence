// Model evaluation: model vs rules vs baseline on the same held-out tasks, plus the model card.

import { get } from "../api.js";
import { barList, confusion } from "../components.js";
import { dateOnly, dateTime, html, pct, term } from "../dom.js";

const MEASURES = [
  ["precision", "Precision", "Of the tasks flagged, the share that really overran."],
  ["recall", "Recall", "Of the tasks that overran, the share that was flagged."],
  ["f1", "F1 score", "Balance of precision and recall."],
  ["roc_auc", "ROC-AUC", "How well the score ranks overruns above on-time tasks (0.5 = guessing)."],
  ["brier", "Brier score", "Error of the probabilities themselves (lower is better)."],
  ["effort_mae_hours", "Effort error", "Average gap between predicted and logged hours (lower is better)."],
];

function format(metric, value) {
  if (value === null || value === undefined) return "—";
  if (metric === "effort_mae_hours") return `${value} h`;
  if (metric === "roc_auc" || metric === "brier") return Number(value).toFixed(3);
  return pct(value * 100);
}

function comparisonTable(data) {
  const columns = [
    ["model", data.trained ? "Trained model" : "Rule score"],
    ...(data.rules ? [["rules", "Rule score"]] : []),
    ["baseline", "Simple baseline"],
  ];
  return html`<div class="table-scroll"><table>
    <caption class="visually-hidden">Evaluation measures</caption>
    <thead><tr><th scope="col">Measure</th>${columns.map(([, label]) => html`<th scope="col">${label}</th>`)}</tr></thead>
    <tbody>${MEASURES.map(
      ([key, label, help]) => html`<tr><th scope="row">${term(label, help)}</th>
        ${columns.map(([block]) => html`<td>${format(key, data[block]?.[key])}</td>`)}</tr>`,
    )}</tbody></table></div>`;
}

function modelCard(card, data) {
  if (!card) return "";
  return html`<section class="card"><div class="section-head"><h2 class="section-title">Model card</h2><span class="section-note">Trained ${dateTime(data.trained_at)}</span></div>
    <dl class="facts">
      <div><dt>Algorithm</dt><dd>${card.algorithm}</dd></div>
      <div><dt>Data</dt><dd>${card.data_source}</dd></div>
      <div><dt>Training window</dt><dd>${dateOnly(card.training_window.from)} – ${dateOnly(card.training_window.to)}</dd></div>
      <div><dt>Test window</dt><dd>${dateOnly(card.test_window.from)} – ${dateOnly(card.test_window.to)}</dd></div>
      <div><dt>Examples</dt><dd>${data.training_count} training · ${data.sample_count} held out · ${data.purged_count} purged</dd></div>
      <div><dt>Inputs</dt><dd>${card.features.join(", ")}</dd></div>
    </dl>
    <p class="notice">${card.limitations}</p></section>`;
}

export const evaluationView = {
  id: "evaluation",
  title: "Model evaluation",
  subtitle: "How well the scores would have predicted later outcomes, compared with simple alternatives.",
  icon: "⌁",
  needsProject: true,
  async render({ projectId }) {
    const data = await get(`/models/evaluation?project_id=${projectId}`);
    const intro = data.trained
      ? "Earlier completed tasks trained the model; later tasks were held back and scored as if they were new."
      : "No model has been trained yet, so the transparent rule score is measured on completed tasks. An administrator can train a model from Administration.";
    const rolling = data.rolling_origin;
    const decision = data.decision
      ? html`<div class="notice ${data.decision.use_model ? "" : "warn"}" role="status"><strong>${data.decision.use_model ? "The model is in use." : "The model is not used for scoring."}</strong> ${data.decision.reason}</div>`
      : "";
    return html`<div class="notice"><strong>${data.trained ? "Gradient boosting with SHAP explanations." : "Rule-based score."}</strong> ${intro} An overrun means logged hours exceeded the estimate.</div>
      ${decision}
      <div class="grid two-col">
        <section class="card"><div class="section-head"><h2 class="section-title">Score comparison</h2><span class="badge">${data.sample_count} held-out tasks</span></div>
          ${comparisonTable(data)}
          <p class="metric-foot">Precision, recall and F1 count a task as flagged at 50% or more. Hover a measure for its meaning.</p>
          ${rolling
            ? html`<p class="notice">Repeated over ${rolling.folds.length} later time windows, ROC-AUC was ${rolling.model_roc_auc.mean} ± ${rolling.model_roc_auc.sd} for the model and ${rolling.baseline_roc_auc.mean} ± ${rolling.baseline_roc_auc.sd} for the baseline.</p>`
            : ""}
        </section>
        <section class="card"><div class="section-head"><h2 class="section-title">What drives the model</h2><span class="section-note">Mean SHAP impact</span></div>
          ${data.feature_importance?.length
            ? barList(data.feature_importance.map((f) => ({ label: f.label, value: f.importance })), { format: (v) => v.toFixed(3) })
            : html`<p class="muted">Available after training.</p>`}
        </section>
      </div>
      ${data.trained
        ? html`<section class="card"><div class="section-head"><h2 class="section-title">Hits and misses on held-out tasks</h2></div>
            <div class="grid three-col">
              ${confusion(data.model?.confusion, "Trained model")}
              ${confusion(data.rules?.confusion, "Rule score")}
              ${confusion(data.baseline?.confusion, "Simple baseline")}
            </div></section>`
        : ""}
      ${modelCard(data.model_card, data)}
      <p class="footer-note">${data.note}</p>`;
  },
};
