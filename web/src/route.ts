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
];

const OPEN_KINDS: OpenKind[] = ["job", "application", "contact", "document", "company"];

function parse(hash: string): Route {
  const raw = hash.replace(/^#/, "").replace(/^\//, "");
  if (!raw) return { object: "today", filters: {} };
  const qIndex = raw.indexOf("?");
  const path = qIndex >= 0 ? raw.slice(0, qIndex) : raw;
  const query = new URLSearchParams(qIndex >= 0 ? raw.slice(qIndex + 1) : "");
  const object = (OBJECTS as string[]).includes(path) ? (path as ObjectId) : "today";
  const filters: Record<string, string> = {};
  const route: Route = { object, filters };

  const view = query.get("view");
  if (view !== null && view !== "" && Number.isFinite(Number(view))) route.view = Number(view);

  for (const [key, value] of query.entries()) {
    if (key === "view" || key === "open" || key === "tab") continue;
    filters[key] = value;
  }

  const open = query.get("open");
  if (open) {
    const colon = open.indexOf(":");
    if (colon > 0) {
      const kind = open.slice(0, colon);
      if ((OPEN_KINDS as string[]).includes(kind)) {
        route.open = { kind: kind as OpenKind, id: open.slice(colon + 1) };
      }
    }
  }

  const tab = query.get("tab");
  if (tab) route.tab = tab;

  return route;
}

function href(r: Partial<Route>, base?: Route): string {
  const current = base ?? parse(location.hash);
  const object = r.object ?? current.object;
  const view = "view" in r ? r.view : current.view;
  const filters = r.filters ?? current.filters;
  const open = "open" in r ? r.open : current.open;
  const tab = "tab" in r ? r.tab : current.tab;

  const query = new URLSearchParams();
  if (view !== undefined) query.set("view", String(view));
  for (const [key, value] of Object.entries(filters)) {
    if (value === undefined || value === null) continue;
    query.set(key, value);
  }
  if (open !== undefined) query.set("open", `${open.kind}:${open.id}`);
  if (tab !== undefined) query.set("tab", tab);

  const qs = query.toString();
  return `#/${object}${qs ? `?${qs}` : ""}`;
}

let lastHash: string | null = null;
let lastRoute: Route = parse(typeof location === "undefined" ? "" : location.hash);
const listeners = new Set<() => void>();

function emit(): void {
  lastHash = null;
  for (const listener of listeners) listener();
}

function subscribe(callback: () => void): () => void {
  listeners.add(callback);
  const onHash = () => emit();
  window.addEventListener("hashchange", onHash);
  return () => {
    listeners.delete(callback);
    window.removeEventListener("hashchange", onHash);
  };
}

function snapshot(): Route {
  if (location.hash !== lastHash) {
    lastHash = location.hash;
    lastRoute = parse(location.hash);
  }
  return lastRoute;
}

export function useRoute(): Route {
  return useSyncExternalStore(subscribe, snapshot);
}

export function go(r: Partial<Route>, opts?: { replace?: boolean }): void {
  const target = href(r);
  if (opts?.replace) {
    history.replaceState(null, "", target);
    emit();
    return;
  }
  if (target === location.hash) return;
  location.hash = target;
}
