import { useEffect, useMemo, useRef, useState } from "react";
import { useGet } from "../api";
import { go, useRoute } from "../route";
import { CompanyAvatar } from "../ui/CompanyAvatar";
import { ghostLabels, titleCase } from "../format";
import { loadedList } from "../view/useView";
import type {
  Application,
  ApplicationDetail,
  AppStatus,
  CompanyRow,
  Contact,
  Document,
  Job,
  JobDetail,
  OpenKind,
  Paged,
  Verdict,
} from "../types";
import { Icon } from "../ui/Icon";
import { Chip } from "../ui/Chip";
import { Score } from "../ui/Score";
import { Status, statusLabel, statusTones } from "../ui/Status";
import { ApplicationFields, JobFields } from "./Fields";
import { Timeline } from "./Timeline";
import { CompanyOverview, ContactOverview, Overview } from "./tabs/Overview";
import { Documents } from "./tabs/Documents";
import { Prep } from "./tabs/Prep";
import { People } from "./tabs/People";
import { Offer } from "./tabs/Offer";

type TabId = "overview" | "timeline" | "documents" | "prep" | "people" | "offer";

const TAB_LABELS: Record<TabId, string> = {
  overview: "Overview",
  timeline: "Timeline",
  documents: "Documents",
  prep: "Prep",
  people: "People",
  offer: "Offer",
};

export function Panel({ open }: { open: { kind: OpenKind; id: string } }) {
  const route = useRoute();
  const jobGet = useGet<JobDetail>(open.kind === "job" ? `/api/jobs/${encodeURIComponent(open.id)}` : null);
  const applicationGet = useGet<ApplicationDetail>(
    open.kind === "application" ? `/api/applications/${encodeURIComponent(open.id)}` : null,
  );
  const applicationJobGet = useGet<JobDetail>(
    open.kind === "application" && applicationGet.data?.job
      ? `/api/jobs/${encodeURIComponent(applicationGet.data.job.id)}`
      : null,
  );
  const contactGet = useGet<Contact>(
    open.kind === "contact" ? `/api/contacts/${encodeURIComponent(open.id)}` : null,
  );
  const documentGet = useGet<Document>(
    open.kind === "document" ? `/api/documents/${encodeURIComponent(open.id)}` : null,
  );
  const companyGet = useGet<Paged<CompanyRow>>(open.kind === "company" ? "/api/companies" : null, {
    q: open.id,
  });
  const companyApplications = useGet<Paged<Application>>(
    open.kind === "company" ? "/api/applications" : null,
    { company: open.id, limit: 200 },
  );
  const companyContacts = useGet<Paged<Contact>>(
    open.kind === "company" ? "/api/contacts" : null,
    { company: open.id, limit: 200 },
  );
  const list = loadedList.use((value) => value);
  const [full, setFull] = useState(() => localStorage.getItem("jso.panel.full") === "1");
  const toggleFull = () => {
    localStorage.setItem("jso.panel.full", full ? "0" : "1");
    setFull(!full);
  };

  const jobDetail = jobGet.data;
  const applicationDetail = applicationGet.data;
  const contact = contactGet.data;
  const document = documentGet.data;
  const company =
    companyGet.data?.items.find((item) => item.name.toLowerCase() === open.id.toLowerCase()) ??
    companyGet.data?.items[0] ??
    null;

  const { title, companyName, url, score, verdict, status, closed, ghost, job, application } = headerOf(open.kind, {
    id: open.id,
    jobDetail,
    applicationDetail,
    applicationJob: applicationJobGet.data,
    contact,
    document,
    company,
  });

  const ready =
    (open.kind === "job" && jobDetail !== undefined) ||
    (open.kind === "application" && applicationDetail !== undefined) ||
    (open.kind === "contact" && contact !== undefined) ||
    (open.kind === "document" && document !== undefined) ||
    (open.kind === "company" && companyGet.data !== undefined);

  const error =
    jobGet.error ??
    applicationGet.error ??
    applicationJobGet.error ??
    contactGet.error ??
    documentGet.error ??
    companyGet.error ??
    companyApplications.error ??
    companyContacts.error;

  const loading =
    jobGet.loading || applicationGet.loading || contactGet.loading || documentGet.loading || companyGet.loading;

  const hasOffer = applicationDetail?.application.status === "offer" || Boolean(applicationDetail?.offer);
  const tabs = useMemo(() => tabsOf(open.kind, hasOffer), [open.kind, hasOffer]);
  const defaultTab = tabs[0];
  const activeTab: TabId =
    route.tab && (tabs as string[]).includes(route.tab) ? (route.tab as TabId) : defaultTab;

  const navKeys = useMemo(
    () => (list && list.kind === open.kind ? list.keys : []),
    [list, open.kind],
  );
  const index = navKeys.indexOf(open.id);

  const move = (delta: number): boolean => {
    const next = navKeys[index + delta];
    if (next === undefined) return false;
    go({ open: { kind: open.kind, id: next } });
    return true;
  };
  const moveRef = useRef(move);
  moveRef.current = move;

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
      const target = event.target;
      if (target instanceof HTMLElement) {
        const tag = target.tagName;
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable) return;
      }
      if (moveRef.current(event.key === "ArrowUp" ? -1 : 1)) event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const close = () => {
    go({ open: undefined, tab: undefined });
  };

  const applicationId = application?.id;
  const jobId = job?.id ?? document?.job_id ?? "";
  const linkedContacts = applicationDetail?.contacts ?? [];

  return (
    <aside className={`panel${full ? " panel-full" : ""}`} role="dialog" aria-modal="false" aria-label={`${titleCase(open.kind)} details`}>
      <div className="panel-head">
        <div className="panel-head-row">
          <span className="muted">{titleCase(open.kind)}</span>
          <div className="panel-nav">
            <button
              type="button"
              className="panel-arrow"
              onClick={() => move(-1)}
              disabled={index <= 0}
              aria-label="Previous record"
              title="Previous (↑)"
            >
              <Icon name="chevron-up" size={16} />
            </button>
            <button
              type="button"
              className="panel-arrow"
              onClick={() => move(1)}
              disabled={index < 0 || index >= navKeys.length - 1}
              aria-label="Next record"
              title="Next (↓)"
            >
              <Icon name="chevron-down" size={16} />
            </button>
            <button
              type="button"
              className="panel-arrow"
              onClick={toggleFull}
              aria-pressed={full}
              aria-label={full ? "Exit full screen" : "Full screen"}
              title={full ? "Exit full screen" : "Full screen"}
            >
              <Icon name={full ? "minimize" : "maximize"} size={15} />
            </button>
            <button type="button" className="panel-close" onClick={close} aria-label="Close panel">
              <Icon name="close" size={14} />
              Esc
            </button>
          </div>
        </div>

        <div className="panel-title-line">
          {open.kind === "company" ? <CompanyAvatar name={title} /> : null}
          <h2>{title}</h2>
          <Score score={score} verdict={verdict} />
        </div>

        <div className="panel-meta">
          {companyName ? (
            <span className="panel-company">
              <CompanyAvatar name={companyName} />
              {companyName}
            </span>
          ) : null}
          {url ? (
            <a href={url} target="_blank" rel="noreferrer">
              Open posting <Icon name="external" size={12} />
            </a>
          ) : null}
          {status ? (
            applicationId && open.kind === "job" ? (
              <Chip
                tone={statusTones[status]}
                onClick={() => go({ open: { kind: "application", id: String(applicationId) } })}
                title="Open application"
              >
                {statusLabel(status)}
              </Chip>
            ) : (
              <Status status={status} />
            )
          ) : null}
          {closed ? <span className="badge badge-warn">Closed</span> : null}
          {ghost.length > 0 ? (
            <span className="badge badge-bad" title={ghostLabels(ghost)}>
              Ghost · {ghostLabels(ghost)}
            </span>
          ) : null}
        </div>
      </div>

      <div className="panel-body">
        {error ? <div className="panel-error">{error}</div> : null}
        {!ready ? (
          <p className="muted panel-loading">{loading ? "Loading record…" : "Record not found."}</p>
        ) : (
          <>
            {open.kind === "job" && job ? <JobFields job={job} /> : null}
            {open.kind === "application" && application ? (
              <ApplicationFields key={application.id} application={application} />
            ) : null}

            <div className="ptabs" role="tablist">
              {tabs.map((tab) => (
                <button
                  key={tab}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === tab}
                  className={`ptab${activeTab === tab ? " on" : ""}`}
                  onClick={() => go({ tab })}
                >
                  {TAB_LABELS[tab]}
                </button>
              ))}
            </div>

            <div className="ptabbody" role="tabpanel">
              {activeTab === "overview" && open.kind === "job" && job ? (
                <Overview job={job} match={jobDetail?.match ?? null} />
              ) : null}
              {activeTab === "overview" && open.kind === "contact" && contact ? (
                <ContactOverview contact={contact} />
              ) : null}
              {activeTab === "overview" && open.kind === "company" ? (
                <CompanyOverview
                  company={company}
                  applications={companyApplications.data?.items ?? []}
                  contacts={companyContacts.data?.items ?? []}
                />
              ) : null}

              {activeTab === "timeline" ? (
                <Timeline applicationId={application?.id} jobId={application ? undefined : job?.id} />
              ) : null}

              {activeTab === "documents" ? <Documents jobId={jobId} /> : null}

              {activeTab === "prep" && application ? (
                <Prep applicationId={application.id} prep={applicationDetail?.prep ?? []} />
              ) : null}

              {activeTab === "people" && application ? (
                <People
                  applicationId={application.id}
                  company={application.company}
                  contacts={linkedContacts}
                />
              ) : null}

              {activeTab === "offer" && application ? (
                <Offer applicationId={application.id} offer={applicationDetail?.offer ?? null} />
              ) : null}
            </div>
          </>
        )}
      </div>
    </aside>
  );
}

function tabsOf(kind: OpenKind, hasOffer: boolean): TabId[] {
  switch (kind) {
    case "job":
      return ["overview", "timeline", "documents"];
    case "application":
      return hasOffer ? ["timeline", "prep", "documents", "people", "offer"] : ["timeline", "prep", "documents", "people"];
    case "contact":
    case "company":
      return ["overview"];
    default:
      return ["documents"];
  }
}

type Header = {
  title: string;
  companyName: string | null;
  url: string | null;
  score: number | null;
  verdict: Verdict | null;
  status: AppStatus | null;
  closed: boolean;
  ghost: string[];
  job: Job | null;
  application: Application | null;
};

function headerOf(
  kind: OpenKind,
  records: {
    id: string;
    jobDetail?: JobDetail;
    applicationDetail?: ApplicationDetail;
    applicationJob?: JobDetail;
    contact?: Contact;
    document?: Document;
    company: CompanyRow | null;
  },
): Header {
  const empty: Header = {
    title: records.id,
    companyName: null,
    url: null,
    score: null,
    verdict: null,
    status: null,
    closed: false,
    ghost: [],
    job: null,
    application: null,
  };
  const { jobDetail, applicationDetail, contact, document, company } = records;
  if (kind === "job" && jobDetail) {
    const { job, application, match } = jobDetail;
    return {
      ...empty,
      title: job.title,
      companyName: job.company,
      url: job.url,
      score: match?.score ?? null,
      verdict: match?.verdict ?? null,
      status: application?.status ?? null,
      closed: Boolean(job.closed_at),
      ghost: job.ghost,
      job,
      application,
    };
  }
  if (kind === "application" && applicationDetail) {
    const { application, job } = applicationDetail;
    const match = records.applicationJob?.match;
    return {
      ...empty,
      title: application.title,
      companyName: application.company,
      url: application.url,
      score: match?.score ?? null,
      verdict: match?.verdict ?? null,
      status: application.status,
      closed: Boolean(application.posting_closed_at) || Boolean(job?.closed_at),
      ghost: job?.ghost ?? [],
      job,
      application,
    };
  }
  if (kind === "contact" && contact) return { ...empty, title: contact.name, companyName: contact.company };
  if (kind === "document" && document) {
    return {
      ...empty,
      title: `${document.kind === "resume" ? "Resume" : "Cover letter"} v${document.version}`,
      companyName: document.job_id,
      url: document.pdf_url ?? (document.pdf_path ? `/api/documents/${document.id}/pdf` : null),
    };
  }
  if (kind === "company" && company) return { ...empty, title: company.name };
  return empty;
}
