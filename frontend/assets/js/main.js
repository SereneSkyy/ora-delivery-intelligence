// Entry point: restore the session, then render the page named in the URL.

import { api, get, refreshSession, whenSignedOut } from "./api.js";
import { announce, errorState, html, mount, setPolicy } from "./dom.js";
import { go, parseRoute } from "./router.js";
import { state } from "./state.js";
import { adminView } from "./views/admin.js";
import { evaluationView } from "./views/evaluation.js";
import { layout } from "./views/layout.js";
import { renderLogin } from "./views/login.js";
import { modulesView } from "./views/modules.js";
import { overviewView } from "./views/overview.js";
import { simulatorView } from "./views/simulator.js";
import { tasksView } from "./views/tasks.js";

const PAGES = [overviewView, modulesView, tasksView, simulatorView, evaluationView, adminView];
const app = document.querySelector("#app");
let renderToken = 0;
let lastPage = "";

function pageFor(route) {
  const allowed = PAGES.filter((page) => !page.adminOnly || state.user?.role === "admin");
  return allowed.find((page) => page.id === route.page) || allowed[0];
}

async function loadProjects() {
  state.projects = await get("/projects");
}

async function renderRoute() {
  if (!state.token) return;
  const route = parseRoute();
  const page = pageFor(route);
  const known = state.projects.some((item) => item.id === route.projectId);
  const projectId = known ? route.projectId : state.projects[0]?.id || "";
  if (page.id !== route.page || projectId !== route.projectId) {
    // Normalise the address (unknown page or project) without adding a history entry.
    window.history.replaceState(null, "", `#/${page.id}${route.param && page.id === route.page ? `/${encodeURIComponent(route.param)}` : ""}${projectId ? `?p=${projectId}` : ""}`);
  }
  state.projectId = projectId;
  const context = {
    projectId,
    param: page.id === route.page ? route.param : "",
    reload: () => renderRoute(),
    openProject: async (id, target = "overview") => {
      await loadProjects();
      go(target, { projectId: id });
    },
  };

  // Opening or closing a drawer keeps the reader's place on the page.
  const samePage = lastPage === `${page.id}:${projectId}`;
  const scroll = samePage ? window.scrollY : 0;
  lastPage = `${page.id}:${projectId}`;
  app.className = "workspace";
  mount(app, layout(PAGES, { ...route, page: page.id }));
  bindFrame();
  const area = app.querySelector("#page-content");
  const token = ++renderToken;
  document.title = `${page.title} · Ora Delivery Intelligence`;
  try {
    if (page.needsProject && !projectId) {
      mount(area, html`<div class="card empty-state"><div class="empty-icon" aria-hidden="true">◇</div>
        <strong>No project is available to you yet.</strong>
        <p>${state.user?.role === "admin" ? "Create a demonstration project or import Git history in Administration." : "Ask an administrator to give you access to a project."}</p></div>`);
      return;
    }
    const view = await page.render(context);
    if (token !== renderToken) return; // a newer navigation already replaced this one
    mount(area, view);
    page.bind?.(area, context);
    window.scrollTo(0, scroll);
  } catch (error) {
    if (token !== renderToken || error.status === 401) return;
    mount(area, errorState(error.message));
    area.querySelector("[data-action=reload]")?.addEventListener("click", () => renderRoute());
  }
}

function bindFrame() {
  app.querySelector("[data-action=logout]")?.addEventListener("click", signOut);
  app.querySelector("#project-select")?.addEventListener("change", (event) => {
    go(parseRoute().page, { projectId: event.target.value });
  });
}

async function startWorkspace(session) {
  state.token = session.access_token;
  state.user = session.user;
  await loadProjects();
  await renderRoute();
}

function showLogin(message = "") {
  state.token = null;
  state.user = null;
  state.projects = [];
  renderLogin(app, { message, onSignedIn: startWorkspace });
}

async function signOut() {
  try {
    await api("/auth/logout", { method: "POST" });
  } catch {
    // Clear the local session even if the server cannot be reached.
  }
  showLogin();
  announce("Signed out.");
}

async function boot() {
  whenSignedOut((message) => showLogin(message));
  window.addEventListener("hashchange", () => renderRoute());
  try {
    state.meta = await get("/meta");
    setPolicy(state.meta.risk_policy);
  } catch {
    state.meta = null; // the defaults in dom.js match the server's policy
  }
  const session = await refreshSession();
  if (session) await startWorkspace(session);
  else showLogin();
}

boot();
