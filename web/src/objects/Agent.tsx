import { useGet } from "../api";
import { relative, titleCase } from "../format";
import { go } from "../route";
import type { AgentActivity } from "../types";
import { Bars, Big, Card, HBars, Insight, NoData, Pill, shortWeek } from "../ui/Charts";

type Entry = AgentActivity["recent"][number];

function openRef(entry: Entry) {
  const ref = entry.ref;
  if (!ref || ref.kind === "task") return;
  go({ open: { kind: ref.kind, id: String(ref.id) }, tab: undefined });
}

export function Agent() {
  const agent = useGet<AgentActivity>("/api/agent", { days: 14 });
  const data = agent.data;

  if (!data) {
    return <div className="dash">{agent.error ? <div className="verror">{agent.error}</div> : <div className="vloading">Loading agent activity…</div>}</div>;
  }

  const q = data.queue;
  const waiting = q.drafts + q.documents + q.followups_due;
  const done = data.days.reduce((sum, d) => sum + d.done, 0);
  const failed = data.days.reduce((sum, d) => sum + d.failed, 0);

  return (
    <div className="dash">
      <div className="dash-grid agent-grid">
        <Insight
          title="Needs your approval"
          value={waiting}
          unit={waiting === 1 ? "item" : "items"}
          lede={
            waiting
              ? "Agents prepared work only you can sign off."
              : "Nothing waits for you. Agents keep trawling and scoring."
          }
          note="Agents never submit applications. They draft, tailor and remind; you approve and send."
          cta={q.drafts ? "Review drafts" : q.documents ? "Review documents" : undefined}
          onCta={() => go({ object: q.drafts ? "today" : "documents", view: undefined, filters: {}, open: undefined })}
        />

        <Card title="Approval queue" sub="What agents handed to you">
          <HBars
            rows={[
              { label: "Draft applications", value: q.drafts, tone: "blue", onClick: () => go({ object: "pipeline", view: undefined, filters: { status: "draft" } }) },
              { label: "Documents to review", value: q.documents, tone: "blue", onClick: () => go({ object: "documents", view: undefined, filters: {} }) },
              { label: "Follow-ups due", value: q.followups_due, tone: "amber", onClick: () => go({ object: "today", view: undefined, filters: {} }) },
              { label: "Failed tasks", value: q.failed_tasks, tone: "red" },
            ]}
          />
        </Card>

        <Card title="Agent runs" sub={`Tasks per day, last ${data.days.length} days`}>
          <Big value={done.toLocaleString("en-GB")} unit="done">
            {failed ? <Pill tone="red">{failed} failed</Pill> : <Pill tone="green">no failures</Pill>}
          </Big>
          <Bars
            bars={data.days.map((d) => ({
              label: shortWeek(d.day),
              parts: [
                { value: d.done, tone: "blue" },
                { value: d.other, tone: "muted" },
                { value: d.failed, tone: "red" },
              ],
              title: `${shortWeek(d.day)}: ${d.done} done, ${d.failed} failed, ${d.other} other`,
            }))}
          />
        </Card>

        <Card title="By task" sub="All time">
          {data.by_kind.length ? (
            <HBars
              rows={data.by_kind.map((k) => ({
                label: titleCase(k.kind.replace(/_/g, " ")),
                value: k.count,
                note: k.failed ? `${k.failed} failed` : undefined,
                              }))}
            />
          ) : (
            <NoData>No tasks have run yet.</NoData>
          )}
        </Card>

        <Card title="Activity log" sub="Agents, system and you, newest first" className="dash-span2">
          {data.recent.length ? (
            <ul className="d-log">
              {data.recent.map((entry, i) => (
                <li key={i}>
                  <button type="button" className="d-logrow" onClick={() => openRef(entry)} disabled={!entry.ref || entry.ref.kind === "task"}>
                    <span className={`d-actor d-actor-${entry.actor}`}>{entry.actor}</span>
                    <span className="d-logtext">
                      <b>{entry.title}</b>
                      <small>
                        {titleCase(entry.kind.replace(/_/g, " "))}
                        {entry.status ? ` · ${entry.status}` : ""}
                      </small>
                    </span>
                    <time className="muted">{relative(entry.at)}</time>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <NoData>No activity yet.</NoData>
          )}
        </Card>
      </div>
    </div>
  );
}
