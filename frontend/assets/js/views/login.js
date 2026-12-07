// The sign-in card. The form is created here, with its handler attached at the same moment,
// so the browser can never submit it on its own (which would put the password in the URL).

import { post } from "../api.js";
import { html, mount } from "../dom.js";

export function renderLogin(root, { message = "", onSignedIn }) {
  root.className = "app-shell";
  mount(
    root,
    html`<section class="login-card" aria-labelledby="login-title">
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
      <div class="privacy-note"><span class="shield" aria-hidden="true">◇</span>
        <span>People appear only as private codes. Source code and developer names are never collected.</span></div>
    </section>`,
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
