import { useEffect, useRef, useState } from "react";
import { get, invalidate, send, useGet, waitTask } from "../../api";
import { dateTime, relative, titleCase } from "../../format";
import type { Document, Paged, Task } from "../../types";

const KINDS: { id: "resume" | "cover_letter"; label: string }[] = [
  { id: "resume", label: "Resume" },
  { id: "cover_letter", label: "Cover letter" },
];

type Editing = { id: number; text: string; loading: boolean; saving: boolean };

function pdfHref(document: Document): string | null {
  if (document.pdf_url) return document.pdf_url;
  if (document.pdf_path) return `/api/documents/${document.id}/pdf`;
  return null;
}

export function Documents({ jobId }: { jobId: string }) {
  const documents = useGet<Paged<Document>>(jobId ? "/api/documents" : null, { job_id: jobId, limit: 200 });
  const [editing, setEditing] = useState<Editing | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const stop = useRef<(() => void) | null>(null);

  useEffect(
    () => () => {
      stop.current?.();
    },
    [],
  );

  const docs = documents.data?.items ?? [];

  const latestOf = (kind: "resume" | "cover_letter"): Document | undefined =>
    docs
      .filter((document) => document.kind === kind)
      .slice()
      .sort((a, b) => b.version - a.version)[0];

  const edit = (document: Document) => {
    setEditing({ id: document.id, text: "", loading: true, saving: false });
    void get<Document>(`/api/documents/${document.id}`)
      .then((detail) => {
        setEditing((current) =>
          current && current.id === document.id
            ? { ...current, text: detail.source_md ?? "", loading: false }
            : current,
        );
      })
      .catch(() => setEditing(null));
  };

  const save = () => {
    if (!editing) return;
    setEditing({ ...editing, saving: true });
    void send<Document>("PUT", `/api/documents/${editing.id}`, { source_md: editing.text })
      .then(() => {
        setEditing(null);
        invalidate("/api/documents");
        invalidate("/api/jobs");
        invalidate("/api/timeline");
        documents.reload();
      })
      .catch(() => setEditing((current) => (current ? { ...current, saving: false } : current)));
  };

  const regenerate = (kind: "resume" | "cover_letter") => {
    setPending(kind);
    void send<{ task: Task }>("POST", `/api/jobs/${jobId}/tailor`, { kind })
      .then((result) => {
        stop.current = waitTask(result.task.id, () => {
          stop.current = null;
          setPending(null);
          invalidate("/api/documents");
          invalidate("/api/jobs");
          invalidate("/api/timeline");
          documents.reload();
        });
      })
      .catch(() => setPending(null));
  };

  if (!jobId) return <p className="muted">No job linked to this document.</p>;

  return (
    <div className="documents">
      {documents.error ? <div className="panel-error">{documents.error}</div> : null}

      {KINDS.map((kind) => {
        const document = latestOf(kind.id);
        const href = document ? pdfHref(document) : null;
        return (
          <section className="doc-block" key={kind.id}>
            <div className="doc-head">
              <div>
                <b>{kind.label}</b>
                {document ? (
                  <div className="muted doc-meta">
                    v{document.version} · {titleCase(document.origin)} · {dateTime(document.created_at)}
                  </div>
                ) : (
                  <div className="muted doc-meta">Not generated yet</div>
                )}
              </div>
              <div className="doc-actions">
                {href ? (
                  <a className="btn" href={href} target="_blank" rel="noreferrer">
                    Open PDF
                  </a>
                ) : null}
                {document ? (
                  <button type="button" className="btn" onClick={() => edit(document)}>
                    Edit
                  </button>
                ) : null}
                <button
                  type="button"
                  className="btn"
                  disabled={pending !== null}
                  onClick={() => regenerate(kind.id)}
                >
                  {pending === kind.id ? <span className="spinner" aria-hidden="true" /> : null}
                  Regenerate
                </button>
              </div>
            </div>
          </section>
        );
      })}

      {editing ? (
        <section className="doc-editor">
          <div className="doc-head">
            <b>Edit Markdown</b>
            <span className="muted">
              {(() => {
                const document = docs.find((item) => item.id === editing.id);
                return document ? `${titleCase(document.kind)} v${document.version}` : "";
              })()}
            </span>
          </div>
          <textarea
            rows={12}
            value={editing.text}
            disabled={editing.loading}
            onChange={(event) => setEditing({ ...editing, text: event.target.value })}
            aria-label="Document Markdown"
          />
          <div className="doc-actions">
            <button type="button" className="btn btn-primary" onClick={save} disabled={editing.loading || editing.saving}>
              {editing.saving ? "Saving…" : "Save as new version"}
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setEditing(null)}>
              Cancel
            </button>
          </div>
        </section>
      ) : null}

      <section>
        <h3 className="sec-title">Versions</h3>
        {docs.length === 0 ? (
          <p className="muted">{documents.loading ? "Loading documents…" : "No versions yet."}</p>
        ) : (
          <ol className="version-list">
            {docs
              .slice()
              .sort((a, b) => b.created_at.localeCompare(a.created_at) || b.version - a.version)
              .map((document) => (
                <li key={document.id}>
                  <button type="button" className="version-row" onClick={() => edit(document)}>
                    <span>
                      <b>{titleCase(document.kind)}</b> v{document.version}
                    </span>
                    <span className="muted">
                      {titleCase(document.origin)} · {relative(document.created_at)}
                    </span>
                  </button>
                </li>
              ))}
          </ol>
        )}
      </section>
    </div>
  );
}
