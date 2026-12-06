import { useSyncExternalStore } from "react";

export function createStore<T>(init: T): {
  get(): T;
  set(fn: (s: T) => T): void;
  use<S>(sel: (s: T) => S): S;
} {
  let state = init;
  const listeners = new Set<() => void>();

  const get = () => state;

  const set = (fn: (s: T) => T) => {
    const next = fn(state);
    if (next === state) return;
    state = next;
    for (const listener of listeners) listener();
  };

  const subscribe = (callback: () => void) => {
    listeners.add(callback);
    return () => {
      listeners.delete(callback);
    };
  };

  function use<S>(sel: (s: T) => S): S {
    return useSyncExternalStore(subscribe, () => sel(state));
  }

  return { get, set, use };
}

export type ToastTone = "error" | "info";
export type ToastItem = { id: number; text: string; tone: ToastTone };

export const selection = createStore<Set<string>>(new Set());
export const toasts = createStore<ToastItem[]>([]);
export const commandOpen = createStore<boolean>(false);
export const runningTasks = createStore<number>(0);

let toastId = 0;

// A toast shown with `replace` set to a previous toast's id takes its place, so progress updates do not pile up.
export function toast(text: string, tone: ToastTone = "info", replace?: number): number {
  toastId += 1;
  const id = toastId;
  toasts.set((list) => [...list.filter((item) => item.id !== replace), { id, text, tone }]);
  setTimeout(() => {
    toasts.set((list) => list.filter((item) => item.id !== id));
  }, 4200);
  return id;
}

export function dismissToast(id: number): void {
  toasts.set((list) => list.filter((item) => item.id !== id));
}

export function toggleSelection(id: string): void {
  selection.set((set) => {
    const next = new Set(set);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    return next;
  });
}

export function clearSelection(): void {
  selection.set((set) => (set.size ? new Set() : set));
}
