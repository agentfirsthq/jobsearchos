import { go } from "../../route";
import { relative, titleCase } from "../../format";
import type { Application, CompanyInfo, CompanyRow, Contact, Job, Match } from "../../types";
import { Status } from "../../ui/Status";
import { Icon } from "../../ui/Icon";
import { Markdown } from "../../ui/Markdown";

export function Overview({ job, match }: { job: Job; match: Match | null }) {
  if (!match) {
    return (
      <div className="overview">
        <p className="muted">This job has not been evaluated yet.</p>
        <Description text={job.description ?? ""} />
      </div>
    );
  }

  const dimensions = Object.entries(match.reasons.dimensions).slice(0, 6);
  return (
    <div className="overview">
      <section>
        <h3 className="sec-title">{match.reasons.summary || (match.score === null ? "Not evaluated yet" : "Match summary")}</h3>
        {match.reasons.failed_filters.length > 0 ? (
          <p className="muted">Failed filters: {match.reasons.failed_filters.join(", ")}</p>
        ) : null}
      </section>

      {dimensions.length > 0 ? (
        <section className="dims">
          {dimensions.map(([name, value]) => {
            const clamped = Math.max(0, Math.min(5, value));
            return (
              <div className="dim" key={name}>
                <span>{titleCase(name)}</span>
                <span className="dim-track" aria-hidden="true">
                  <span className="dim-fill" style={{ width: `${(clamped / 5) * 100}%` }} />
                </span>
                <span className="dim-value">{clamped}/5</span>
              </div>
            );
          })}
        </section>
      ) : null}

      <div className="proscons">
        {match.reasons.pros.length > 0 ? (
          <section>
            <h3 className="sec-title">Pros</h3>
            <ul className="plain-list pros">
              {match.reasons.pros.map((item, index) => (
                <li key={`pro-${index}`}>{item}</li>
              ))}
            </ul>
          </section>
        ) : null}
        {match.reasons.cons.length > 0 ? (
          <section>
            <h3 className="sec-title">Cons</h3>
            <ul className="plain-list cons">
              {match.reasons.cons.map((item, index) => (
                <li key={`con-${index}`}>{item}</li>
              ))}
            </ul>
          </section>
        ) : null}
      </div>

      {match.reasons.keywords.length > 0 ? (
        <section>
          <h3 className="sec-title">Keywords</h3>
          <div className="keywords">
            {match.reasons.keywords.map((keyword) => (
              <span className="badge" key={keyword}>
                {keyword}
              </span>
            ))}
          </div>
        </section>
      ) : null}

      <section>
        <h3 className="sec-title">Description</h3>
        <Description text={job.description ?? ""} />
      </section>
    </div>
  );
}

function Description({ text }: { text: string }) {
  if (!text.trim()) return <p className="muted">No description.</p>;
  return <Markdown text={text} className="description" />;
}

export function ContactOverview({ contact }: { contact: Contact }) {
  return (
    <div className="overview">
      <div className="fields">
        <div className="fields-row">
          <span className="k">Company</span>
          <span>{contact.company ?? "—"}</span>
        </div>
        <div className="fields-row">
          <span className="k">Role</span>
          <span>{contact.role ?? "—"}</span>
        </div>
        <div className="fields-row">
          <span className="k">Relation</span>
          <span>{titleCase(contact.relation)}</span>
        </div>
        <div className="fields-row">
          <span className="k">Email</span>
          <span>
            {contact.email ? <a href={`mailto:${contact.email}`}>{contact.email}</a> : "—"}
          </span>
        </div>
        <div className="fields-row">
          <span className="k">Link</span>
          <span>
            {contact.link ? (
              <a href={contact.link} target="_blank" rel="noreferrer">
                Profile <Icon name="external" size={12} />
              </a>
            ) : (
              "—"
            )}
          </span>
        </div>
      </div>

      {contact.notes ? <p className="contact-notes">{contact.notes}</p> : null}

      <section>
        <h3 className="sec-title">Applications</h3>
        {contact.applications && contact.applications.length > 0 ? (
          <ul className="link-list">
            {contact.applications.map((application) => (
              <li key={application.id}>
                <button
                  type="button"
                  className="link-row"
                  onClick={() => go({ open: { kind: "application", id: String(application.id) } })}
                >
                  <span>{application.title}</span>
                  <Status status={application.status} />
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">No linked applications.</p>
        )}
      </section>
    </div>
  );
}

export function CompanyOverview({
  company,
  applications,
  contacts,
}: {
  company: CompanyRow | null;
  applications: Application[];
  contacts: Contact[];
}) {
  return (
    <div className="overview">
      {company ? (
        <div className="stat-row">
          <span>
            <b>{company.open_jobs}</b> open jobs
          </span>
          <span>
            <b>{applications.length}</b> applications
          </span>
          <span>
            <b>{contacts.length}</b> contacts
          </span>
          {company.last_activity ? <span className="muted">Active {relative(company.last_activity)}</span> : null}
        </div>
      ) : null}

      {company?.info ? <CompanyFacts info={company.info} /> : null}

      <section>
        <h3 className="sec-title">Applications</h3>
        {applications.length > 0 ? (
          <ul className="link-list">
            {applications.map((application) => (
              <li key={application.id}>
                <button
                  type="button"
                  className="link-row"
                  onClick={() => go({ open: { kind: "application", id: String(application.id) } })}
                >
                  <span>{application.title}</span>
                  <Status status={application.status} />
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">No applications yet.</p>
        )}
      </section>

      <section>
        <h3 className="sec-title">Contacts</h3>
        {contacts.length > 0 ? (
          <ul className="link-list">
            {contacts.map((contact) => (
              <li key={contact.id}>
                <button
                  type="button"
                  className="link-row"
                  onClick={() => go({ open: { kind: "contact", id: String(contact.id) } })}
                >
                  <span>
                    {contact.name}
                    {contact.role ? <span className="muted"> · {contact.role}</span> : null}
                  </span>
                  <span className="muted">{titleCase(contact.relation)}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">No contacts yet.</p>
        )}
      </section>
    </div>
  );
}

const FACTS = [
  ["website", "Website"],
  ["size", "Size"],
  ["funding", "Funding"],
  ["hq", "HQ"],
  ["linkedin", "LinkedIn"],
] as const;

function CompanyFacts({ info }: { info: CompanyInfo }) {
  return (
    <section>
      <h3 className="sec-title">About</h3>
      {info.summary ? (
        <p>
          {info.summary} <Source url={info.sources.summary} />
        </p>
      ) : null}
      <div className="fields">
        {FACTS.map(([field, label]) => {
          const value = info[field];
          if (!value) return null;
          return (
            <div className="fields-row" key={field}>
              <span className="k">{label}</span>
              <span>
                {field === "website" || field === "linkedin" ? (
                  <a href={value} target="_blank" rel="noreferrer">
                    {value.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")}
                  </a>
                ) : (
                  value
                )}{" "}
                <Source url={info.sources[field]} />
              </span>
            </div>
          );
        })}
      </div>
      <p className="muted">Researched {relative(info.enriched_at)}</p>
    </section>
  );
}

function Source({ url }: { url?: string }) {
  if (!url) return null;
  return (
    <a className="muted" href={url} target="_blank" rel="noreferrer" title={url}>
      source <Icon name="external" size={12} />
    </a>
  );
}
