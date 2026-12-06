import { createElement } from "react";
import type { Column, ObjectDef } from "./useView";

export function resolveColumns<R>(def: ObjectDef<R>, ids: string[]): Column<R>[] {
  const byId = new Map(def.columns.map((column) => [column.id, column]));
  const picked: Column<R>[] = [];
  for (const id of ids) {
    const column = byId.get(id);
    if (column) picked.push(column);
  }
  if (picked.length > 0) return picked;
  return def.columns.filter((column) => def.defaultColumns.includes(column.id));
}

export function scoreTone(score: number): string {
  if (score >= 4.5) return "s5";
  if (score >= 4) return "s4";
  if (score >= 3) return "s3";
  return "s2";
}

export function initial(name: string): string {
  return name.trim().charAt(0).toUpperCase() || "?";
}

export type ColumnMeta = { id: string; label: string };

export function ColumnMenu({
  columns,
  selected,
  onChange,
}: {
  columns: ColumnMeta[];
  selected: string[];
  onChange(next: string[]): void;
}) {
  const move = (id: string, delta: number) => {
    const from = selected.indexOf(id);
    const to = from + delta;
    if (from < 0 || to < 0 || to >= selected.length) return;
    const next = selected.slice();
    next[from] = next[to];
    next[to] = id;
    onChange(next);
  };

  return createElement(
    "div",
    { className: "menu-list" },
    columns.map((column) => {
      const on = selected.includes(column.id);
      const position = selected.indexOf(column.id);
      return createElement(
        "div",
        { key: column.id, className: "menu-row" },
        createElement("input", {
          type: "checkbox",
          checked: on,
          disabled: on && selected.length === 1,
          onChange: () =>
            onChange(on ? selected.filter((id) => id !== column.id) : selected.concat(column.id)),
          "aria-label": column.label,
        }),
        createElement("span", { className: "menu-row-label" }, column.label),
        createElement(
          "button",
          {
            type: "button",
            className: "mini",
            disabled: !on || position <= 0,
            onClick: () => move(column.id, -1),
            "aria-label": `Move ${column.label} left`,
          },
          "↑",
        ),
        createElement(
          "button",
          {
            type: "button",
            className: "mini",
            disabled: !on || position < 0 || position >= selected.length - 1,
            onClick: () => move(column.id, 1),
            "aria-label": `Move ${column.label} right`,
          },
          "↓",
        ),
      );
    }),
  );
}
