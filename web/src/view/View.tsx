import { useCallback, useEffect, useMemo, useState } from "react";
import { go } from "../route";
import { clearSelection, selection, toggleSelection } from "../store";
import { viewCursor, viewReload } from "../keys";
import { Board } from "./Board";
import { Table } from "./Table";
import { ViewBar } from "./ViewBar";
import { resolveColumns } from "./columns";
import { useView } from "./useView";
import type { BulkAction, ObjectDef } from "./useView";

export function View<R>({
  def,
  cursor,
  onCursorChange,
  onOpen,
  onToggleSelect,
}: {
  def: ObjectDef<R>;
  cursor?: number;
  onCursorChange?(index: number): void;
  onOpen?(row: R, index: number): void;
  onToggleSelect?(row: R, index: number): void;
}) {
  const state = useView(def);
  const selected = selection.use((set) => set);
  const stored = viewCursor.use((value) => value);
  const reloads = viewReload.use((value) => value);
  const [anchor, setAnchor] = useState<number | null>(null);
  const current = cursor ?? stored;

  const setCursor = useCallback(
    (index: number) => {
      viewCursor.set(() => index);
      onCursorChange?.(index);
    },
    [onCursorChange],
  );

  const rows = state.rows;

  useEffect(() => {
    viewCursor.set(() => 0);
  }, [def.id, state.viewId]);

  useEffect(() => {
    if (reloads > 0) state.reload();
  }, [reloads, state.reload]);

  useEffect(() => {
    if (rows.length > 0 && current >= rows.length) setCursor(rows.length - 1);
  }, [rows.length, current, setCursor]);

  const openRow = (row: R, index: number) => {
    setCursor(index);
    onOpen?.(row, index);
    go({ open: { kind: def.openKind, id: def.rowKey(row) } });
  };

  const toggleRow = (row: R, index: number, shift: boolean) => {
    const key = def.rowKey(row);
    if (shift && anchor !== null) {
      const from = Math.min(anchor, index);
      const to = Math.max(anchor, index);
      selection.set((previous) => {
        const next = new Set(previous);
        for (let position = from; position <= to; position += 1) {
          const item = rows[position];
          if (item) next.add(def.rowKey(item));
        }
        return next;
      });
    } else {
      toggleSelection(key);
      setAnchor(index);
    }
    onToggleSelect?.(row, index);
  };

  const columns = useMemo(
    () => (state.settings ? resolveColumns(def, state.settings.columns) : []),
    [def, state.settings?.columns],
  );

  const selectedRows = useMemo(
    () => rows.filter((row) => selected.has(def.rowKey(row))),
    [rows, selected, def],
  );

  const runBulk = async (action: BulkAction<R>) => {
    try {
      await action.run(selectedRows);
      clearSelection();
      state.reload();
    } catch {
      state.reload();
    }
  };

  if (!state.settings) {
    return (
      <div className="view">
        <div className="vloading">{state.viewsLoading ? "Loading view…" : "No view configured."}</div>
      </div>
    );
  }

  return (
    <div className="view">
      <ViewBar
        def={def}
        views={state.views}
        viewId={state.viewId}
        builtin={state.view?.builtin ?? true}
        settings={state.settings}
        total={state.total}
        dirty={state.dirty}
        saving={state.saving}
        onSelectView={state.selectView}
        onMode={state.setMode}
        onFilter={state.setFilter}
        onSort={state.setSort}
        onColumns={state.setColumns}
        onSave={state.save}
        onCreate={state.createView}
      />

      {state.error ? (
        <div className="verror" role="alert">
          {state.error}
        </div>
      ) : null}

      <div className="vcontent">
        {state.settings.mode === "board" && def.board ? (
          <Board
            board={def.board}
            columns={columns}
            rows={rows}
            rowKey={def.rowKey}
            cursor={current}
            onCursor={setCursor}
            onOpen={openRow}
          />
        ) : (
          <Table
            columns={columns}
            rows={rows}
            rowKey={def.rowKey}
            selected={selected}
            cursor={current}
            onCursor={setCursor}
            onOpen={openRow}
            onToggle={toggleRow}
            widths={state.settings.widths}
            onResize={state.setWidth}
            loadMore={state.loadMore}
            loading={state.loading}
            resetKey={state.dataKey}
          />
        )}
      </div>

      {selected.size > 0 ? (
        <div className="bulkbar" role="region" aria-label="Bulk actions">
          <span className="bulkcount">{selected.size} selected</span>
          {(def.bulk ?? []).map((action) => (
            <button
              key={action.id}
              type="button"
              className="btn"
              onClick={() => {
                void runBulk(action);
              }}
            >
              {action.label}
            </button>
          ))}
          <button type="button" className="btn btn-ghost" onClick={clearSelection}>
            Clear
          </button>
        </div>
      ) : null}
    </div>
  );
}
