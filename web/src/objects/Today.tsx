import { TodayDash } from "./Strips";
import { useState } from "react";
import type { ReactNode } from "react";
import { invalidate, send, useGet } from "../api";
import { relative } from "../format";
import { go } from "../route";
import { toast } from "../store";
import type { Application, Stats, Today as TodayData, TodayInterview } from "../types";
import { Button } from "../ui/Button";
import { Empty } from "../ui/Empty";
import { Score } from "../ui/Score";
import { Status } from "../ui/Status";

const DAY = 86_400_000;

function openApplication(item: Application): void {
  go({ open: { kind: "application", id: String(item.id) } });
}

function openJob(jobId: string): void {
  go({ open: { kind: "job", id: jobId } });
}

function isPast(value: string | null): boolean {
  return value !== null && new Date(value).getTime() < Date.now();
}

function snooze(item: Application, days: number): void {
  const at = new Date(Date.now() + days * DAY).toISOString();
  void send("PATCH", `/api/applications/${item.id}`, { next_action_at: at })
    .then(() => {
      invalidate("/api/applications");
      invalidate("/api/today");
      toast(`Snoozed by ${days === 7 ? "1 week" : `${days} day${days === 1 ? "" : "s"}`}`);
    })
    .catch(() => undefined);
}

function markApplied(item: Application): void {
  void send("PATCH", `/api/applications/${item.id}`, { status: "applied", note: "Submitted from Today" })
    .then(() => {
      invalidate("/api/applications");
      invalidate("/api/today");
      toast(`Marked ${item.company ?? item.title} as applied`);
    })
    .catch(() => undefined);
}

function Section({
  title,
  count,
  empty,
  wide,
  children,
}: {
  title: string;
  count: number;
  empty: string;
  wide?: boolean;
  children: ReactNode;
}): ReactNode {
  return (
    <section className={`today-sec${wide ? " today-wide" : ""}`}>
      <h2 className="today-sec-head">
        {title}
        <span className="today-count">{count}</span>
      </h2>
      {count === 0 ? <p className="today-none">{empty}</p> : children}
    </section>
  );
}

export function Today() {
  const today = useGet<TodayData>("/api/today");
  const stats = useGet<Stats>("/api/stats");
  const [busy, setBusy] = useState(false);
  const data = today.data;

  const runTrawl = () => {
    setBusy(true);
    void send("POST", "/api/trawl/run")
      .then(() => {
        invalidate("/api/today");
        invalidate("/api/stats");
        toast("Trawl started");
      })
      .catch(() => undefined)
      .finally(() => setBusy(false));
  };

  if (!data) {
    return (
      <div className="today">
        {today.error ? (
          <div className="verror" role="alert">
            {today.error}
          </div>
        ) : (
          <div className="vloading">{today.loading ? "Loading today…" : "Nothing loaded."}</div>
        )}
      </div>
    );
  }

  const empty =
    data.ready.length + data.due.length + data.interviews.length + data.new_shortlist.length + data.closed_postings.length === 0;

  return (
    <div className="today">
      <TodayDash today={data} />

      {empty && (stats.data?.total_open ?? 0) > 0 ? (
        <Empty
          title="Nothing due today"
          hint="Shortlist the jobs worth applying to. Follow-ups, interviews and new shortlist picks show up here."
          action={
            <div className="today-actions">
              <Button variant="primary" onClick={() => go({ object: "jobs", view: undefined, filters: {} })}>
                Review jobs
              </Button>
            </div>
          }
        />
      ) : empty ? (
        <Empty
          title="Your inbox is empty"
          hint="Run a trawl to find jobs, then fill in your profile so match can score them."
          action={
            <div className="today-actions">
              <Button variant="primary" disabled={busy} onClick={runTrawl}>
                {busy ? "Starting…" : "Run trawl"}
              </Button>
              <Button onClick={() => go({ object: "profile", view: undefined, filters: {} })}>
                Fill in profile
              </Button>
            </div>
          }
        />
      ) : (
        <div className="today-grid">
          {data.ready.length ? (
            <Section title="Ready to submit" count={data.ready.length} empty="" wide>
              <ul className="today-list">
                {data.ready.map((item) => (
                  <li className="today-item" key={item.id}>
                    <button type="button" className="today-main" onClick={() => openApplication(item)}>
                      <span className="today-line">
                        <span className="cell-strong today-ellipsis">{item.title}</span>
                        <span className="muted today-ellipsis">{item.company ?? "—"}</span>
                      </span>
                      <span className="today-meta">
                        {item.document_ids.length
                          ? `${item.document_ids.length} document${item.document_ids.length === 1 ? "" : "s"} attached`
                          : "No documents attached"}
                        {` · drafted ${relative(item.created_at)}`}
                      </span>
                    </button>
                    <span className="today-snooze">
                      {item.url ? (
                        <a className="btn today-snooze-btn" href={item.url} target="_blank" rel="noreferrer">
                          Open posting
                        </a>
                      ) : null}
                      <button type="button" className="btn today-snooze-btn" onClick={() => markApplied(item)}>
                        Mark applied
                      </button>
                    </span>
                  </li>
                ))}
              </ul>
            </Section>
          ) : null}

          <Section
            title="Due"
            count={data.due.length}
            empty="No follow-ups due. Add a next action to an application."
          >
            <ul className="today-list">
              {data.due.map((item) => (
                <li className="today-item" key={item.id}>
                  <button type="button" className="today-main" onClick={() => openApplication(item)}>
                    <span className="today-line">
                      <span className="cell-strong today-ellipsis">{item.title}</span>
                      <span className="muted today-ellipsis">{item.company ?? "—"}</span>
                    </span>
                    <span className={`today-meta${isPast(item.next_action_at) ? " late" : ""}`}>
                      {item.next_action ?? "Follow up"}
                      {item.next_action_at ? ` · ${relative(item.next_action_at)}` : ""}
                    </span>
                  </button>
                  <span className="today-snooze" role="group" aria-label={`Snooze ${item.title}`}>
                    {[1, 3, 7].map((days) => (
                      <button
                        key={days}
                        type="button"
                        className="btn today-snooze-btn"
                        onClick={() => snooze(item, days)}
                      >
                        +{days}d
                      </button>
                    ))}
                  </span>
                </li>
              ))}
            </ul>
          </Section>

          <Section title="Interviews" count={data.interviews.length} empty="No interviews scheduled.">
            <ul className="today-list">
              {data.interviews.map((item) => {
                const interview = item as TodayInterview;
                const note = interview.latest_interview?.data.text;
                const when = interview.latest_interview?.at ?? item.next_action_at;
                return (
                  <li className="today-item" key={item.id}>
                    <button type="button" className="today-main" onClick={() => openApplication(item)}>
                      <span className="today-line">
                        <span className="cell-strong today-ellipsis">{item.title}</span>
                        <span className="muted today-ellipsis">{item.company ?? "—"}</span>
                        <Status status={item.status} />
                      </span>
                      <span className="today-meta">
                        {typeof note === "string" && note ? `${note} · ` : ""}
                        {relative(when) || "No date"}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </Section>

          <Section
            title="New shortlist"
            count={data.new_shortlist.length}
            empty="Nothing new. Run match after the next trawl."
          >
            <ul className="today-list">
              {data.new_shortlist.map((item) => (
                <li className="today-item" key={item.job_id}>
                  <button type="button" className="today-main" onClick={() => openJob(item.job_id)}>
                    <span className="today-line">
                      <Score score={item.score} verdict={item.verdict} />
                      <span className="cell-strong today-ellipsis">{item.title}</span>
                      <span className="muted today-ellipsis">{item.company ?? "—"}</span>
                    </span>
                    <span className="today-summary muted">{item.reasons.summary || "Shortlisted"}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Section>

          <Section
            title="Closed postings"
            count={data.closed_postings.length}
            empty="No postings closed in the last week."
          >
            <ul className="today-list">
              {data.closed_postings.map((item) => (
                <li className="today-item" key={item.id}>
                  <button type="button" className="today-main" onClick={() => openApplication(item)}>
                    <span className="today-line">
                      <span className="cell-strong today-ellipsis">{item.title}</span>
                      <span className="muted today-ellipsis">{item.company ?? "—"}</span>
                      <Status status={item.status} />
                    </span>
                    <span className="today-meta">Closed {relative(item.posting_closed_at)}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Section>
        </div>
      )}
    </div>
  );
}
