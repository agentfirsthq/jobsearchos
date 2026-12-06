import { useEffect, useRef, useState } from "react";
import { toast } from "./store";
import type { Task } from "./types";

class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function buildUrl(path: string, params?: Record<string, unknown>): string {
  if (!params) return path;
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null) continue;
    if (Array.isArray(value)) query.set(key, value.join(","));
    else if (typeof value === "object") query.set(key, JSON.stringify(value));
    else query.set(key, String(value));
  }
  const qs = query.toString();
  return qs ? `${path}?${qs}` : path;
}

async function request<T>(
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
  path: string,
  params?: Record<string, unknown>,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(buildUrl(path, params), {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  const text = await response.text();
  let payload: unknown = undefined;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = undefined;
    }
  }
  if (!response.ok) {
    const message =
      payload && typeof payload === "object" && "error" in payload && typeof payload.error === "string"
        ? payload.error
        : `${response.status} ${response.statusText}`;
    throw new ApiError(response.status, message);
  }
  return payload as T;
}

export function get<T>(path: string, params?: Record<string, unknown>, signal?: AbortSignal): Promise<T> {
  return request<T>("GET", path, params, undefined, signal);
}

export async function send<T>(
  method: "POST" | "PUT" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T> {
  try {
    return await request<T>(method, path, undefined, body);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    toast(message, "error");
    throw err;
  }
}

type CacheEntry = { data?: unknown; at: number; error?: string };

const CACHE_TTL = 10_000;
const cache = new Map<string, CacheEntry>();
const inflight = new Map<string, Promise<unknown>>();
const listeners = new Set<() => void>();
let staleTimer: ReturnType<typeof setInterval> | undefined;

function notify(): void {
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  // One timer for every mounted hook; a hidden tab does not poll.
  staleTimer ??= setInterval(() => {
    if (!document.hidden) notify();
  }, 5000);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && staleTimer !== undefined) {
      clearInterval(staleTimer);
      staleTimer = undefined;
    }
  };
}

function load<T>(url: string): Promise<T> {
  const existing = inflight.get(url);
  if (existing) return existing as Promise<T>;
  const pending: Promise<T> = get<T>(url)
    .then(
      (data) => {
        cache.set(url, { data, at: Date.now() });
        return data;
      },
      (err: unknown) => {
        cache.set(url, { error: err instanceof Error ? err.message : String(err), at: Date.now() });
        throw err;
      },
    )
    .finally(() => {
      if (inflight.get(url) === pending) inflight.delete(url);
    });
  inflight.set(url, pending);
  return pending;
}

function isStale(url: string): boolean {
  const entry = cache.get(url);
  return entry === undefined || Date.now() - entry.at >= CACHE_TTL;
}

export function invalidate(prefix: string): void {
  let changed = false;
  for (const key of [...cache.keys(), ...inflight.keys()]) {
    if (key.startsWith(prefix)) {
      // A request started before the write may return the old data, so it is not reused.
      cache.delete(key);
      inflight.delete(key);
      changed = true;
    }
  }
  if (changed) notify();
}

type Local<T> = { url: string | null; data?: T; error?: string; loading: boolean };

function readCache<T>(url: string | null): Local<T> {
  if (url === null) return { url: null, loading: false };
  const entry = cache.get(url);
  return {
    url,
    data: entry?.data as T | undefined,
    error: entry?.error,
    loading: entry === undefined,
  };
}

export function useGet<T>(
  path: string | null,
  params?: Record<string, unknown>,
): { data?: T; error?: string; loading: boolean; reload(): void } {
  const url = path === null ? null : buildUrl(path, params);
  const [local, setLocal] = useState<Local<T>>(() => readCache<T>(url));
  const [tick, setTick] = useState(0);
  const reloading = useRef(false);

  useEffect(() => {
    if (url === null) return;
    return subscribe(() => {
      if (isStale(url) && !inflight.has(url)) setTick((value) => value + 1);
    });
  }, [url]);

  useEffect(() => {
    if (url === null) {
      setLocal({ url: null, loading: false });
      return;
    }
    const entry = cache.get(url);
    const fresh = entry !== undefined && Date.now() - entry.at < CACHE_TTL;
    if (fresh && !reloading.current) {
      setLocal({ url, data: entry.data as T | undefined, error: entry.error, loading: false });
      return;
    }
    reloading.current = false;
    let active = true;
    if (entry?.data === undefined) {
      setLocal((prev) =>
        prev.url === url ? { ...prev, loading: prev.data === undefined } : { url, loading: true, error: entry?.error },
      );
    }
    load<T>(url)
      .then((data) => {
        if (!active) return;
        setLocal({ url, data, loading: false });
      })
      .catch((err: unknown) => {
        if (!active) return;
        setLocal({ url, error: err instanceof Error ? err.message : String(err), loading: false });
      });
    return () => {
      active = false;
    };
  }, [url, tick]);

  const view = local.url === url ? local : readCache<T>(url);
  const reload = () => {
    if (url === null) return;
    cache.delete(url);
    inflight.delete(url);
    reloading.current = true;
    setTick((value) => value + 1);
  };

  return { data: view.data, error: view.error, loading: view.loading, reload };
}

export function waitTask(taskId: number, onDone: (task: Task) => void): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const tick = async () => {
    if (stopped) return;
    try {
      const task = await get<Task>(`/api/tasks/${taskId}`);
      if (task.status === "done" || task.status === "failed") {
        stopped = true;
        onDone(task);
        return;
      }
    } catch {
      // keep polling; a transient failure should not abandon the task
    }
    if (!stopped) timer = setTimeout(tick, 1500);
  };

  timer = setTimeout(tick, 1500);
  return () => {
    stopped = true;
    if (timer !== undefined) clearTimeout(timer);
  };
}
