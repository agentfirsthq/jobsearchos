import { dateTime, relative, titleCase } from "../format";
import { Icon } from "../ui/Icon";
import { View } from "../view/View";
import type { ObjectDef } from "../view/useView";
import type { Document } from "../types";

function pdfHref(document: Document): string | null {
  if (document.pdf_url) return document.pdf_url;
  if (document.pdf_path) return `/api/documents/${document.id}/pdf`;
  return null;
}

const documentsDef: ObjectDef<Document> = {
  id: "documents",
  endpoint: "/api/documents",
  rowKey: (row) => String(row.id),
  openKind: "document",
  defaultColumns: ["job", "kind", "version", "origin", "created", "pdf"],
  columns: [
    { id: "job", label: "Job", width: 220, render: (row) => <span className="cell-strong">{row.job_id}</span> },
    {
      id: "kind",
      label: "Kind",
      width: 120,
      render: (row) => (row.kind === "resume" ? "Resume" : "Cover letter"),
    },
    { id: "version", label: "Version", width: 80, align: "right", render: (row) => `v${row.version}` },
    {
      id: "origin",
      label: "Origin",
      width: 110,
      render: (row) => <span className="muted">{titleCase(row.origin)}</span>,
    },
    {
      id: "created",
      label: "Created",
      width: 130,
      sort: "created",
      render: (row) => <span title={dateTime(row.created_at)}>{relative(row.created_at)}</span>,
    },
    {
      id: "pdf",
      label: "PDF",
      width: 80,
      render: (row) => {
        const href = pdfHref(row);
        return href ? (
          <a className="pdf-link" href={href} target="_blank" rel="noreferrer" onClick={(event) => event.stopPropagation()}>
            PDF <Icon name="external" size={12} />
          </a>
        ) : (
          <span className="muted">—</span>
        );
      },
    },
  ],
  filters: [
    {
      key: "kind",
      label: "Kind",
      type: "enum",
      options: [
        { value: "resume", label: "Resume" },
        { value: "cover_letter", label: "Cover letter" },
      ],
    },
    { key: "job_id", label: "Job id", type: "text" },
  ],
  sorts: [{ id: "created", label: "Created" }],
};

export function Documents() {
  return <View def={documentsDef} />;
}
