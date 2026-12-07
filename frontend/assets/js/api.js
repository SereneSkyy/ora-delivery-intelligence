// The API client: adds the access token, refreshes it once when it expires, and turns errors
// into readable messages.
//
// Refresh tokens rotate, and re-using an old one is treated as theft (every session ends).
// So parallel requests must never refresh in parallel: one refresh runs at a time per tab
// (a shared promise) and across tabs (the Web Locks API, where available). The second tab
// waits, then sends the browser's *new* cookie.

import { state } from "./state.js";

let refreshing = null;
let onSignedOut = () => {};

export function whenSignedOut(callback) {
  onSignedOut = callback;
}

async function requestRefresh() {
  const response = await fetch("/auth/refresh", { method: "POST", credentials: "same-origin" });
  if (!response.ok) return null;
  return response.json();
}

/** Get a new access token. Concurrent callers share one request. */
export function refreshSession() {
  if (!refreshing) {
    const run = navigator.locks
      ? navigator.locks.request("ora-auth-refresh", requestRefresh)
      : requestRefresh();
    refreshing = run
      .then((session) => {
        state.token = session?.access_token || null;
        state.user = session?.user || null;
        return session;
      })
      .catch(() => null)
      .finally(() => {
        refreshing = null;
      });
  }
  return refreshing;
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

function readableDetail(payload, status) {
  const detail = payload?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) {
    // Validation errors: "field: message"
    return detail
      .map((item) => `${(item.loc || []).slice(1).join(".") || "input"}: ${item.msg}`)
      .join("; ");
  }
  return `Request failed (${status}).`;
}

export async function api(path, { method = "GET", body, retried = false } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError("The server could not be reached. Check that the app is running.", 0);
  }
  if (response.status === 401 && !retried && !path.startsWith("/auth/")) {
    const session = await refreshSession();
    if (session) return api(path, { method, body, retried: true });
    onSignedOut("Your session ended. Please sign in again.");
    throw new ApiError("Your session ended. Please sign in again.", 401);
  }
  let payload = null;
  if (response.status !== 204) {
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }
  }
  if (!response.ok) throw new ApiError(readableDetail(payload, response.status), response.status);
  return payload;
}

export const get = (path) => api(path);
export const post = (path, body) => api(path, { method: "POST", body });
export const put = (path, body) => api(path, { method: "PUT", body });
export const patch = (path, body) => api(path, { method: "PATCH", body });
