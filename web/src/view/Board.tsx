import { useState } from "react";
import type { DragEvent } from "react";
import { toast } from "../store";
import type { BoardDef, Column } from "./useView";

export function Board<R>({
  board,
  columns,
  rows,
  rowKey,
  cursor,
  onCursor,
  onOpen,
}: {
  board: BoardDef<R>;
  columns: Column<R>[];
  rows: R[];
  rowKey(r: R): string;
  cursor: number;
  onCursor(index: number): void;
  onOpen(row: R, index: number): void;
}) {
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [over, setOver] = useState<string | null>(null);

  const valueOf = (row: R): string => {
    const key = rowKey(row);
    const override = overrides[key];
    if (override !== undefined) return override;
    const record = row as unknown as Record<string, unknown>;
    const value = record[board.field];
    return value === null || value === undefined ? "" : String(value);
  };

  const title = columns.find((column) => column.id === "title") ?? columns[0];
  const company = columns.find((column) => column.id === "company");
  const score = columns.find((column) => column.id === "score");
  const status = columns.find((column) => column.id === "status");
  const next = columns.find((column) => column.id === "next_action");

  const open = (row: R, index: number) => {
    onCursor(index);
    onOpen(row, index);
  };

  const drop = (event: DragEvent<HTMLDivElement>, value: string) => {
    event.preventDefault();
    setOver(null);
    const key = event.dataTransfer.getData("text/plain");
    const row = rows.find((item) => rowKey(item) === key);
    if (!row || valueOf(row) === value) return;
    const previous = overrides[key];
    setOverrides((current) => ({ ...current, [key]: value }));
    board.onDrop(row, value).catch(() => {
      setOverrides((current) => {
        const nextOverrides = { ...current };
        if (previous === undefined) delete nextOverrides[key];
        else nextOverrides[key] = previous;
        return nextOverrides;
      });
      toast("The move could not be saved.", "error");
    });
  };

  return (
    <div className="board">
      {board.columns.map((group) => {
        const items = rows.filter((row) => valueOf(row) === group.value);
        return (
          <div
            key={group.value}
            className={`bcol${over === group.value ? " over" : ""}`}
            onDragOver={(event) => {
              event.preventDefault();
              event.dataTransfer.dropEffect = "move";
            }}
            onDragEnter={() => setOver(group.value)}
            onDragLeave={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOver(null);
            }}
            onDrop={(event) => drop(event, group.value)}
          >
            <div className="bcolh">
              <span className="bdot" />
              <span>{group.label}</span>
              <span className="bcount">{items.length}</span>
            </div>
            <div className="bcards">
              {items.map((row) => {
                const index = rows.indexOf(row);
                return (
                  <div
                    key={rowKey(row)}
                    className={`card${index === cursor ? " cur" : ""}`}
                    draggable
                    onDragStart={(event) => {
                      event.dataTransfer.setData("text/plain", rowKey(row));
                      event.dataTransfer.effectAllowed = "move";
                    }}
                    onClick={() => open(row, index)}
                  >
                    <button
                      type="button"
                      className="card-open"
                      onClick={(event) => {
                        event.stopPropagation();
                        open(row, index);
                      }}
                    >
                      {title ? title.render(row) : rowKey(row)}
                    </button>
                    {company || score ? (
                      <div className="card-row">
                        <span className="muted">{company?.render(row)}</span>
                        {score ? score.render(row) : null}
                      </div>
                    ) : null}
                    {next || (!score && status) ? (
                      <div className="card-row">
                        {next ? <span className="card-due">{next.render(row)}</span> : null}
                        {!score && status ? <span className="muted">{status.render(row)}</span> : null}
                      </div>
                    ) : null}
                  </div>
                );
              })}
              {items.length === 0 ? <div className="bempty">Nothing here</div> : null}
            </div>
          </div>
        );
      })}
    </div>
  );
}
