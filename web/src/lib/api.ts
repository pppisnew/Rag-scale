import type { HashRoute, RouteTab } from "./types";

interface Envelope<T> {
  schema_version: string;
  status: string;
  code: string;
  data: T;
  warnings: string[];
  trace_id: string;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  const body = (await res.json()) as Envelope<T & { message?: string }>;
  if (!res.ok || body.status !== "ok") {
    throw new Error(body?.data?.message || `HTTP ${res.status} (${body?.code || "ERR"})`);
  }
  return body.data;
}

export function apiGet<T>(path: string): Promise<T> {
  return request<T>(path);
}

export function apiPost<T>(path: string, payload?: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
}

export function apiPut<T>(path: string, payload?: unknown): Promise<T> {
  return request<T>(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
}

export function apiDelete<T>(path: string): Promise<T> {
  return request<T>(path, { method: "DELETE" });
}

export function parseHashRoute(): HashRoute {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const [pathPart, queryPart] = raw.split("?");
  const params = new URLSearchParams(queryPart || "");
  const segs = pathPart.split("/").filter(Boolean);
  let tab: RouteTab = "overview";
  let runId = params.get("run") || undefined;

  if (segs[0] === "runs" && segs[2] === "badcases") {
    tab = "badcases";
    runId = segs[1];
  } else if (segs[0] === "analysis") {
    tab = "analysis";
  } else if (segs[0] === "compare") {
    tab = "compare";
  } else if (segs[0] === "badcases") {
    tab = "badcases";
  } else if (segs[0] === "runs") {
    tab = "runs";
  } else if (segs[0] === "docs") {
    tab = "docs";
  }

  const budgetVal = params.get("budget");
  const sectionParam = params.get("section");
  return {
    tab,
    runId,
    qid: params.get("qid") || undefined,
    budget: budgetVal ? Number(budgetVal) : undefined,
    a: params.get("a") || undefined,
    b: params.get("b") || undefined,
    docSection: tab === "docs" && sectionParam === "qa" ? "qa" : undefined,
  };
}

export function buildHash(route: HashRoute): string {
  const p = new URLSearchParams();
  if (route.tab === "badcases" && route.runId) {
    if (route.budget) p.set("budget", String(route.budget));
    if (route.qid) p.set("qid", route.qid);
    const q = p.toString();
    return `#/runs/${encodeURIComponent(route.runId)}/badcases${q ? `?${q}` : ""}`;
  }
  if (route.tab === "compare") {
    if (route.a) p.set("a", route.a);
    if (route.b) p.set("b", route.b);
    if (route.budget) p.set("budget", String(route.budget));
    const q = p.toString();
    return `#/compare${q ? `?${q}` : ""}`;
  }
  if (route.tab === "docs") {
    if (route.runId) p.set("run", route.runId);
    if (route.docSection === "qa") p.set("section", "qa");
    const q = p.toString();
    return `#/docs${q ? `?${q}` : ""}`;
  }
  if (route.runId) p.set("run", route.runId);
  const q = p.toString();
  return `#/${route.tab}${q ? `?${q}` : ""}`;
}
