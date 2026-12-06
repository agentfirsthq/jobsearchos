import { PipelineStrip } from "./Strips";
import { invalidate, send } from "../api";
import { relative, shortDate } from "../format";
import { Status } from "../ui/Status";
import { View } from "../view/View";
import { initial } from "../view/columns";
import type { ObjectDef } from "../view/useView";
import type { Application, AppStatus } from "../types";

const DAY = 86_400_000;

function daysIn(value: string): number {
  const at = new Date(value).getTime();
  if (Number.isNaN(at)) return 0;
  return Math.max(0, Math.floor((Date.now() - at) / DAY));
}

const pipelineDef: ObjectDef<Application> = {
  id: "pipeline",
  endpoint: "/api/applications",
  rowKey: (row) => String(row.id),
  openKind: "application",
  defaultColumns: ["title", "company", "status", "next_action", "next_action_at", "updated"],
  columns: [
    {
      id: "title",
      label: "Title",
      width: 300,
      render: (row) => <span className="cell-strong">{row.title}</span>,
    },
    {
      id: "company",
      label: "Company",
      width: 170,
      render: (row) => (
        <span className="co">
          <span className="av">{initial(row.company ?? "?")}</span>
          {row.company ?? "—"}
        </span>
      ),
    },
    {
      id: "status",
      label: "Status",
      width: 150,
      render: (row) => (
        <span className="status-cell">
          <Status status={row.status} />
          <span className="status-age" title="Days in this status">
            {daysIn(row.updated_at)}d
          </span>
        </span>
      ),
    },
    {
      id: "next_action",
      label: "Next action",
      width: 200,
      render: (row) => {
        const at = row.next_action_at;
        const past = at !== null && new Date(at).getTime() < Date.now();
        const text = row.next_action ?? (at ? "Follow up" : "");
        if (!text) return <span className="muted">—</span>;
        return (
          <span className={past ? "due-late" : undefined}>
            {text}
            {at ? ` · ${relative(at)}` : ""}
          </span>
        );
      },
    },
    {
      id: "next_action_at",
      label: "Next at",
      width: 100,
      align: "right",
      render: (row) => <span className="muted">{shortDate(row.next_action_at) || "—"}</span>,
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
      key: "status",
      label: "Status",
      type: "enum",
      options: [
        { value: "active", label: "Active" },
        { value: "applied,screening", label: "Applied + screening" },
        { value: "accepted,rejected,withdrawn,ghosted", label: "Terminal" },
        { value: "draft", label: "Draft" },
        { value: "applied", label: "Applied" },
        { value: "screening", label: "Screening" },
        { value: "interview", label: "Interview" },
        { value: "final", label: "Final" },
        { value: "offer", label: "Offer" },
        { value: "accepted", label: "Accepted" },
        { value: "rejected", label: "Rejected" },
        { value: "withdrawn", label: "Withdrawn" },
        { value: "ghosted", label: "Ghosted" },
        { value: "all", label: "All" },
      ],
    },
    { key: "company", label: "Company", type: "text" },
  ],
  sorts: [
    { id: "next_action", label: "Next action" },
    { id: "updated", label: "Updated" },
  ],
  board: {
    field: "status",
    columns: [
      { value: "draft", label: "Draft" },
      { value: "applied", label: "Applied" },
      { value: "screening", label: "Screening" },
      { value: "interview", label: "Interview" },
      { value: "final", label: "Final" },
      { value: "offer", label: "Offer" },
    ],
    onDrop: async (row, value) => {
      await send("PATCH", `/api/applications/${row.id}`, { status: value as AppStatus });
      invalidate("/api/applications");
      invalidate("/api/today");
      invalidate("/api/timeline");
    },
  },
};

export function Pipeline() {
  return (
    <div className="objpage">
      <PipelineStrip />
      <View def={pipelineDef} />
    </div>
  );
}
