import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { get, send, invalidate, useGet } from "../api";
import { go, useRoute } from "../route";
import { createStore } from "../store";
import type { ObjectId, OpenKind, Paged, View, ViewConfig } from "../types";

export type LoadedList = { object: ObjectId; kind: OpenKind; keys: string[] };

export const loadedList = createStore<LoadedList | null>(null);

export type Column<R> = {
  id: string;
  label: string;
  width: number;
  render(r: R): ReactNode;
  sort?: string;
  align?: "right";
};

export type FilterOption = { value: string; label: string; count?: number };

export type FilterDef = {
  key: string;
  label: string;
  type: "enum" | "text" | "bool" | "number";
  options?: FilterOption[];
  presets?: FilterOption[];
  optionsFrom?: { path: string; field: string };
};

export type BulkAction<R> = {
  id: string;
  label: string;
  run(rows: R[]): Promise<void> | void;
};

export type BoardDef<R> = {
  field: string;
  columns: { value: string; label: string }[];
  onDrop(r: R, value: string): Promise<void>;
};

export type ObjectDef<R> = {
  id: ObjectId;
  endpoint: string;
  rowKey(r: R): string;
  openKind: OpenKind;
  columns: Column<R>[];
  defaultColumns: string[];
  filters: FilterDef[];
  sorts: { id: string; label: string }[];
  board?: BoardDef<R>;
  bulk?: BulkAction<R>[];
  // One-click filters shown as toggles next to search; each sets `key` to `value`.
  quick?: { key: string; value: string; label: string }[];
  summary?: () => ReactNode;
};

export type ViewSettings = {
  mode: "table" | "board";
  filters: Record<string, string>;
  sort: string;
  columns: string[];
  widths: Record<string, number>;
};

export type StoredConfig = ViewConfig & { widths?: Record<string, number> };

const PAGE = 200;

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function stringifyFilters(filters: Record<string, unknown>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [key, value] of Object.entries(filters)) {
    if (value === null || value === undefined || value === "") continue;
    if (Array.isArray(value)) {
      if (value.length > 0) out[key] = value.join(",");
      continue;
    }
    out[key] = String(value);
  }
  return out;
}

function configOf<R>(settings: ViewSettings, def: ObjectDef<R>): StoredConfig {
  const widths: Record<string, number> = {};
  for (const id of settings.columns) {
    const column = def.columns.find((item) => item.id === id);
    widths[id] = settings.widths[id] ?? column?.width ?? 160;
  }
  const filters: Record<string, string> = {};
  const keys = Object.keys(settings.filters).sort();
  for (const key of keys) {
    const value = settings.filters[key];
    if (value !== "") filters[key] = value;
  }
  return {
    mode: settings.mode,
    filters,
    sort: settings.sort,
    columns: settings.columns,
    group_by: settings.mode === "board" && def.board ? def.board.field : null,
    widths,
  };
}

function settingsFrom<R>(view: View, def: ObjectDef<R>): ViewSettings {
  const config = view.config as StoredConfig;
  const known = config.columns.filter((id) => def.columns.some((column) => column.id === id));
  const columns = known.length > 0 ? known : def.defaultColumns;
  const widths: Record<string, number> = {};
  for (const id of columns) {
    const column = def.columns.find((item) => item.id === id);
    widths[id] = config.widths?.[id] ?? column?.width ?? 160;
  }
  return {
    mode: config.mode === "board" && def.board ? "board" : "table",
    filters: stringifyFilters(config.filters),
    sort: config.sort,
    columns,
    widths,
  };
}

export function useView<R>(def: ObjectDef<R>) {
  const route = useRoute();
  const viewsGet = useGet<View[]>("/api/views", { object: def.id });
  const views = viewsGet.data;

  const viewId = useMemo(() => {
    if (!views || views.length === 0) return undefined;
    const wanted = route.view;
    if (wanted !== undefined && views.some((view) => view.id === wanted)) return wanted;
    return views[0].id;
  }, [views, route.view]);

  const view = views?.find((item) => item.id === viewId);
  const configKey = view ? JSON.stringify(view.config) : "";

  const [settings, setSettings] = useState<ViewSettings | null>(null);
  const [rows, setRows] = useState<R[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);
  const [tick, setTick] = useState(0);

  const token = useRef(0);
  const loadingMore = useRef(false);
  const rowsRef = useRef<R[]>([]);
  const totalRef = useRef(0);
  const settingsRef = useRef<ViewSettings | null>(null);

  rowsRef.current = rows;
  totalRef.current = total;
  settingsRef.current = settings;

  useEffect(() => {
    if (!settings) {
      loadedList.set((current) => (current && current.object === def.id ? null : current));
      return;
    }
    const keys = rows.map((row) => def.rowKey(row));
    loadedList.set((current) =>
      current &&
      current.object === def.id &&
      current.kind === def.openKind &&
      current.keys.length === keys.length &&
      current.keys.every((key, index) => key === keys[index])
        ? current
        : { object: def.id, kind: def.openKind, keys },
    );
  }, [rows, settings, def]);

  useEffect(
    () => () => loadedList.set((current) => (current && current.object === def.id ? null : current)),
    [def.id],
  );

  // Query params on the hash (chart clicks, shared links) narrow the saved view without changing it.
  const routeFilters = JSON.stringify(route.filters);
  useEffect(() => {
    if (!view) {
      setSettings(null);
      return;
    }
    const base = settingsFrom(view, def);
    setSettings({ ...base, filters: { ...base.filters, ...route.filters } });
  }, [view?.id, configKey, routeFilters]);

  const filtersKey = settings ? JSON.stringify(settings.filters) : "";
  const queryKey = `${def.endpoint}|${settings?.sort ?? ""}|${filtersKey}|${tick}`;

  useEffect(() => {
    if (!settings) {
      setRows([]);
      setTotal(0);
      return;
    }
    const current = ++token.current;
    loadingMore.current = false;
    setLoading(true);
    setError(undefined);
    get<Paged<R>>(def.endpoint, { limit: PAGE, offset: 0, sort: settings.sort, ...settings.filters })
      .then((page) => {
        if (current !== token.current) return;
        setRows(page.items);
        setTotal(page.total);
      })
      .catch((reason: unknown) => {
        if (current !== token.current) return;
        setError(errorText(reason));
      })
      .finally(() => {
        if (current === token.current) setLoading(false);
      });
  }, [def.endpoint, queryKey]);

  const loadMore = useCallback(() => {
    const current = settingsRef.current;
    if (!current || loadingMore.current) return;
    if (rowsRef.current.length >= totalRef.current) return;
    loadingMore.current = true;
    const request = token.current;
    get<Paged<R>>(def.endpoint, {
      limit: PAGE,
      offset: rowsRef.current.length,
      sort: current.sort,
      ...current.filters,
    })
      .then((page) => {
        if (request !== token.current) return;
        setRows((previous) => previous.concat(page.items));
        setTotal(page.total);
      })
      .catch((reason: unknown) => {
        if (request === token.current) setError(errorText(reason));
      })
      .finally(() => {
        if (request === token.current) loadingMore.current = false;
      });
  }, [def.endpoint]);

  const reload = useCallback(() => {
    setTick((value) => value + 1);
  }, []);

  const patch = useCallback((next: (current: ViewSettings) => ViewSettings) => {
    setSettings((current) => (current ? next(current) : current));
  }, []);

  const setMode = useCallback(
    (mode: "table" | "board") => patch((current) => ({ ...current, mode })),
    [patch],
  );

  const setFilter = useCallback(
    (key: string, value: string) =>
      patch((current) => ({ ...current, filters: { ...current.filters, [key]: value } })),
    [patch],
  );

  const setSort = useCallback(
    (sort: string) => patch((current) => ({ ...current, sort })),
    [patch],
  );

  const setColumns = useCallback(
    (columns: string[]) => patch((current) => ({ ...current, columns })),
    [patch],
  );

  const setWidth = useCallback(
    (id: string, width: number) =>
      patch((current) => ({ ...current, widths: { ...current.widths, [id]: width } })),
    [patch],
  );

  const selectView = useCallback((id: number) => {
    go({ view: id, filters: {} });
  }, []);

  const save = useCallback(async () => {
    if (!settings || !view || view.builtin) return;
    setSaving(true);
    try {
      await send<View>("PATCH", `/api/views/${view.id}`, { config: configOf(settings, def) });
      invalidate("/api/views");
    } catch {
      // send() reports the failure as a toast
    } finally {
      setSaving(false);
    }
  }, [settings, view, def]);

  const createView = useCallback(
    async (name: string) => {
      if (!settings) return;
      setSaving(true);
      try {
        const created = await send<View>("POST", "/api/views", {
          object: def.id,
          name: name.trim() || "New view",
          config: configOf(settings, def),
        });
        invalidate("/api/views");
        go({ view: created.id, filters: {} });
      } catch {
        // send() reports the failure as a toast
      } finally {
        setSaving(false);
      }
    },
    [settings, def],
  );

  const dirty = useMemo(() => {
    if (!settings || !view) return false;
    return (
      JSON.stringify(configOf(settings, def)) !== JSON.stringify(configOf(settingsFrom(view, def), def))
    );
  }, [settings, view, def]);

  return {
    views: views ?? [],
    viewsLoading: viewsGet.loading,
    view,
    viewId,
    settings,
    rows,
    total,
    dataKey: queryKey,
    loading,
    error,
    dirty,
    saving,
    loadMore,
    reload,
    setMode,
    setFilter,
    setSort,
    setColumns,
    setWidth,
    selectView,
    save,
    createView,
  };
}
