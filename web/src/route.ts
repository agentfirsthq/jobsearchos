import { useSyncExternalStore } from "react";
import type { ObjectId, OpenKind } from "./types";

export type Route = {
  object: ObjectId;
  view?: number;
  filters: Record<string, string>;
  open?: { kind: OpenKind; id: string };
  tab?: string;
};

const OBJECTS: ObjectId[] = [
  "today",
  "jobs",
  "shortlist",
  "pipeline",
  "companies",
  "people",
  "documents",
  "sources",
  "profile",
  "market",
  "agent",
  "settings",
];

const OPEN_KINDS: OpenKind[] = ["job", "application", "contact", "document", "company"];

// The item a list opens by default; any other kind takes an extra path segment.
const DEFAULT_KIND: Partial<Record<ObjectId, OpenKind>> = {
  jobs: "job",
  shortlist: "job",
  pipeline: "application",
  companies: "company",
  people: "contact",
  documents: "document",
};

function parse(url: string): Route {
  const qIndex = url.indexOf("?");
  const path = (qIndex >= 0 ? url.slice(0, qIndex) : url).replace(/^\/+|\/+$/g, "");
  const query = new URLSearchParams(qIndex >= 0 ? url.slice(qIndex + 1) : "");
  const [head = "", ...rest] = path.split("/").map(decodeURIComponent);
  const object = (OBJECTS as string[]).includes(head) ? (head as ObjectId) : "today";
  const filters: Record<string, string> = {};
  const route: Route = { object, filters };

  const view = query.get("view");
  if (view !== null && view !== "" && Number.isFinite(Number(view))) route.view = Number(view);

  for (const [key, value] of query.entries()) {
    if (key === "view" || key === "tab") continue;
    filters[key] = value;
  }

  if (rest.length === 1 && DEFAULT_KIND[object]) {
    route.open = { kind: DEFAULT_KIND[object], id: rest[0] };
  } else if (rest.length === 2 && (OPEN_KINDS as string[]).includes(rest[0])) {
    route.open = { kind: rest[0] as OpenKind, id: rest[1] };
  }

  const tab = query.get("tab");
  if (tab) route.tab = tab;

  return route;
}

function current(): string {
  return location.pathname + location.search;
}

function href(r: Partial<Route>, base?: Route): string {
  const now = base ?? parse(current());
  const object = r.object ?? now.object;
  const view = "view" in r ? r.view : now.view;
  const filters = r.filters ?? now.filters;
  const open = "open" in r ? r.open : now.open;
  const tab = "tab" in r ? r.tab : now.tab;

  const query = new URLSearchParams();
  if (view !== undefined) query.set("view", String(view));
  for (const [key, value] of Object.entries(filters)) {
    if (value === undefined || value === null) continue;
    query.set(key, value);
  }
  if (tab !== undefined) query.set("tab", tab);

  let path = object === "today" && open === undefined ? "/" : `/${object}`;
  if (open !== undefined) {
    const id = encodeURIComponent(open.id);
    path += DEFAULT_KIND[object] === open.kind ? `/${id}` : `/${open.kind}/${id}`;
  }
  const qs = query.toString();
  return `${path}${qs ? `?${qs}` : ""}`;
}

// Links from before path routing looked like #/jobs?open=job:<id>.
function legacyHash(): string | null {
  if (typeof location === "undefined" || !location.hash.startsWith("#/")) return null;
  const raw = location.hash.slice(1);
  const qIndex = raw.indexOf("?");
  const query = new URLSearchParams(qIndex >= 0 ? raw.slice(qIndex + 1) : "");
  const open = query.get("open");
  query.delete("open");
  const route = parse(`${qIndex >= 0 ? raw.slice(0, qIndex) : raw}?${query}`);
  const colon = open ? open.indexOf(":") : -1;
  if (open && colon > 0 && (OPEN_KINDS as string[]).includes(open.slice(0, colon))) {
    route.open = { kind: open.slice(0, colon) as OpenKind, id: open.slice(colon + 1) };
  }
  return href(route, route);
}

const legacy = legacyHash();
if (legacy !== null) history.replaceState(null, "", legacy);

let lastUrl: string | null = null;
let lastRoute: Route = parse(typeof location === "undefined" ? "" : current());
const listeners = new Set<() => void>();

function emit(): void {
  lastUrl = null;
  for (const listener of listeners) listener();
}

function subscribe(callback: () => void): () => void {
  listeners.add(callback);
  window.addEventListener("popstate", emit);
  return () => {
    listeners.delete(callback);
    window.removeEventListener("popstate", emit);
  };
}

function snapshot(): Route {
  const url = current();
  if (url !== lastUrl) {
    lastUrl = url;
    lastRoute = parse(url);
  }
  return lastRoute;
}

export function useRoute(): Route {
  return useSyncExternalStore(subscribe, snapshot);
}

export function go(r: Partial<Route>, opts?: { replace?: boolean }): void {
  const target = href(r);
  if (target === current()) return;
  if (opts?.replace) history.replaceState(null, "", target);
  else history.pushState(null, "", target);
  emit();
}
