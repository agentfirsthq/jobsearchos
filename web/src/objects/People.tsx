import { useState } from "react";
import { invalidate, send, useGet } from "../api";
import { dateTime, titleCase } from "../format";
import { reloadView } from "../keys";
import { Chip } from "../ui/Chip";
import { Icon } from "../ui/Icon";
import { View } from "../view/View";
import { initial } from "../view/columns";
import type { ObjectDef } from "../view/useView";
import type { CompanyRow, Contact, Paged } from "../types";

const RELATIONS: Contact["relation"][] = [
  "recruiter",
  "referrer",
  "interviewer",
  "hiring_manager",
  "other",
];

const peopleDef: ObjectDef<Contact> = {
  id: "people",
  endpoint: "/api/contacts",
  rowKey: (row) => String(row.id),
  openKind: "contact",
  defaultColumns: ["name", "company", "role", "email", "link", "relation", "updated"],
  columns: [
    {
      id: "name",
      label: "Name",
      width: 180,
      sort: "name",
      render: (row) => <span className="cell-strong">{row.name}</span>,
    },
    {
      id: "company",
      label: "Company",
      width: 190,
      render: (row) => (
        <span className="co">
          <span className="av">{initial(row.company ?? "?")}</span>
          {row.company ?? "—"}
        </span>
      ),
    },
    {
      id: "role",
      label: "Role",
      width: 170,
      render: (row) => <span className="muted">{row.role ?? "—"}</span>,
    },
    {
      id: "relation",
      label: "Relation",
      width: 130,
      render: (row) => <Chip>{titleCase(row.relation)}</Chip>,
    },
    {
      id: "email",
      label: "Email",
      width: 200,
      render: (row) =>
        row.email ? (
          <a href={`mailto:${row.email}`} onClick={(event) => event.stopPropagation()}>
            {row.email}
          </a>
        ) : (
          <span className="muted">—</span>
        ),
    },
    {
      id: "link",
      label: "Link",
      width: 100,
      render: (row) =>
        row.link ? (
          <a href={row.link} target="_blank" rel="noreferrer" onClick={(event) => event.stopPropagation()}>
            Profile <Icon name="external" size={12} />
          </a>
        ) : (
          <span className="muted">—</span>
        ),
    },
    {
      id: "updated",
      label: "Updated",
      width: 110,
      align: "right",
      render: (row) => <span className="muted">{dateTime(row.updated_at)}</span>,
    },
  ],
  filters: [
    { key: "q", label: "Search", type: "text" },
    { key: "company", label: "Company", type: "text" },
    {
      key: "relation",
      label: "Relation",
      type: "enum",
      options: RELATIONS.map((relation) => ({ value: relation, label: titleCase(relation) })),
    },
  ],
  sorts: [{ id: "name", label: "Name" }],
};

type Draft = {
  name: string;
  company: string;
  role: string;
  email: string;
  link: string;
  relation: Contact["relation"];
  notes: string;
};

const EMPTY: Draft = {
  name: "",
  company: "",
  role: "",
  email: "",
  link: "",
  relation: "recruiter",
  notes: "",
};

function ContactForm({ onClose }: { onClose(): void }) {
  const companies = useGet<Paged<CompanyRow>>("/api/companies");
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [saving, setSaving] = useState(false);

  const set = <K extends keyof Draft>(key: K, value: Draft[K]) =>
    setDraft((current) => ({ ...current, [key]: value }));

  const submit = () => {
    if (!draft.name.trim() || saving) return;
    setSaving(true);
    void send<Contact>("POST", "/api/contacts", {
      ...draft,
      name: draft.name.trim(),
      company: draft.company.trim() || null,
      role: draft.role.trim() || null,
      email: draft.email.trim() || null,
      link: draft.link.trim() || null,
    })
      .then(() => {
        invalidate("/api/contacts");
        invalidate("/api/companies");
        invalidate("/api/stats");
        reloadView();
        onClose();
      })
      .catch(() => setSaving(false));
  };

  return (
    <aside className="contact-form" aria-label="Add contact">
      <div className="contact-form-head">
        <b>New contact</b>
        <button type="button" className="btn btn-ghost" onClick={onClose}>
          Close
        </button>
      </div>

      <form
        className="contact-form-body"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <label>
          Name
          <input
            value={draft.name}
            required
            autoFocus
            onChange={(event) => set("name", event.target.value)}
          />
        </label>

        <label>
          Company
          <input
            value={draft.company}
            list="contact-companies"
            autoComplete="off"
            onChange={(event) => set("company", event.target.value)}
          />
          <datalist id="contact-companies">
            {(companies.data?.items ?? []).map((company) => (
              <option key={company.name} value={company.name} />
            ))}
          </datalist>
        </label>

        <label>
          Role
          <input value={draft.role} onChange={(event) => set("role", event.target.value)} />
        </label>

        <label>
          Relation
          <select
            value={draft.relation}
            onChange={(event) => set("relation", event.target.value as Contact["relation"])}
          >
            {RELATIONS.map((relation) => (
              <option key={relation} value={relation}>
                {titleCase(relation)}
              </option>
            ))}
          </select>
        </label>

        <label>
          Email
          <input
            type="email"
            value={draft.email}
            onChange={(event) => set("email", event.target.value)}
          />
        </label>

        <label>
          Link
          <input
            type="url"
            value={draft.link}
            onChange={(event) => set("link", event.target.value)}
          />
        </label>

        <label>
          Notes
          <textarea
            rows={4}
            value={draft.notes}
            onChange={(event) => set("notes", event.target.value)}
          />
        </label>

        <div className="contact-form-actions">
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? "Adding…" : "Add contact"}
          </button>
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </aside>
  );
}

export function People() {
  const [form, setForm] = useState(false);
  const open = form;

  return (
    <div className="objpage">
      <div className="objbar">
        <button
          type="button"
          className={`btn${open ? " on" : ""}`}
          aria-expanded={open}
          onClick={() => setForm((value) => !value)}
        >
          {open ? "Hide form" : "+ Contact"}
        </button>
        <span className="muted">Recruiters, referrers and interviewers</span>
      </div>
      <div className="objsplit">
        <View def={peopleDef} />
        {open ? <ContactForm onClose={() => setForm(false)} /> : null}
      </div>
    </div>
  );
}
