import { useGet } from "../api";
import { go } from "../route";
import type { AgentActivity, AppStatus, Insights, SourcesResponse, Stats, Today } from "../types";
import { Icon } from "../ui/Icon";
import { Bars, Big, Card, HBars, Insight, NoData, Pill, pct, shortWeek } from "../ui/Charts";

const FUNNEL: AppStatus[] = ["draft", "applied", "screening", "interview", "final", "offer"];

function label(status: string): string {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

function runBars(runs: SourcesResponse["runs"]) {
  return runs.map((run) => ({
    label: shortWeek(run.started_at.slice(0, 10)),
    value: run.new,
    title: `Run ${run.id}: ${run.new} new, ${run.seen} seen, ${run.gone} gone`,
  }));
}

export function JobsStrip() {
  const insights = useGet<Insights>("/api/insights");
  const jobs = insights.data?.jobs;
  if (!jobs) return null;
  const v = jobs.verdicts;
  return (
    <div className="strip">
      <Card title="Engine score" sub="Open jobs by prefilter score · click a bar to filter">
        <Big value={jobs.total_open.toLocaleString("en-GB")} unit="open">
          <Pill tone="green">{jobs.buckets.filter((b) => b.from >= 70).reduce((s, b) => s + b.count, 0)} score 70+</Pill>
        </Big>
        <Bars
          height={84}
          solid={(i) => i >= 7}
          bars={jobs.buckets.map((b) => ({
            label: String(b.from),
            parts: [
              { value: b.shortlist, tone: "green" },
              { value: Math.max(0, b.count - b.shortlist - b.reject), tone: "blue" },
              { value: b.reject, tone: "muted" },
            ],
            title: `${b.from}–${b.to}: ${b.count} jobs, ${b.shortlist} shortlisted, ${b.reject} rejected`,
          }))}
          onPick={(bar) => go({ filters: { min_score: bar.label }, view: undefined })}
        />
      </Card>
      <Card title="Match verdicts" sub={`${jobs.scored.toLocaleString("en-GB")} evaluated`}>
        <HBars
          rows={[
            { label: "Shortlist", value: v.shortlist, tone: "green", onClick: () => go({ object: "shortlist", view: undefined, filters: {} }) },
            { label: "Later", value: v.later, tone: "blue", faded: true },
            { label: "Reject", value: v.reject, tone: "muted", faded: true },
            { label: "Not rated", value: v.unrated, tone: "muted", faded: true },
          ]}
        />
      </Card>
    </div>
  );
}

export function PipelineStrip() {
  const insights = useGet<Insights>("/api/insights");
  const p = insights.data?.pipeline;
  if (!p) return null;
  const stages = p.stages.filter((s) => FUNNEL.includes(s.status));
  return (
    <div className="strip">
      <Card title="Reply rate" sub={`${p.replied} of ${p.applied} applied got past “applied”`}>
        <Big value={pct(p.reply_rate)} />
        <Bars height={64} bars={p.weekly.map((w) => ({ label: shortWeek(w.week), value: w.applied, title: `${shortWeek(w.week)}: ${w.applied} applied` }))} />
      </Card>
      <Card title="Days in stage" sub="Median time an application sits in each stage">
        {stages.some((s) => s.count > 0) ? (
          <HBars
            rows={stages.map((s) => ({
              label: label(s.status),
              value: s.median_days ?? 0,
              display: s.median_days === null ? "—" : `${s.median_days.toFixed(1)}d`,
              note: `${s.count} now`,
              tone: (s.median_days ?? 0) > 14 ? "amber" : "blue",
              faded: s.count === 0,
              onClick: () => go({ filters: { status: s.status }, view: undefined }),
            }))}
          />
        ) : (
          <NoData>No applications yet.</NoData>
        )}
      </Card>
    </div>
  );
}

export function SourcesStrip({ data }: { data: SourcesResponse | undefined }) {
  if (!data || data.runs.length === 0) return null;
  const counts = { ok: 0, degraded: 0, empty: 0, failing: 0 };
  for (const s of data.sources) counts[s.status] += 1;
  const last = data.runs[data.runs.length - 1];
  return (
    <div className="strip">
      <Card title="New jobs per run" sub={`Last ${data.runs.length} runs`}>
        <Big value={last.new.toLocaleString("en-GB")} unit="new last run">
          <Pill>{last.seen.toLocaleString("en-GB")} seen</Pill>
          {last.gone ? <Pill>{last.gone} gone</Pill> : null}
        </Big>
        <Bars height={72} bars={runBars(data.runs)} />
      </Card>
      <Card title="Source health" sub={`${data.sources.length} sources in the last run`}>
        <HBars
          max={Math.max(1, data.sources.length)}
          rows={[
            { label: "OK", value: counts.ok, tone: "green" },
            { label: "Degraded", value: counts.degraded, tone: "amber" },
            { label: "Empty", value: counts.empty, tone: "amber", faded: true },
            { label: "Failing", value: counts.failing, tone: "red" },
          ]}
        />
      </Card>
    </div>
  );
}

export function TodayDash({ today }: { today: Today }) {
  const stats = useGet<Stats>("/api/stats");
  const sources = useGet<SourcesResponse>("/api/sources");
  const agent = useGet<AgentActivity>("/api/agent", { days: 14 });
  const runs = sources.data?.runs ?? [];
  const last = runs[runs.length - 1];
  const q = agent.data?.queue;
  const waiting = q ? q.drafts + q.documents + q.followups_due : today.ready.length + today.due.length;
  const funnelMax = Math.max(1, ...FUNNEL.map((s) => today.counts[s] ?? 0));

  return (
    <div className="dash-grid today-dash">
      <Card title="Open jobs" sub={last ? "New per trawl run" : "No trawl run yet"}>
        <Big value={(stats.data?.total_open ?? 0).toLocaleString("en-GB")}>
          {last ? <Pill tone="green">+{last.new} last run</Pill> : null}
        </Big>
        {runs.length ? <Bars height={72} bars={runBars(runs)} /> : null}
      </Card>
      <Card
        title="Pipeline"
        sub="Active applications by stage"
        action={
          <button type="button" className="d-link" onClick={() => go({ object: "pipeline", view: undefined, filters: {} })}>
            Open
            <Icon name="chevron" size={14} />
          </button>
        }
      >
        <HBars
          max={funnelMax}
          rows={FUNNEL.map((status) => ({
            label: label(status),
            value: today.counts[status] ?? 0,
            tone: status === "offer" ? "green" : "blue",
            faded: status !== "offer",
            onClick: () => go({ object: "pipeline", view: undefined, filters: { status } }),
          }))}
        />
      </Card>
      <Insight
        title="Agent queue"
        value={waiting}
        unit="waiting for you"
        lede={
          today.ready.length
            ? `${today.ready.length} application${today.ready.length === 1 ? " is" : "s are"} ready to submit.`
            : waiting
              ? "Agents prepared work for your review."
              : "Agents are on it. Nothing needs you right now."
        }
        note={q?.failed_tasks ? `${q.failed_tasks} task${q.failed_tasks === 1 ? "" : "s"} failed and may need a retry.` : undefined}
        cta="Open agent tasks"
        onCta={() => go({ object: "agent", view: undefined, filters: {}, open: undefined })}
      />
    </div>
  );
}
