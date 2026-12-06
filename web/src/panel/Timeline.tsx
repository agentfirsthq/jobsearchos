import { useState } from "react";
import { invalidate, send, useGet } from "../api";
import { relative } from "../format";
import type { Actor, TimelineEntry } from "../types";
import { Icon } from "../ui/Icon";

const ACTOR: Record<Actor, { icon: string; label: string }> = {
  you: { icon: "profile", label: "You" },
  agent: { icon: "agent", label: "Agent" },
  system: { icon: "sources", label: "System" },
};

const TYPES = [
  { value: "note", label: "Note" },
  { value: "email", label: "Email" },
  { value: "call", label: "Call" },
  { value: "interview", label: "Interview" },
];

export function Timeline({ applicationId, jobId }: { applicationId?: number; jobId?: string }) {
  const params =
    applicationId !== undefined ? { application_id: applicationId } : jobId ? { job_id: jobId } : undefined;
  const path = applicationId !== undefined || jobId ? "/api/timeline" : null;
  const timeline = useGet<TimelineEntry[]>(path, params);
  const [type, setType] = useState("note");
  const [text, setText] = useState("");

  const entries = (timeline.data ?? []).slice().sort((a, b) => b.at.localeCompare(a.at));

  const log = () => {
    if (applicationId === undefined || !text.trim()) return;
    const body = { type, text: text.trim() };
    setText("");
    void send("POST", `/api/applications/${applicationId}/log`, body)
      .then(() => {
        invalidate("/api/timeline");
        invalidate("/api/applications");
        invalidate("/api/today");
        timeline.reload();
      })
      .catch(() => undefined);
  };

  return (
    <div className="timeline">
      {applicationId !== undefined ? (
        <form
          className="composer"
          onSubmit={(event) => {
            event.preventDefault();
            log();
          }}
        >
          <select value={type} onChange={(event) => setType(event.target.value)} aria-label="Entry type">
            {TYPES.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
          <input
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Log a note, email, call or interview…"
            aria-label="Timeline entry"
          />
          <button type="submit" className="btn" disabled={!text.trim()}>
            Log
          </button>
        </form>
      ) : null}

      {timeline.error ? <div className="panel-error">{timeline.error}</div> : null}
      {entries.length === 0 ? (
        <p className="muted">{timeline.loading ? "Loading timeline…" : "No activity yet."}</p>
      ) : (
        <ol className="tl-list">
          {entries.map((entry, index) => {
            const actor = ACTOR[entry.actor] ?? ACTOR.system;
            return (
              <li className={`tl-entry tl-${entry.actor}`} key={`${entry.at}-${entry.kind}-${index}`}>
                <span className="tl-icon" title={actor.label}>
                  <Icon name={actor.icon} size={14} />
                </span>
                <span className="tl-title">{entry.title}</span>
                <time className="muted" dateTime={entry.at}>
                  {relative(entry.at)}
                </time>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
