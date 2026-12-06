import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { get, useGet } from "../api";
import { go, useRoute } from "../route";
import { Icon } from "../ui/Icon";
import type {
  ApplicationDetail,
  JobDetail,
  Meta,
  OpenKind,
  SearchItem,
  SearchResults,
} from "../types";
import { actionsFor } from "./actions";
import type { CommandAction } from "./actions";

type Entry = {
  id: string;
  label: string;
  caption?: string;
  icon?: string;
  run(): void;
};

type Block = { label: string; items: Entry[] };

const SEARCH_GROUPS: { key: keyof SearchResults; label: string; kind: OpenKind; icon: string }[] = [
  { key: "jobs", label: "Jobs", kind: "job", icon: "jobs" },
  { key: "applications", label: "Applications", kind: "application", icon: "pipeline" },
  { key: "contacts", label: "People", kind: "contact", icon: "people" },
  { key: "companies", label: "Companies", kind: "company", icon: "companies" },
  { key: "documents", label: "Documents", kind: "document", icon: "documents" },
];

export function CommandMenu({ onClose }: { onClose(): void }) {
  const route = useRoute();
  const open = route.open;
  const meta = useGet<Meta>("/api/meta");
  const job = useGet<JobDetail>(open?.kind === "job" ? `/api/jobs/${encodeURIComponent(open.id)}` : null);
  const application = useGet<ApplicationDetail>(
    open?.kind === "application" ? `/api/applications/${encodeURIComponent(open.id)}` : null,
  );

  const [query, setQuery] = useState("");
  const [submenu, setSubmenu] = useState<CommandAction[] | null>(null);
  const [index, setIndex] = useState(0);
  const [results, setResults] = useState<SearchResults | null>(null);
  const [searching, setSearching] = useState(false);
  const list = useRef<HTMLDivElement>(null);

  const title = job.data?.job.title ?? application.data?.application.title ?? open?.id ?? "";
  const hasOpen = open !== undefined;

  useEffect(() => {
    const q = query.trim();
    if (!q) {
      setResults(null);
      setSearching(false);
      return;
    }
    setSearching(true);
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      get<SearchResults>("/api/search", { q }, controller.signal)
        .then((data) => {
          setResults(data);
          setSearching(false);
        })
        .catch((reason: unknown) => {
          if (reason instanceof DOMException && reason.name === "AbortError") return;
          setResults(null);
          setSearching(false);
        });
    }, 120);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  const actions = useMemo(
    () =>
      actionsFor({
        open: open ? { kind: open.kind, id: open.id } : undefined,
        object: route.object,
        autofill: meta.data?.autofill ?? false,
      }),
    [open?.kind, open?.id, route.object, meta.data?.autofill],
  );

  const { blocks, items } = useMemo(() => {
    const q = query.trim().toLowerCase();
    const record: Entry[] = [];
    const global: Entry[] = [];
    const source = submenu ?? actions;

    const select = (action: CommandAction) => {
      if (action.submenu) {
        setSubmenu(action.submenu);
        setQuery("");
        setIndex(0);
        return;
      }
      onClose();
      void action.run();
    };

    if (submenu) {
      record.push({
        id: "back",
        label: "Back",
        icon: "back",
        run: () => {
          setSubmenu(null);
          setQuery("");
          setIndex(0);
        },
      });
    }

    for (const action of source) {
      if (q !== "" && !action.label.toLowerCase().includes(q)) continue;
      const entry: Entry = {
        id: action.id,
        label: action.label,
        icon: action.submenu ? "chevron" : undefined,
        run: () => select(action),
      };
      if (action.scope === "global" && !submenu) global.push(entry);
      else record.push(entry);
    }

    const next: Block[] = [];
    if (record.length > 0) {
      next.push({
        label: submenu ? "Set status" : hasOpen ? `Actions on ${title}` : "Actions",
        items: record,
      });
    }
    if (global.length > 0) next.push({ label: "Global", items: global });

    if (!submenu && results) {
      for (const group of SEARCH_GROUPS) {
        const found = results[group.key].slice(0, 5).map<Entry>((item: SearchItem) => ({
          id: `${group.key}-${item.id}`,
          label: item.title,
          caption: item.subtitle,
          icon: group.icon,
          run: () => {
            onClose();
            go({ open: { kind: group.kind, id: item.id } });
          },
        }));
        if (found.length > 0) next.push({ label: group.label, items: found });
      }
    }

    const flat = next.flatMap((block) => block.items);
    let position = 0;
    const rendered = next.map((block) => ({
      label: block.label,
      items: block.items.map((entry) => ({ entry, position: position++ })),
    }));
    return { blocks: rendered, items: flat };
  }, [actions, query, submenu, results, title, hasOpen, onClose]);

  const active = items.length > 0 ? Math.min(index, items.length - 1) : 0;

  useEffect(() => {
    const node = list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`);
    node?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      event.stopPropagation();
      if (items.length > 0) setIndex((active + 1) % items.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      event.stopPropagation();
      if (items.length > 0) setIndex((active - 1 + items.length) % items.length);
    } else if (event.key === "Enter" && !event.nativeEvent.isComposing) {
      event.preventDefault();
      event.stopPropagation();
      items[active]?.run();
    }
  };

  return (
    <div
      className="cmdk-bg"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="cmdk" role="dialog" aria-modal="true" aria-label="Command menu">
        <input
          autoFocus
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setIndex(0);
          }}
          onKeyDown={onKeyDown}
          placeholder="Search jobs, companies, people or run an action…"
          aria-label="Search or run a command"
          aria-controls="command-results"
          aria-activedescendant={items[active] ? `command-${items[active].id}` : undefined}
        />
        <div className="cmdk-list" id="command-results" ref={list} role="listbox" aria-label="Commands">
          {blocks.map((block) => (
            <div className="cmdk-group" key={block.label}>
              <div className="cg">{block.label}</div>
              {block.items.map(({ entry, position }) => (
                <button
                  key={entry.id}
                  id={`command-${entry.id}`}
                  type="button"
                  role="option"
                  aria-selected={position === active}
                  data-index={position}
                  className={`ci${position === active ? " on" : ""}`}
                  onMouseMove={() => setIndex(position)}
                  onClick={entry.run}
                >
                  {entry.icon ? <Icon name={entry.icon} /> : null}
                  <span className="ci-label">{entry.label}</span>
                  {entry.caption ? <span className="ci-sub">{entry.caption}</span> : null}
                </button>
              ))}
            </div>
          ))}
          {items.length === 0 ? (
            <div className="cmdk-empty">{searching ? "Searching…" : "No matches"}</div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
