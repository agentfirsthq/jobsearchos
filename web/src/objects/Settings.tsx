import { useEffect, useRef, useState, type ReactNode } from "react";
import { invalidate, send, useGet } from "../api";
import { toast } from "../store";
import type { Meta, Settings as SettingsData, SettingsValues } from "../types";
import { Icon } from "../ui/Icon";

type Section = keyof SettingsValues;
type Kind = "number" | "toggle" | "range" | "hour";

interface Field {
  section: Section;
  key: string;
  label: string;
  hint: string;
  kind: Kind;
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
}

// Ranges match FIELDS in app/src/jobsearchos/settings.py.
const GROUPS: { title: string; sub: string; fields: Field[]; status?: "llm" | "telegram"; languages?: true }[] = [
  {
    title: "Collecting jobs",
    sub: "How often job boards and company career pages are checked.",
    languages: true,
    fields: [
      { section: "trawl", key: "every_hours", label: "Collect every", hint: "Hours between runs.", kind: "number", min: 1, max: 168, step: 0.5, unit: "hours" },
      { section: "trawl", key: "heuristic_score", label: "Rank new jobs by keywords", hint: "A free 0–100 score after each run. The LLM prefilter below reads it.", kind: "toggle" },
    ],
  },
  {
    title: "Scoring",
    sub: "Which jobs the LLM reads and how many per run.",
    status: "llm",
    fields: [
      { section: "match", key: "auto_evaluate", label: "Score new jobs automatically", hint: "After each run, without asking.", kind: "toggle" },
      { section: "match", key: "prefilter_min", label: "Keyword score needed", hint: "Jobs below it are never sent to the LLM.", kind: "range", min: 0, max: 100, step: 5 },
      { section: "match", key: "per_run", label: "LLM evaluations per run", hint: "Caps cost and rate limits.", kind: "number", min: 0, max: 1000, step: 1, unit: "jobs" },
    ],
  },
  {
    title: "Applications",
    sub: "Reminders and cleanup in the pipeline.",
    fields: [
      { section: "hunt", key: "follow_up_days", label: "Follow up after", hint: "A follow-up is due this long after you apply.", kind: "number", min: 1, max: 90, step: 1, unit: "days" },
      { section: "hunt", key: "ghost_after_days", label: "Mark as ghosted after", hint: "With no reply in this time, the application moves to Ghosted.", kind: "number", min: 1, max: 365, step: 1, unit: "days" },
      { section: "hunt", key: "auto_prep", label: "Build an interview prep pack", hint: "When an application reaches Interview or Final.", kind: "toggle" },
    ],
  },
  {
    title: "Daily digest",
    sub: "A morning summary of new matches and what is due.",
    status: "telegram",
    fields: [
      { section: "digest", key: "hour_utc", label: "Send at", hint: "The digest also marks ghosted applications.", kind: "hour" },
      { section: "digest", key: "telegram", label: "Send to Telegram", hint: "Needs a bot token and chat id in the environment.", kind: "toggle" },
    ],
  },
];

type Draft = Record<string, string | boolean>;

const id = (field: Field) => `${field.section}.${field.key}`;

// Kept in the draft as a sorted comma list so it compares like the other fields.
const LANGUAGES = "languages";
const COMMON_LANGUAGES: [string, string][] = [
  ["en", "English"],
  ["pl", "Polish"],
  ["ru", "Russian"],
  ["uk", "Ukrainian"],
  ["de", "German"],
  ["fr", "French"],
  ["es", "Spanish"],
  ["nl", "Dutch"],
  ["pt", "Portuguese"],
  ["it", "Italian"],
];
const languageList = (value: string | boolean | undefined) => (typeof value === "string" && value ? value.split(",") : []);

function toDraft({ values, languages }: Pick<SettingsData, "values" | "languages">): Draft {
  const draft: Draft = { [LANGUAGES]: [...languages].sort().join(",") };
  for (const group of GROUPS) {
    for (const field of group.fields) {
      const value = (values[field.section] as Record<string, number | boolean>)[field.key];
      draft[id(field)] = typeof value === "boolean" ? value : String(value);
    }
  }
  return draft;
}

function invalid(field: Field, value: string | boolean): string | null {
  if (typeof value === "boolean") return null;
  const number = Number(value);
  if (value.trim() === "" || !Number.isFinite(number)) return "Enter a number";
  if (field.step === 1 && !Number.isInteger(number)) return "Whole numbers only";
  if ((field.min !== undefined && number < field.min) || (field.max !== undefined && number > field.max)) {
    return `Between ${field.min} and ${field.max}`;
  }
  return null;
}

function hourLabel(hourUtc: number): string {
  const at = new Date();
  at.setUTCHours(hourUtc, 0, 0, 0);
  const local = at.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  return `${String(hourUtc).padStart(2, "0")}:00 UTC · ${local} your time`;
}

function Languages({ value, dirty, onChange }: { value: string | boolean; dirty: boolean; onChange(value: string): void }) {
  const selected = languageList(value);
  const known = new Set(COMMON_LANGUAGES.map(([code]) => code));
  const options = [...COMMON_LANGUAGES, ...selected.filter((code) => !known.has(code)).map((code): [string, string] => [code, code])];
  const toggle = (code: string) => {
    const next = selected.includes(code) ? selected.filter((item) => item !== code) : [...selected, code];
    onChange(next.sort().join(","));
  };
  return (
    <div className={`set-row set-row-stack${dirty ? " dirty" : ""}`}>
      <div className="set-label">
        <span>Job languages</span>
        <small>
          {selected.length ? "Jobs written in other languages are skipped." : "None selected: jobs in every language are kept."} Applies from the next collection.
        </small>
      </div>
      <div className="set-langs" role="group" aria-label="Job languages">
        {options.map(([code, name]) => (
          <button
            key={code}
            type="button"
            className={`chip${selected.includes(code) ? " chip-active chip-accent" : ""}`}
            aria-pressed={selected.includes(code)}
            onClick={() => toggle(code)}
          >
            {name}
          </button>
        ))}
      </div>
    </div>
  );
}

function Status({ ok, children }: { ok: boolean; children: ReactNode }) {
  return (
    <div className={`set-status${ok ? " ok" : ""}`}>
      <span className="set-status-dot" />
      <div>{children}</div>
    </div>
  );
}

function Control({ field, value, onChange }: { field: Field; value: string | boolean; onChange(value: string | boolean): void }) {
  if (field.kind === "toggle") {
    return (
      <input
        type="checkbox"
        role="switch"
        className="switch"
        checked={value === true}
        aria-label={field.label}
        onChange={(event) => onChange(event.target.checked)}
      />
    );
  }
  if (field.kind === "hour") {
    return (
      <select className="set-input" value={String(value)} aria-label={field.label} onChange={(event) => onChange(event.target.value)}>
        {Array.from({ length: 24 }, (_, hour) => (
          <option key={hour} value={String(hour)}>
            {hourLabel(hour)}
          </option>
        ))}
      </select>
    );
  }
  if (field.kind === "range") {
    return (
      <span className="set-range">
        <input
          type="range"
          min={field.min}
          max={field.max}
          step={field.step}
          value={String(value)}
          aria-label={field.label}
          onChange={(event) => onChange(event.target.value)}
        />
        <b>{String(value)}</b>
      </span>
    );
  }
  return (
    <span className="set-number">
      <input
        className="set-input"
        type="number"
        inputMode="decimal"
        min={field.min}
        max={field.max}
        step={field.step}
        value={String(value)}
        aria-label={field.label}
        onChange={(event) => onChange(event.target.value)}
      />
      {field.unit ? <em>{field.unit}</em> : null}
    </span>
  );
}

export function Settings() {
  const settings = useGet<SettingsData>("/api/settings");
  const meta = useGet<Meta>("/api/meta");
  const [saved, setSaved] = useState<Draft | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const savedRef = useRef<Draft | null>(null);

  // useGet re-polls every few seconds; keying on the serialized values keeps unsaved edits
  // unless the file itself changed, and then only fields the user has not touched follow it.
  const serverValues = settings.data ? JSON.stringify({ values: settings.data.values, languages: settings.data.languages }) : null;
  useEffect(() => {
    if (serverValues === null) return;
    const fresh = toDraft(JSON.parse(serverValues) as Pick<SettingsData, "values" | "languages">);
    const before = savedRef.current;
    savedRef.current = fresh;
    setSaved(fresh);
    setDraft((current) => {
      if (!current || !before) return fresh;
      const merged: Draft = { ...fresh };
      for (const key of Object.keys(current)) {
        if (String(current[key]) !== String(before[key])) merged[key] = current[key];
      }
      return merged;
    });
  }, [serverValues]);

  const data = settings.data;
  const fields = GROUPS.flatMap((group) => group.fields);
  const changed = draft && saved ? fields.filter((field) => String(draft[id(field)]) !== String(saved[id(field)])) : [];
  const errors = draft ? fields.filter((field) => invalid(field, draft[id(field)])) : [];
  const languagesChanged = Boolean(draft && saved && draft[LANGUAGES] !== saved[LANGUAGES]);
  const changeCount = changed.length + (languagesChanged ? 1 : 0);

  const save = () => {
    if (!draft || errors.length || !changeCount) return;
    const body: Record<string, Record<string, number | boolean> | string[]> = {};
    for (const field of changed) {
      const value = draft[id(field)];
      ((body[field.section] ??= {}) as Record<string, number | boolean>)[field.key] = typeof value === "boolean" ? value : Number(value);
    }
    if (languagesChanged) body[LANGUAGES] = languageList(draft[LANGUAGES]);
    setSaving(true);
    void send<SettingsData>("PUT", "/api/settings", body)
      .then((next) => {
        const fresh = toDraft(next);
        savedRef.current = fresh;
        setSaved(fresh);
        setDraft(fresh);
        invalidate("/api/settings");
        toast(`Saved ${changeCount} ${changeCount === 1 ? "setting" : "settings"}`);
      })
      .catch(() => undefined)
      .finally(() => setSaving(false));
  };

  const status = (kind: "llm" | "telegram") => {
    if (!data) return null;
    if (kind === "llm") {
      return data.llm.configured ? (
        <Status ok>
          <b>{data.llm.model}</b> via <code>{data.llm.base_url}</code>
          <small>At most one request every {data.llm.min_interval} s.</small>
        </Status>
      ) : (
        <Status ok={false}>
          <b>No LLM key.</b> Jobs are ranked by keywords only.
          <small>
            Set <code>LLM_API_KEY</code> in <code>.env</code> and restart to turn on LLM scoring, tailored documents and prep packs.
          </small>
        </Status>
      );
    }
    return data.telegram ? (
      <Status ok>
        <b>Telegram bot connected.</b>
      </Status>
    ) : (
      <Status ok={false}>
        <b>Telegram is not connected.</b>
        <small>
          Set <code>TELEGRAM_BOT_TOKEN</code> and <code>TELEGRAM_CHAT_ID</code> in <code>.env</code> and restart.
        </small>
      </Status>
    );
  };

  return (
    <div className="objpage">
      <div className="objscroll">
        <div className="set-page">
          {settings.error ? <div className="verror">{settings.error}</div> : null}
          {!data || !draft ? (
            settings.error ? null : <div className="vloading">Loading settings…</div>
          ) : (
            <>
              <p className="set-intro">
                Saved to <code>{data.config_file}</code>
                {data.config_exists ? "" : " (created on first save)"}. Changes apply without a restart.
              </p>

              {GROUPS.map((group) => (
                <section key={group.title} className="set-sec">
                  <header>
                    <h2>{group.title}</h2>
                    <p>{group.sub}</p>
                  </header>
                  {group.status ? status(group.status) : null}
                  {group.fields.map((field) => {
                    const value = draft[id(field)];
                    const error = invalid(field, value);
                    const dirty = changed.includes(field);
                    return (
                      <div key={id(field)} className={`set-row${dirty ? " dirty" : ""}`}>
                        <div className="set-label">
                          <span>{field.label}</span>
                          <small className={error ? "set-error" : undefined}>{error ?? field.hint}</small>
                        </div>
                        <Control field={field} value={value} onChange={(next) => setDraft((current) => ({ ...current, [id(field)]: next }))} />
                      </div>
                    );
                  })}
                  {group.languages ? (
                    <Languages
                      value={draft[LANGUAGES]}
                      dirty={languagesChanged}
                      onChange={(next) => setDraft((current) => ({ ...current, [LANGUAGES]: next }))}
                    />
                  ) : null}
                </section>
              ))}

              <section className="set-sec">
                <header>
                  <h2>System</h2>
                  <p>Set in the config file or the environment. Read only here.</p>
                </header>
                <dl className="set-facts">
                  <dt>Server</dt>
                  <dd>
                    <code>{data.system.server}</code>
                  </dd>
                  <dt>Database</dt>
                  <dd>
                    <code>{data.system.db_path}</code>
                  </dd>
                  <dt>Documents</dt>
                  <dd>
                    <code>{data.system.data_dir}</code>
                  </dd>
                  <dt>Sources</dt>
                  <dd>
                    <code>{data.system.trawl_config}</code>
                  </dd>
                  {meta.data ? (
                    <>
                      <dt>Version</dt>
                      <dd>{meta.data.version}</dd>
                      <dt>PDF export</dt>
                      <dd>{meta.data.typst ? "Typst found" : "Install Typst to export PDFs"}</dd>
                      <dt>Form autofill</dt>
                      <dd>{meta.data.autofill ? "Playwright installed" : "Install the apply extra to autofill forms"}</dd>
                    </>
                  ) : null}
                </dl>
              </section>
            </>
          )}
        </div>
      </div>

      {changeCount ? (
        <div className="set-savebar" role="status">
          <Icon name="warning" size={14} />
          <span>
            {changeCount} unsaved {changeCount === 1 ? "change" : "changes"}
          </span>
          <span className="grow" />
          <button type="button" className="btn btn-ghost" onClick={() => setDraft(saved)} disabled={saving}>
            Discard
          </button>
          <button type="button" className="btn btn-primary" onClick={save} disabled={saving || errors.length > 0}>
            {saving ? "Saving…" : "Save"}
          </button>
        </div>
      ) : null}
    </div>
  );
}
