// The little state the dashboard keeps in memory. The access token lives only here (never in
// localStorage), so a page reload asks the server for a fresh one using the HttpOnly cookie.

export const state = {
  token: null,
  user: null,
  meta: null,
  projects: [],
  projectId: "",
};

export const isAdmin = () => state.user?.role === "admin";
export const currentProject = () => state.projects.find((item) => item.id === state.projectId);
