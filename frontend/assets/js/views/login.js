// The sign-in card. The form is created here, with its handler attached at the same moment,
// so the browser can never submit it on its own (which would put the password in the URL).

import { post } from "../api.js";
import { html, mount } from "../dom.js";
import { icon } from "../icons.js";

export function renderLogin(root, { message = "", onSignedIn }) {
  root.className = "app-shell";
  mount(
    root,
    html`<div class="login-page">
    <aside class="login-hero" aria-hidden="true">
      <div class="brand"><div class="brand-mark">O<span>·</span></div><span>Ora Delivery Intelligence</span></div>
      <div class="hero-copy">
        <h2>Spot knowledge gaps and late work early.</h2>
        <p>Privacy-aware planning signals for software teams, with a plain-language reason behind every score.</p>
        <ul class="hero-features">
          <li><span class="hero-icon">${icon("modules")}</span><span><strong>Knowledge hotspots</strong>Modules that rest on too few people.</span></li>
          <li><span class="hero-icon">${icon("tasks")}</span><span><strong>At-risk tasks</strong>Open work likely to overrun its estimate or due date.</span></li>
          <li><span class="hero-icon">${icon("simulator")}</span><span><strong>Leaver scenarios</strong>What changes if a contributor moves on, and who can take over.</span></li>
        </ul>
      </div>
      <p class="hero-foot">Team planning signals, not individual performance ratings.</p>
    </aside>
    <div class="login-panel">
    <section class="login-card" aria-labelledby="login-title">
      <div class="brand-mark" aria-hidden="true">O<span>·</span></div>
      <p class="eyebrow">Software delivery insights</p>
      <h1 id="login-title">See delivery risks before they slow you down.</h1>
      <p class="muted">Sign in to review where project knowledge is concentrated and which work may overrun.</p>
      <form id="login-form" class="form-stack" method="post" action="/auth/login" novalidate>
        <label>Email address<input name="email" type="email" autocomplete="username" required placeholder="you@company.com" /></label>
        <label>Password<input name="password" type="password" autocomplete="current-password" required /></label>
        <button class="button primary wide" type="submit">Sign in <span aria-hidden="true">→</span></button>
        <p class="form-error" role="alert">${message}</p>
      </form>
      <div class="privacy-note"><span class="shield" aria-hidden="true">${icon("shield")}</span>
        <span>People appear only as private codes. Source code and developer names are never collected.</span></div>
    </section>
    </div>
    </div>`,
  );
  const form = root.querySelector("#login-form");
  const error = form.querySelector(".form-error");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(form);
    const button = form.querySelector("button[type=submit]");
    if (!data.get("email") || !data.get("password")) {
      error.textContent = "Enter your email address and password.";
      return;
    }
    button.disabled = true;
    error.textContent = "";
    try {
      const session = await post("/auth/login", {
        email: String(data.get("email")),
        password: String(data.get("password")),
      });
      await onSignedIn(session);
    } catch (reason) {
      error.textContent = reason.message;
      button.disabled = false;
    }
  });
  form.querySelector("input[name=email]").focus();
}
