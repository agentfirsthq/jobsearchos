import { useState } from "react";
import type { View } from "../types";
import type { ObjectDef, ViewSettings } from "./useView";
import { FilterBar, Menu } from "./Filters";
import { ColumnMenu } from "./columns";

type Form = "none" | "create" | "copy";

export function ViewBar<R>({
  def,
  views,
  viewId,
  builtin,
  settings,
  total,
  dirty,
  saving,
  onSelectView,
  onMode,
  onFilter,
  onSort,
  onColumns,
  onSave,
  onCreate,
}: {
  def: ObjectDef<R>;
  views: View[];
  viewId: number | undefined;
  builtin: boolean;
  settings: ViewSettings;
  total: number;
  dirty: boolean;
  saving: boolean;
  onSelectView(id: number): void;
  onMode(mode: "table" | "board"): void;
  onFilter(key: string, value: string): void;
  onSort(sort: string): void;
  onColumns(columns: string[]): void;
  onSave(): void;
  onCreate(name: string): void;
}) {
  const [form, setForm] = useState<Form>("none");
  const [name, setName] = useState("");

  const sortLabel = def.sorts.find((sort) => sort.id === settings.sort)?.label ?? settings.sort;

  const closeForm = () => {
    setForm("none");
    setName("");
  };

  const submitName = () => {
    if (!name.trim()) return;
    onCreate(name);
    closeForm();
  };

  const nameForm = (placeholder: string) => (
    <form
      className="vinline"
      onSubmit={(event) => {
        event.preventDefault();
        submitName();
      }}
    >
      <input
        autoFocus
        value={name}
        onChange={(event) => setName(event.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
      />
      <button type="submit" className="btn">
        Save
      </button>
      <button type="button" className="btn btn-ghost" onClick={closeForm}>
        Cancel
      </button>
    </form>
  );

  return (
    <div className="vbar">
      <div className="vbar-row">
        <div className="vtabs" role="tablist" aria-label="Views">
          {views.map((view) => (
            <button
              key={view.id}
              type="button"
              role="tab"
              aria-selected={view.id === viewId}
              className={`vtab${view.id === viewId ? " on" : ""}`}
              onClick={() => onSelectView(view.id)}
            >
              {view.name}
            </button>
          ))}
          <button type="button" className="vtab vadd" onClick={() => setForm("create")}>
            + view
          </button>
        </div>

        {form === "create" ? nameForm("New view name") : null}

        {def.summary ? def.summary() : null}
        <span className="vcount">{total.toLocaleString("en-GB")} rows</span>

        {def.board ? (
          <div className="vtoggle" role="group" aria-label="Layout">
            <button
              type="button"
              className={settings.mode === "table" ? "on" : ""}
              aria-pressed={settings.mode === "table"}
              onClick={() => onMode("table")}
            >
              Table
            </button>
            <button
              type="button"
              className={settings.mode === "board" ? "on" : ""}
              aria-pressed={settings.mode === "board"}
              onClick={() => onMode("board")}
            >
              Board
            </button>
          </div>
        ) : null}

        {dirty ? (
          builtin ? (
            <button type="button" className="btn btn-primary" disabled={saving} onClick={() => setForm("copy")}>
              Save as new
            </button>
          ) : (
            <button type="button" className="btn btn-primary" disabled={saving} onClick={onSave}>
              Save
            </button>
          )
        ) : null}

        {form === "copy" && dirty ? nameForm("New view name") : null}
      </div>

      <div className="vbar-row">
        <FilterBar defs={def.filters} values={settings.filters} quick={def.quick} onChange={onFilter} />

        <div className="vbar-end">
          {def.sorts.length > 0 ? (
            <Menu label={`Sort: ${sortLabel}`} active={settings.sort !== def.sorts[0]?.id}>
              {(close) =>
                def.sorts.map((sort) => (
                  <button
                    key={sort.id}
                    type="button"
                    className={`menu-item${sort.id === settings.sort ? " on" : ""}`}
                    onClick={() => {
                      onSort(sort.id);
                      close();
                    }}
                  >
                    {sort.label}
                  </button>
                ))
              }
            </Menu>
          ) : null}

          <Menu label="Columns">
            {() => (
              <ColumnMenu
                columns={def.columns.map((column) => ({ id: column.id, label: column.label }))}
                selected={settings.columns}
                onChange={onColumns}
              />
            )}
          </Menu>
        </div>
      </div>
    </div>
  );
}
