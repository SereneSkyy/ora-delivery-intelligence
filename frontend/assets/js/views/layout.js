// The signed-in frame: sidebar navigation, project picker, data-source badge and sign-out.

import { html, roleLabel } from "../dom.js";
import { icon } from "../icons.js";
import { href } from "../router.js";
import { currentProject, isAdmin, state } from "../state.js";

export function initials(name = "") {
  return (
    name
      .split(/\s+/)
      .filter(Boolean)
      .map((part) => part[0])
      .join("")
      .slice(0, 2)
      .toUpperCase() || "U"
  );
}

function sourceBadge(project) {
  if (!project) return "";
  return project.source_type === "demo"
    ? html`<span class="badge demo" title="Synthetic data generated for the demonstration"><span class="dot" aria-hidden="true"></span>Demo data</span>`
    : html`<span class="badge" title="Imported from Git history metadata"><span class="dot" aria-hidden="true"></span>Git metadata</span>`;
}

export function layout(pages, route) {
  const visible = pages.filter((page) => !page.adminOnly || isAdmin());
  const active = visible.find((page) => page.id === route.page) || visible[0];
  const project = currentProject();
  return html`
    <a class="skip-link" href="#page-content">Skip to content</a>
    <aside class="sidebar">
      <div class="brand"><div class="brand-mark" aria-hidden="true">O<span>·</span></div><span>Ora Delivery Intelligence<small>Delivery risk insights</small></span></div>
      <p class="sidebar-label">Workspace</p>
      <nav class="nav-list" aria-label="Main navigation">
        ${visible.map(
          (page) => html`<a class="nav-button ${page.id === active.id ? "active" : ""}"
              ${page.id === active.id ? html`aria-current="page"` : ""}
              href="${href(page.id, { projectId: state.projectId })}">
              <span class="nav-icon" aria-hidden="true">${icon(page.id) || page.icon}</span><span>${page.title}</span></a>`,
        )}
      </nav>
      <div class="sidebar-bottom">
        <div class="user-card">
          <div class="avatar" aria-hidden="true">${initials(state.user?.full_name)}</div>
          <div class="user-info">
            <div class="user-name">${state.user?.full_name}</div>
            <div class="user-role">${roleLabel(state.user?.role)}</div>
          </div>
        </div>
        <button class="button signout" type="button" data-action="logout">${icon("logout")}Sign out</button>
        <p class="version">v${state.meta?.version || ""}</p>
      </div>
    </aside>
    <section class="main-content">
      <header class="topbar">
        <div>
          <h1 class="page-title">${active.title}</h1>
          <p class="page-subtitle">${active.subtitle}</p>
        </div>
        <div class="top-actions">
          ${state.projects.length
            ? html`<label class="visually-hidden" for="project-select">Project</label>
                <select class="control select-project" id="project-select">
                  ${state.projects.map(
                    (item) => html`<option value="${item.id}" ${item.id === state.projectId ? "selected" : ""}>${item.name}</option>`,
                  )}
                </select>`
            : ""}
          ${sourceBadge(project)}
        </div>
      </header>
      <div id="page-content" tabindex="-1"><div class="skeleton" aria-hidden="true"></div></div>
    </section>`;
}
