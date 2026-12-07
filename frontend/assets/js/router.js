// Hash routes, so every view (and every open task or module) has a link that survives a reload:
//   #/<page>[/<item id>]?p=<project id>

export function parseRoute(hash = window.location.hash) {
  const [path = "", query = ""] = hash.replace(/^#\/?/, "").split("?");
  const [page = "", param = ""] = path.split("/");
  return {
    page: page || "overview",
    param: decodeURIComponent(param || ""),
    projectId: new URLSearchParams(query).get("p") || "",
  };
}

export function href(page, { param = "", projectId = "" } = {}) {
  const path = param ? `${page}/${encodeURIComponent(param)}` : page;
  return `#/${path}${projectId ? `?p=${encodeURIComponent(projectId)}` : ""}`;
}

export function go(page, options = {}) {
  const next = href(page, options);
  if (window.location.hash === next) window.dispatchEvent(new HashChangeEvent("hashchange"));
  else window.location.hash = next;
}
