import { JobsSummary } from "./Strips";
import { invalidate, send } from "../api";
import { ghostLabels, relative, salary } from "../format";
import { dismissToast, toast } from "../store";
import { Chip } from "../ui/Chip";
import { Status } from "../ui/Status";
import { VERDICT_LABEL, VERDICT_TONE } from "../ui/Score";
import { View } from "../view/View";
import { CompanyAvatar } from "../ui/CompanyAvatar";
import { scoreTone } from "../view/columns";
import type { ObjectDef } from "../view/useView";
import type { JobRow } from "../types";


async function runBulk(
  rows: JobRow[],
  label: string,
  run: (row: JobRow) => Promise<unknown>,
): Promise<number> {
  let failed = 0;
  let progress: number | undefined;
  for (let index = 0; index < rows.length; index += 1) {
    const step = index + 1;
    if (step === 1 || step === rows.length || step % 5 === 0) {
      progress = toast(`${label} ${step}/${rows.length}…`, "info", progress);
    }
    try {
      await run(rows[index]);
    } catch {
      failed += 1;
    }
  }
  if (progress !== undefined) dismissToast(progress);
  return failed;
}

function finishBulk(label: string, rows: JobRow[], failed: number): void {
  const done = rows.length - failed;
  if (failed === 0) toast(`${label}: ${done} done`);
  else toast(`${label}: ${done} done, ${failed} failed`, "error");
}

const jobsDef: ObjectDef<JobRow> = {
  id: "jobs",
  endpoint: "/api/jobs",
  rowKey: (row) => row.id,
  openKind: "job",
  defaultColumns: [
    "title",
    "company",
    "location",
    "remote",
    "salary",
    "score",
    "match",
    "status",
    "posted",
    "source",
  ],
  columns: [
    {
      id: "title",
      label: "Title",
      width: 300,
      sort: "new",
      render: (row) => {
        return (
          <span className="cell-strong">
            {row.is_new ? <span className="new-dot" role="img" aria-label="New" /> : null}
            {row.title}
            {row.ghost.length > 0 ? (
              <span className="badge ghost-badge" title={`Ghost signal: ${ghostLabels(row.ghost)}`}>
                Ghost
              </span>
            ) : null}
          </span>
        );
      },
    },
    {
      id: "company",
      label: "Company",
      width: 170,
      render: (row) => (
        <span className="co">
          <CompanyAvatar name={row.company} />
          {row.company ?? "—"}
        </span>
      ),
    },
    {
      id: "location",
      label: "Location",
      width: 150,
      render: (row) => <span className="muted">{row.location ?? "—"}</span>,
    },
    {
      id: "remote",
      label: "Remote",
      width: 110,
      render: (row) =>
        row.remote_type === "unknown" ? (
          <span className="muted">—</span>
        ) : (
          <span className="muted">{row.remote_type === "fully_remote" ? "Fully remote" : row.remote_type}</span>
        ),
    },
    {
      id: "salary",
      label: "Salary",
      width: 130,
      align: "right",
      render: (row) => salary(row.salary_min, row.salary_max, row.salary_currency) || "—",
    },
    {
      id: "score",
      label: "Score",
      width: 80,
      align: "right",
      render: (row) =>
        row.score === null ? <span className="muted">—</span> : <span className="muted">{row.score}</span>,
    },
    {
      id: "match",
      label: "Match",
      width: 140,
      render: (row) =>
        row.match ? (
          <span className="score-line">
            {row.match.score === null ? null : (
              <span className={`score ${scoreTone(row.match.score)}`}>{row.match.score.toFixed(1)}</span>
            )}
            <Chip tone={VERDICT_TONE[row.match.verdict]}>{VERDICT_LABEL[row.match.verdict]}</Chip>
          </span>
        ) : (
          <span className="muted">—</span>
        ),
    },
    {
      id: "status",
      label: "Status",
      width: 120,
      render: (row) =>
        row.application ? (
          <Status status={row.application.status} />
        ) : (
          <span className="muted">—</span>
        ),
    },
    {
      id: "posted",
      label: "Posted",
      width: 100,
      align: "right",
      render: (row) => <span className="muted">{relative(row.posted_at) || "—"}</span>,
    },
    {
      id: "source",
      label: "Source",
      width: 110,
      render: (row) => <span className="muted">{row.source}</span>,
    },
  ],
  filters: [
    { key: "q", label: "Search", type: "text" },
    {
      key: "remote",
      label: "Remote",
      type: "enum",
      options: [
        { value: "fully_remote", label: "Fully remote" },
        { value: "hybrid", label: "Hybrid" },
        { value: "onsite", label: "Onsite" },
        { value: "unknown", label: "Unknown" },
      ],
    },
    { key: "country", label: "Country", type: "enum", optionsFrom: { path: "/api/stats", field: "countries" } },
    { key: "source", label: "Source", type: "enum", optionsFrom: { path: "/api/stats", field: "source_names" } },
    { key: "skill", label: "Skill", type: "text" },
    {
      key: "days",
      label: "Seen within",
      type: "number",
      presets: [
        { value: "1", label: "24 hours" },
        { value: "3", label: "3 days" },
        { value: "7", label: "1 week" },
        { value: "14", label: "2 weeks" },
        { value: "30", label: "30 days" },
      ],
    },
    { key: "new_only", label: "New since last run", type: "bool" },
    { key: "hide_ghost", label: "Hide ghosts", type: "bool" },
    { key: "include_closed", label: "Include closed", type: "bool" },
    {
      key: "min_score",
      label: "Min score",
      type: "number",
      presets: ["50", "60", "70", "80"].map((value) => ({ value, label: `${value}+` })),
    },
  ],
  quick: [
    { key: "min_score", value: "70", label: "Score 70+" },
    { key: "remote", value: "fully_remote", label: "Fully remote" },
    { key: "days", value: "7", label: "7 days" },
    { key: "new_only", value: "true", label: "New" },
    { key: "hide_ghost", value: "true", label: "Hide ghosts" },
  ],
  summary: () => <JobsSummary />,
  sorts: [
    { id: "relevance", label: "Best match" },
    { id: "new", label: "Newest" },
    { id: "score", label: "Score" },
  ],
  bulk: [
    {
      id: "shortlist",
      label: "Shortlist",
      run: async (rows) => {
        const failed = await runBulk(rows, "Shortlisting", (row) =>
          send("POST", "/api/verdict", { job_ids: [row.id], verdict: "shortlist" }),
        );
        invalidate("/api/jobs");
        invalidate("/api/shortlist");
        invalidate("/api/today");
        finishBulk("Shortlisted", rows, failed);
      },
    },
    {
      id: "reject",
      label: "Reject",
      run: async (rows) => {
        const failed = await runBulk(rows, "Rejecting", (row) =>
          send("POST", "/api/verdict", { job_ids: [row.id], verdict: "reject" }),
        );
        invalidate("/api/jobs");
        invalidate("/api/shortlist");
        invalidate("/api/today");
        finishBulk("Rejected", rows, failed);
      },
    },
    {
      id: "evaluate",
      label: "Evaluate",
      run: async (rows) => {
        const failed = await runBulk(rows, "Evaluating", (row) =>
          send("POST", `/api/jobs/${encodeURIComponent(row.id)}/evaluate`),
        );
        invalidate("/api/jobs");
        invalidate("/api/shortlist");
        invalidate("/api/today");
        finishBulk("Evaluated", rows, failed);
      },
    },
  ],
};

export function Jobs() {
  return (
    <div className="objpage">
      <View def={jobsDef} />
    </div>
  );
}
