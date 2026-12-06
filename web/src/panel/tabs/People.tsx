import { useState } from "react";
import { invalidate, send, useGet } from "../../api";
import type { Contact, Paged } from "../../types";

export function People({
  applicationId,
  company,
  contacts,
}: {
  applicationId: number;
  company: string | null;
  contacts: Contact[];
}) {
  const [linking, setLinking] = useState(false);
  const [query, setQuery] = useState("");
  const [adding, setAdding] = useState(false);
  const search = useGet<Paged<Contact>>(linking && query.trim() ? "/api/contacts" : null, {
    q: query.trim(),
    limit: 10,
  });

  const linked = new Set(contacts.map((contact) => contact.id));
  const results = (search.data?.items ?? []).filter((contact) => !linked.has(contact.id));

  const link = (contact: Contact) => {
    void send("POST", `/api/applications/${applicationId}/contacts/${contact.id}`)
      .then(() => {
        invalidate("/api/applications");
        invalidate("/api/contacts");
        setLinking(false);
        setQuery("");
      })
      .catch(() => undefined);
  };

  const add = async (form: HTMLFormElement) => {
    const data = new FormData(form);
    const name = String(data.get("name") ?? "").trim();
    if (!name) return;
    try {
      const contact = await send<Contact>("POST", "/api/contacts", {
        name,
        role: String(data.get("role") ?? "").trim() || null,
        email: String(data.get("email") ?? "").trim() || null,
        company,
        relation: "other",
      });
      await send("POST", `/api/applications/${applicationId}/contacts/${contact.id}`);
      invalidate("/api/applications");
      invalidate("/api/contacts");
      setAdding(false);
    } catch {
      // send() reports the failure as a toast
    }
  };

  return (
    <div className="people">
      <div className="prep-bar">
        <button type="button" className="btn" onClick={() => setLinking((value) => !value)}>
          Link existing
        </button>
        <button type="button" className="btn" onClick={() => setAdding((value) => !value)}>
          Add new
        </button>
      </div>

      {linking ? (
        <div className="link-search">
          <input
            autoFocus
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search contacts…"
            aria-label="Search contacts"
          />
          {query.trim() ? (
            <ul className="link-list">
              {results.map((contact) => (
                <li key={contact.id}>
                  <button type="button" className="link-row" onClick={() => link(contact)}>
                    <span>
                      {contact.name}
                      {contact.role ? <span className="muted"> · {contact.role}</span> : null}
                    </span>
                    <span className="muted">Link</span>
                  </button>
                </li>
              ))}
              {search.loading ? <li className="muted">Searching…</li> : null}
              {!search.loading && results.length === 0 ? <li className="muted">No contacts found.</li> : null}
            </ul>
          ) : null}
        </div>
      ) : null}

      {adding ? (
        <form
          className="new-contact"
          onSubmit={(event) => {
            event.preventDefault();
            void add(event.currentTarget);
          }}
        >
          <input name="name" placeholder="Name" aria-label="Contact name" required />
          <input name="role" placeholder="Role" aria-label="Contact role" />
          <input name="email" type="email" placeholder="Email" aria-label="Contact email" />
          <button type="submit" className="btn btn-primary">
            Add contact
          </button>
        </form>
      ) : null}

      <section>
        <h3 className="sec-title">Linked contacts</h3>
        {contacts.length === 0 ? (
          <p className="muted">No contacts linked yet.</p>
        ) : (
          <ul className="link-list">
            {contacts.map((contact) => (
              <li key={contact.id} className="contact-row">
                <span>
                  <b>{contact.name}</b>
                  <span className="muted"> · {contact.role ?? contact.relation}</span>
                </span>
                <span className="muted">
                  {contact.email ? <a href={`mailto:${contact.email}`}>{contact.email}</a> : ""}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
