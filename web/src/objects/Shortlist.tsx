import { invalidate, send } from "../api";
import { relative } from "../format";
import { dismissToast, toast } from "../store";
import { Chip } from "../ui/Chip";
import { Icon } from "../ui/Icon";
import { Status } from "../ui/Status";
import { VERDICT_LABEL, VERDICT_TONE } from "../ui/Score";
import { View } from "../view/View";
import { CompanyAvatar } from "../ui/CompanyAvatar";
import { scoreTone } from "../view/columns";
import type { ObjectDef } from "../view/useView";
import type { ShortlistRow } from "../types";

async function runBulk(
  rows: ShortlistRow[],
  label: string,
  run: (row: ShortlistRow) => Promise<unknown>,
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

function finishBulk(label: string, rows: ShortlistRow[], failed: number): void {
  const done = rows.length - failed;
  if (failed === 0) toast(`${label}: ${done} done`);
  else toast(`${label}: ${done} done, ${failed} failed`, "error");
}

const shortlistDef: ObjectDef<ShortlistRow> = {
  id: "shortlist",
  endpoint: "/api/shortlist",
  rowKey: (row) => row.job_id,
  openKind: "job",
  defaultColumns: ["score", "title", "company", "summary", "verdict", "resume", "status", "updated"],
  columns: [
    {
      id: "score",
      label: "Score",
      width: 80,
      align: "right",
      render: (row) =>
        row.score === null ? (
          <span className="muted">—</span>
        ) : (
          <span className={`score ${scoreTone(row.score)}`}>{row.score.toFixed(1)}</span>
        ),
    },
    {
      id: "title",
      label: "Title",
      width: 290,
      render: (row) => <span className="cell-strong">{row.title}</span>,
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
      id: "summary",
      label: "Summary",
      width: 340,
      render: (row) => (
        <span className="summary" title={row.reasons.summary}>
          {row.reasons.summary || "—"}
        </span>
      ),
    },
    {
      id: "verdict",
      label: "Verdict",
      width: 110,
      render: (row) => <Chip tone={VERDICT_TONE[row.verdict]}>{VERDICT_LABEL[row.verdict]}</Chip>,
    },
    {
      id: "resume",
      label: "Resume",
      width: 80,
      align: "right",
      render: (row) =>
        row.has_resume ? (
          <span className="d-ok" title="Resume ready" aria-label="Resume ready">
            <Icon name="check" size={14} />
          </span>
        ) : (
          <span className="muted" title="No resume yet">
            –
          </span>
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
      id: "updated",
      label: "Updated",
      width: 100,
      align: "right",
      render: (row) => <span className="muted">{relative(row.updated_at)}</span>,
    },
  ],
  filters: [
    {
      key: "verdict",
      label: "Verdict",
      type: "enum",
      options: [
        { value: "shortlist", label: "Shortlist" },
        { value: "later", label: "Later" },
        { value: "reject", label: "Reject" },
      ],
    },
    { key: "min_score", label: "Min score", type: "number" },
    { key: "stale", label: "Stale", type: "bool" },
    { key: "has_application", label: "Has application", type: "bool" },
    { key: "has_resume", label: "Has resume", type: "bool" },
  ],
  sorts: [{ id: "score", label: "Score" }],
  bulk: [
    {
      id: "tailor",
      label: "Tailor resume",
      run: async (rows) => {
        const failed = await runBulk(rows, "Tailoring", (row) =>
          send("POST", `/api/jobs/${encodeURIComponent(row.job_id)}/tailor`, { kind: "resume" }),
        );
        invalidate("/api/documents");
        invalidate("/api/jobs");
        invalidate("/api/timeline");
        finishBulk("Queued resumes", rows, failed);
      },
    },
    {
      id: "reject",
      label: "Reject",
      run: async (rows) => {
        const failed = await runBulk(rows, "Rejecting", (row) =>
          send("POST", "/api/verdict", { job_ids: [row.job_id], verdict: "reject" }),
        );
        invalidate("/api/jobs");
        invalidate("/api/shortlist");
        invalidate("/api/today");
        finishBulk("Rejected", rows, failed);
      },
    },
    {
      id: "apply",
      label: "Create applications",
      run: async (rows) => {
        const candidates = rows.filter((row) => !row.has_application);
        const skipped = rows.length - candidates.length;
        const failed = await runBulk(candidates, "Creating applications", (row) =>
          send("POST", "/api/applications", { job_id: row.job_id, status: "draft" }),
        );
        invalidate("/api/applications");
        invalidate("/api/jobs");
        invalidate("/api/shortlist");
        invalidate("/api/today");
        if (candidates.length === 0) {
          toast("Every selected job already has an application");
          return;
        }
        const done = candidates.length - failed;
        if (failed === 0) {
          toast(`${done} application${done === 1 ? "" : "s"} created${skipped ? `, ${skipped} skipped` : ""}`);
        } else {
          toast(`${done} created, ${failed} failed`, "error");
        }
      },
    },
  ],
};

export function Shortlist() {
  return <View def={shortlistDef} />;
}
