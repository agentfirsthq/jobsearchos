import { useEffect, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent, UIEvent } from "react";
import type { Column } from "./useView";

const ROW_HEIGHT = 36;
const OVERSCAN = 10;
const LOAD_AHEAD = 20;

export function Table<R>({
  columns,
  rows,
  rowKey,
  selected,
  cursor,
  onCursor,
  onOpen,
  onToggle,
  widths,
  onResize,
  loadMore,
  loading,
  resetKey,
}: {
  columns: Column<R>[];
  rows: R[];
  rowKey(r: R): string;
  selected: Set<string>;
  cursor: number;
  onCursor(index: number): void;
  onOpen(row: R, index: number): void;
  onToggle(row: R, index: number, shift: boolean): void;
  widths: Record<string, number>;
  onResize(id: string, width: number): void;
  loadMore(): void;
  loading: boolean;
  resetKey: string;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [height, setHeight] = useState(0);
  const dataset = useRef(resetKey);

  useEffect(() => {
    if (dataset.current === resetKey) return;
    dataset.current = resetKey;
    const element = scroller.current;
    if (element) element.scrollTop = 0;
    setScrollTop(0);
  }, [resetKey]);

  useEffect(() => {
    const element = scroller.current;
    if (!element) return;
    const top = cursor * ROW_HEIGHT;
    if (top < element.scrollTop) element.scrollTop = top;
    else if (top + ROW_HEIGHT > element.scrollTop + element.clientHeight) {
      element.scrollTop = top + ROW_HEIGHT - element.clientHeight;
    }
  }, [cursor]);

  useEffect(() => {
    const element = scroller.current;
    if (!element) return;
    setHeight(element.clientHeight);
    const observer = new ResizeObserver(() => setHeight(element.clientHeight));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const visibleCount = Math.ceil(height / ROW_HEIGHT) + OVERSCAN * 2;
  const start = Math.min(
    Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - OVERSCAN),
    Math.max(0, rows.length - visibleCount),
  );
  const end = Math.min(rows.length, start + visibleCount);
  const topPad = start * ROW_HEIGHT;
  const bottomPad = Math.max(0, (rows.length - end) * ROW_HEIGHT);

  useEffect(() => {
    if (rows.length > 0 && rows.length - end <= LOAD_AHEAD) loadMore();
  }, [rows.length, end, loadMore]);

  const template = [
    "28px",
    ...columns.map((column) => `${Math.max(64, widths[column.id] ?? column.width)}px`),
    "minmax(0, 1fr)",
  ].join(" ");

  const onScroll = (event: UIEvent<HTMLDivElement>) => {
    const element = event.currentTarget;
    setScrollTop(element.scrollTop);
    if (element.clientHeight !== height) setHeight(element.clientHeight);
  };

  const startResize = (event: ReactPointerEvent<HTMLButtonElement>, column: Column<R>) => {
    event.preventDefault();
    event.stopPropagation();
    const startX = event.clientX;
    const startWidth = widths[column.id] ?? column.width;
    const move = (moveEvent: PointerEvent) => {
      onResize(column.id, Math.max(64, Math.round(startWidth + moveEvent.clientX - startX)));
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up, { once: true });
  };

  return (
    <div className="vtable" ref={scroller} onScroll={onScroll} role="grid" aria-rowcount={rows.length}>
      <div className="vhead" style={{ gridTemplateColumns: template }} role="row">
        <div className="vcell vcheck" />
        {columns.map((column) => (
          <div
            key={column.id}
            className="vcell vhcell"
            style={{
              textAlign: column.align,
              justifyContent: column.align === "right" ? "flex-end" : undefined,
            }}
            role="columnheader"
          >
            <span className="vhlabel">{column.label}</span>
            <button
              type="button"
              className="vresize"
              aria-label={`Resize ${column.label} column`}
              onPointerDown={(event) => startResize(event, column)}
            />
          </div>
        ))}
        <div className="vcell" />
      </div>

      <div className="vbody">
        {topPad > 0 ? <div style={{ height: topPad }} /> : null}
        {rows.slice(start, end).map((row, offset) => {
          const index = start + offset;
          const key = rowKey(row);
          const on = selected.has(key);
          return (
            <div
              key={key}
              role="row"
              aria-rowindex={index + 1}
              className={`vrow${on ? " sel" : ""}${index === cursor ? " cur" : ""}`}
              style={{ gridTemplateColumns: template, height: ROW_HEIGHT }}
              onClick={() => {
                onCursor(index);
                onOpen(row, index);
              }}
            >
              <div className="vcell vcheck" onClick={(event) => event.stopPropagation()}>
                <input
                  type="checkbox"
                  checked={on}
                  aria-label={`Select row ${index + 1}`}
                  onChange={(event) => onToggle(row, index, (event.nativeEvent as MouseEvent).shiftKey)}
                />
              </div>
              {columns.map((column, position) => (
                <div
                  key={column.id}
                  className="vcell"
                  style={{
                    textAlign: column.align,
                    justifyContent: column.align === "right" ? "flex-end" : undefined,
                  }}
                >
                  {position === 0 ? (
                    <button
                      type="button"
                      className="vopen"
                      onClick={(event) => {
                        event.stopPropagation();
                        onCursor(index);
                        onOpen(row, index);
                      }}
                    >
                      {column.render(row)}
                    </button>
                  ) : (
                    column.render(row)
                  )}
                </div>
              ))}
              <div className="vcell" />
            </div>
          );
        })}
        {bottomPad > 0 ? <div style={{ height: bottomPad }} /> : null}
        {!loading && rows.length === 0 ? (
          <div className="vempty">No rows match this view.</div>
        ) : null}
      </div>

      {loading ? <div className="vload">Loading…</div> : null}
    </div>
  );
}
