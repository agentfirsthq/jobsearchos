import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useGet } from "../api";
import { Icon } from "../ui/Icon";
import type { FilterDef, FilterOption } from "./useView";

export function Menu({
  label,
  active,
  className = "vbtn",
  caret = true,
  title,
  onClose,
  children,
}: {
  label: ReactNode;
  active?: boolean;
  className?: string;
  caret?: boolean;
  title?: string;
  onClose?: () => void;
  children(close: () => void): ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const pop = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const el = pop.current;
    if (el && el.getBoundingClientRect().right > window.innerWidth - 8) el.classList.add("menu-pop-end");
  });

  const close = () => {
    setOpen(false);
    onClose?.();
  };

  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      if (root.current && event.target instanceof Node && !root.current.contains(event.target)) close();
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="menu" ref={root}>
      <button
        type="button"
        className={`${className}${active ? " on" : ""}`}
        aria-haspopup="true"
        aria-expanded={open}
        title={title}
        onClick={() => (open ? close() : setOpen(true))}
      >
        {label}
        {caret ? <Icon name="chevron-down" className="caret" size={14} /> : null}
      </button>
      {open ? <div className="menu-pop" ref={pop}>{children(close)}</div> : null}
    </div>
  );
}

const BOOL_OPTIONS: FilterOption[] = [
  { value: "true", label: "Yes" },
  { value: "false", label: "No" },
];

function valueLabel(def: FilterDef, value: string): string {
  if (def.type === "bool") return value === "true" ? "Yes" : "No";
  return [...(def.options ?? []), ...(def.presets ?? [])].find((option) => option.value === value)?.label ?? value;
}

export function FilterBar({
  defs,
  values,
  quick = [],
  onChange,
}: {
  defs: FilterDef[];
  values: Record<string, string>;
  quick?: { key: string; value: string; label: string }[];
  onChange(key: string, value: string): void;
}) {
  const [editing, setEditing] = useState<string | null>(null);

  const search =
    defs.find((def) => def.type === "text" && def.key === "q") ??
    defs.find((def) => def.type === "text");
  const rest = defs.filter((def) => def.key !== search?.key);
  const isQuick = (key: string) => quick.some((item) => item.key === key && item.value === values[key]);
  const active = rest.filter((def) => (values[def.key] ?? "") !== "" && !isQuick(def.key));

  return (
    <div className="filters">
      {search ? (
        <label className="fsearch">
          <Icon name="search" size={14} />
          <input
            id="view-filter"
            type="search"
            value={values[search.key] ?? ""}
            placeholder="Filter…"
            aria-label={`Filter ${search.label}`}
            onChange={(event) => onChange(search.key, event.target.value)}
          />
        </label>
      ) : null}
      {quick.map((item) => {
        const on = values[item.key] === item.value;
        return (
          <button
            key={`${item.key}=${item.value}`}
            type="button"
            className={`qpill${on ? " on" : ""}`}
            aria-pressed={on}
            onClick={() => onChange(item.key, on ? "" : item.value)}
          >
            {item.label}
          </button>
        );
      })}
      {active.map((def) => {
        const value = values[def.key];
        const onlyLabel = def.type === "bool" && value === "true";
        return (
          <span className="fchip" key={def.key}>
            <Menu
              className="fchip-main"
              caret={false}
              title={`Edit ${def.label} filter`}
              label={
                onlyLabel ? (
                  def.label
                ) : (
                  <>
                    <span className="muted">{def.label}</span>
                    <b>{valueLabel(def, value)}</b>
                  </>
                )
              }
            >
              {(close) => (
                <FieldEditor
                  def={def}
                  value={value}
                  onPick={(next) => {
                    onChange(def.key, next);
                    close();
                  }}
                />
              )}
            </Menu>
            <button
              type="button"
              className="fchip-x"
              aria-label={`Remove ${def.label} filter`}
              onClick={() => onChange(def.key, "")}
            >
              <Icon name="close" size={13} />
            </button>
          </span>
        );
      })}
      {rest.length ? (
        <Menu
          label={
            <>
              <Icon name="plus" size={14} />
              Filter
            </>
          }
          caret={false}
          onClose={() => setEditing(null)}
        >
          {(close) => {
            const current = editing ? rest.find((def) => def.key === editing) : undefined;
            if (current) {
              return (
                <>
                  <button type="button" className="menu-back" onClick={() => setEditing(null)}>
                    <Icon name="back" size={14} />
                    {current.label}
                  </button>
                  <FieldEditor
                    def={current}
                    value={values[current.key] ?? ""}
                    onPick={(next) => {
                      onChange(current.key, next);
                      close();
                    }}
                  />
                </>
              );
            }
            return rest.map((def) => {
              const value = values[def.key] ?? "";
              if (def.type === "bool") {
                const on = value === "true";
                return (
                  <button
                    key={def.key}
                    type="button"
                    className="menu-item"
                    role="menuitemcheckbox"
                    aria-checked={on}
                    onClick={() => onChange(def.key, on ? "" : "true")}
                  >
                    {def.label}
                    <span className="menu-check">{on ? <Icon name="check" size={14} /> : null}</span>
                  </button>
                );
              }
              return (
                <button key={def.key} type="button" className="menu-item" onClick={() => setEditing(def.key)}>
                  {def.label}
                  <span className="menu-meta">
                    {value ? <span className="muted">{valueLabel(def, value)}</span> : null}
                    <Icon name="chevron" size={14} />
                  </span>
                </button>
              );
            });
          }}
        </Menu>
      ) : null}
    </div>
  );
}

function FieldEditor({ def, value, onPick }: { def: FilterDef; value: string; onPick(value: string): void }) {
  if (def.optionsFrom) return <RemoteOptions def={def} value={value} onPick={onPick} />;
  if (def.type === "bool") return <OptionList options={BOOL_OPTIONS} value={value} onPick={onPick} />;
  if (def.type === "enum") return <OptionList options={def.options ?? []} value={value} onPick={onPick} />;
  return (
    <>
      {def.presets ? <OptionList options={def.presets} value={value} onPick={onPick} /> : null}
      <FilterInput def={def} value={value} onApply={onPick} />
    </>
  );
}

function RemoteOptions({ def, value, onPick }: { def: FilterDef; value: string; onPick(value: string): void }) {
  const from = def.optionsFrom!;
  const { data, loading } = useGet<Record<string, { value: string; count: number }[]>>(from.path);
  if (loading && !data) return <div className="menu-note">Loading…</div>;
  const options = (data?.[from.field] ?? []).map((row) => ({ value: row.value, label: row.value, count: row.count }));
  return <OptionList options={options} value={value} onPick={onPick} />;
}

function OptionList({
  options,
  value,
  onPick,
}: {
  options: FilterOption[];
  value: string;
  onPick(value: string): void;
}) {
  const [query, setQuery] = useState("");
  const needle = query.trim().toLowerCase();
  const shown = needle ? options.filter((option) => option.label.toLowerCase().includes(needle)) : options;
  return (
    <div className="menu-list" role="menu">
      {options.length > 8 ? (
        <input
          className="menu-search"
          type="search"
          autoFocus
          placeholder="Search…"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.nativeEvent.isComposing && shown[0]) onPick(shown[0].value);
          }}
        />
      ) : null}
      {shown.map((option) => (
        <button
          key={option.value}
          type="button"
          className="menu-item"
          role="menuitemradio"
          aria-checked={option.value === value}
          onClick={() => onPick(option.value)}
        >
          <span className="menu-check">{option.value === value ? <Icon name="check" size={14} /> : null}</span>
          <span className="menu-text">{option.label}</span>
          {option.count !== undefined ? <span className="muted">{option.count}</span> : null}
        </button>
      ))}
      {needle && !shown.length ? <div className="menu-note">No matches</div> : null}
      {value ? (
        <button type="button" className="menu-item menu-clear" onClick={() => onPick("")}>
          <span className="menu-check">
            <Icon name="close" size={14} />
          </span>
          <span className="menu-text">Clear</span>
        </button>
      ) : null}
    </div>
  );
}

function FilterInput({ def, value, onApply }: { def: FilterDef; value: string; onApply(value: string): void }) {
  const [text, setText] = useState(value);
  return (
    <form
      className="menu-edit"
      onSubmit={(event) => {
        event.preventDefault();
        onApply(text.trim());
      }}
    >
      <input
        aria-label={def.label}
        autoFocus={!def.presets}
        type={def.type === "number" ? "number" : "text"}
        placeholder={def.presets ? "Custom…" : def.label}
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      <button type="submit" className="btn">
        Apply
      </button>
    </form>
  );
}
