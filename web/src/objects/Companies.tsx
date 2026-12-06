import { relative, titleCase } from "../format";
import { Chip } from "../ui/Chip";
import { statusLabel, statusTones } from "../ui/Status";
import { View } from "../view/View";
import { initial } from "../view/columns";
import type { ObjectDef } from "../view/useView";
import type { AppStatus, CompanyRow } from "../types";

const STATUS_ORDER: AppStatus[] = [
  "draft",
  "applied",
  "screening",
  "interview",
  "final",
  "offer",
  "accepted",
  "rejected",
  "withdrawn",
  "ghosted",
];

function Applications({ counts }: { counts: Record<string, number> }) {
  const entries = Object.entries(counts).filter(([, count]) => count > 0);
  if (entries.length === 0) return <span className="muted">—</span>;
  entries.sort(([a], [b]) => {
    const left = STATUS_ORDER.indexOf(a as AppStatus);
    const right = STATUS_ORDER.indexOf(b as AppStatus);
    return (left < 0 ? 99 : left) - (right < 0 ? 99 : right);
  });
  return (
    <span className="chips">
      {entries.map(([status, count]) => (
        <Chip key={status} tone={statusTones[status as AppStatus] ?? "neutral"}>
          {statusLabel(status as AppStatus) ?? titleCase(status)} {count}
        </Chip>
      ))}
    </span>
  );
}

const companiesDef: ObjectDef<CompanyRow> = {
  id: "companies",
  endpoint: "/api/companies",
  rowKey: (row) => row.name,
  openKind: "company",
  defaultColumns: ["name", "open_jobs", "applications", "contacts", "last_activity"],
  columns: [
    {
      id: "name",
      label: "Company",
      width: 230,
      sort: "name",
      render: (row) => (
        <span className="co">
          <span className="av">{initial(row.name)}</span>
          <span className="cell-strong">{row.name}</span>
        </span>
      ),
    },
    {
      id: "open_jobs",
      label: "Open jobs",
      width: 90,
      align: "right",
      render: (row) => <span className="num">{row.open_jobs}</span>,
    },
    {
      id: "applications",
      label: "Applications",
      width: 260,
      render: (row) => <Applications counts={row.applications ?? {}} />,
    },
    {
      id: "contacts",
      label: "Contacts",
      width: 90,
      align: "right",
      render: (row) => <span className="num">{row.contacts}</span>,
    },
    {
      id: "last_activity",
      label: "Last activity",
      width: 120,
      align: "right",
      render: (row) => <span className="muted">{relative(row.last_activity) || "—"}</span>,
    },
  ],
  filters: [
    { key: "q", label: "Search", type: "text" },
    {
      key: "filter",
      label: "Show",
      type: "enum",
      options: [
        { value: "applied", label: "Applied to" },
        { value: "hiring", label: "Hiring now" },
      ],
    },
  ],
  sorts: [{ id: "name", label: "Name" }],
};

export function Companies() {
  return <View def={companiesDef} />;
}
