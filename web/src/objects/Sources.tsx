import { SourcesStrip } from "./Strips";
import { useGet } from "../api";
import { relative, titleCase } from "../format";
import { Chip } from "../ui/Chip";
import type { SourceHealth, SourcesResponse } from "../types";

type Tone = "good" | "warn" | "bad";

type Row = {
  name: string;
  tone: Tone;
  label: string;
  jobs: number;
  runs: number;
  lastRun: string | null;
  error: string | null;
  values: number[];
};

function statusOf(source: SourceHealth): { tone: Tone; label: string } {
  const status = source.status;
  if (status === "ok") return { tone: "good", label: "OK" };
  if (status === "failing") return { tone: "bad", label: "Failing" };
  return { tone: "warn", label: titleCase(status) };
}

function normalize(source: SourceHealth, lastRun: string | null): Row {
  const status = statusOf(source);
  const error = source.last_error ?? (source.status === "failing" ? "Unknown error" : null);
  return {
    name: source.source,
    tone: status.tone,
    label: status.label,
    jobs: source.last_count,
    runs: source.history.length,
    lastRun,
    error: error && error.trim() ? error.trim() : null,
    values: source.history,
  };
}

function Sparkline({ values, bad }: { values: number[]; bad: boolean }) {
  const width = 96;
  const height = 22;
  const className = `spark${bad ? " spark-bad" : ""}`;

  if (values.length === 0) {
    return (
      <svg className={className} width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label="No run history">
        <line x1="1" y1={height / 2} x2={width - 1} y2={height / 2} strokeDasharray="2 3" />
      </svg>
    );
  }

  const max = Math.max(...values, 1);
  const step = values.length > 1 ? (width - 2) / (values.length - 1) : 0;
  const points = values
    .map((value, index) => {
      const x = values.length === 1 ? width / 2 : 1 + index * step;
      const y = height - 2 - (value / max) * (height - 4);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <svg className={className} width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`Last ${values.length} runs`}>
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

export function Sources() {
  const sources = useGet<SourcesResponse>("/api/sources");
  const data = sources.data;
  const latest = data && data.runs.length > 0 ? data.runs[data.runs.length - 1] : null;
  const runCount = data?.runs.length;
  const lastRun = latest ? latest.finished_at ?? latest.started_at : null;
  const rows = (data?.sources ?? []).map((source) => normalize(source, lastRun));

  return (
    <div className="objpage">
      <div className="objbar">
        <span className="vcount">{rows.length} sources</span>
        {runCount !== undefined ? <span className="muted">{runCount} runs</span> : null}
        {lastRun ? <span className="muted">last run {relative(lastRun)}</span> : null}
      </div>

      <div className="objscroll">
        <SourcesStrip data={data} />
        {sources.error ? <div className="verror">{sources.error}</div> : null}
        <table className="otable" aria-label="Sources">
          <thead>
            <tr>
              <th>Source</th>
              <th>Status</th>
              <th className="num">Jobs</th>
              <th className="num">Runs</th>
              <th>Last run</th>
              <th>Last error</th>
              <th>History</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.name}>
                <td>
                  <span className="cell-strong">{row.name}</span>
                </td>
                <td>
                  <Chip tone={row.tone}>{row.label}</Chip>
                </td>
                <td className="num">{row.jobs}</td>
                <td className="num muted">{row.runs}</td>
                <td className="muted">{relative(row.lastRun) || "—"}</td>
                <td className="source-error" title={row.error ?? undefined}>
                  {row.error ? <span className="err-text">{row.error}</span> : <span className="muted">—</span>}
                </td>
                <td>
                  <Sparkline values={row.values} bad={row.tone === "bad"} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {sources.loading && rows.length === 0 ? <div className="vload">Loading sources…</div> : null}
        {!sources.loading && rows.length === 0 ? <div className="vempty">No sources reported.</div> : null}
      </div>
    </div>
  );
}
