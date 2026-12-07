import { lazy, Suspense, type ComponentType } from "react";
import { useGet } from "./api";
import { go, useRoute } from "./route";
import { commandOpen, runningTasks, toast } from "./store";
import { useGlobalKeys } from "./keys";
import { CommandMenu } from "./command/CommandMenu";
import type {
  AppStatus,
  CompanyRow,
  Contact,
  Document,
  Meta,
  ObjectId,
  Paged,
  ShortlistRow,
  Stats,
  Today as TodayData,
} from "./types";
import { Button } from "./ui/Button";
import { Icon } from "./ui/Icon";
import { Logo } from "./ui/Logo";
import { Toast } from "./ui/Toast";
import { Today } from "./objects/Today";
import { Jobs } from "./objects/Jobs";
import { Shortlist } from "./objects/Shortlist";
import { Pipeline } from "./objects/Pipeline";
import { Companies } from "./objects/Companies";
import { People } from "./objects/People";
import { Documents } from "./objects/Documents";
import { Sources } from "./objects/Sources";
import { Panel } from "./panel/Panel";
import { useState } from "react";
import type { AgentActivity } from "./types";

const TITLES: Record<ObjectId, string> = {
  today: "Today",
  jobs: "Jobs",
  shortlist: "Shortlist",
  pipeline: "Pipeline",
  companies: "Companies",
  people: "People",
  documents: "Documents",
  sources: "Sources",
  profile: "Profile",
  market: "Market",
  agent: "Agent tasks",
  settings: "Settings",
};

// Chart- and editor-heavy pages load on first visit.
const Profile = lazy(() => import("./objects/Profile").then((m) => ({ default: m.Profile })));
const Market = lazy(() => import("./objects/Market").then((m) => ({ default: m.Market })));
const Agent = lazy(() => import("./objects/Agent").then((m) => ({ default: m.Agent })));
const Settings = lazy(() => import("./objects/Settings").then((m) => ({ default: m.Settings })));

const PAGES: Record<ObjectId, ComponentType> = {
  today: Today,
  jobs: Jobs,
  shortlist: Shortlist,
  pipeline: Pipeline,
  companies: Companies,
  people: People,
  documents: Documents,
  sources: Sources,
  profile: Profile,
  market: Market,
  agent: Agent,
  settings: Settings,
};

const ACTIVE = ["draft", "applied", "screening", "interview", "final", "offer"];

function formatCount(count: number | undefined): string | undefined {
  return count === undefined ? undefined : count.toLocaleString("en-GB");
}

export default function App() {
  const route = useRoute();
  const menu = commandOpen.use((open) => open);
  const localTasks = runningTasks.use((count) => count);
  useGlobalKeys();
  const stats = useGet<Stats>("/api/stats");
  const today = useGet<TodayData>("/api/today");
  const shortlist = useGet<Paged<ShortlistRow>>("/api/shortlist", { limit: 1 });
  const documents = useGet<Paged<Document>>("/api/documents", { limit: 1 });
  const companies = useGet<{ total: number; items: CompanyRow[] }>("/api/companies");
  const contacts = useGet<Paged<Contact>>("/api/contacts", { limit: 1 });
  const meta = useGet<Meta>("/api/meta");
  const agent = useGet<AgentActivity>("/api/agent", { days: 14 });
  const [navOpen, setNavOpen] = useState(false);

  const activePipeline = today.data
    ? ACTIVE.reduce((sum, status) => sum + (today.data?.counts[status as AppStatus] ?? 0), 0)
    : undefined;

  const counts: Partial<Record<ObjectId, string | undefined>> = {
    today: today.data ? formatCount(today.data.due.length + today.data.interviews.length) : undefined,
    jobs: formatCount(stats.data?.total_open),
    shortlist: formatCount(shortlist.data?.total),
    documents: formatCount(documents.data?.total),
    pipeline: formatCount(activePipeline),
    companies: formatCount(companies.data?.total),
    people: formatCount(contacts.data?.total),
  };
  const queue = agent.data
    ? agent.data.queue.drafts + agent.data.queue.documents + agent.data.queue.followups_due
    : 0;

  const warning = meta.data !== undefined && (!meta.data.llm_configured || !meta.data.trawl_ready);
  const warningText = meta.data
    ? !meta.data.llm_configured
      ? "No LLM key: jobs are not scored"
      : "Trawl is not ready"
    : "";

  const closePanel = () => go({ open: undefined, tab: undefined });
  const Page = PAGES[route.object];
  const running = Math.max(today.data?.tasks.running ?? 0, localTasks);

  const navItem = (id: ObjectId, label: string, icon: string) => {
    const count = counts[id];
    return (
      <button
        key={id}
        type="button"
        className={`nav${route.object === id ? " on" : ""}`}
        onClick={() => {
          setNavOpen(false);
          go({ object: id, view: undefined, filters: {}, open: undefined, tab: undefined });
        }}
        aria-current={route.object === id ? "page" : undefined}
      >
        <Icon name={icon} />
        <span>{label}</span>
        {id === "agent" && queue > 0 ? (
          <span className="badge">{queue}</span>
        ) : count !== undefined ? (
          <span className="n">{count}</span>
        ) : null}
      </button>
    );
  };

  return (
    <>
      <div className={`app${route.open ? " has-panel" : ""}${navOpen ? " nav-open" : ""}`}>
        {navOpen ? (
          <button type="button" className="side-scrim" aria-label="Close menu" onClick={() => setNavOpen(false)} />
        ) : null}
        <aside className="side">
          <div className="ws">
            <Logo />
          </div>
          <button type="button" className="search" onClick={() => commandOpen.set(() => true)}>
            <span>Search</span>
            <kbd>⌘K</kbd>
          </button>

          {navItem("today", "Today", "today")}
          <div className="group">Find</div>
          {navItem("jobs", "Jobs", "jobs")}
          <div className="group">Match</div>
          {navItem("shortlist", "Shortlist", "shortlist")}
          {navItem("documents", "Documents", "documents")}
          <div className="group">Hunt</div>
          {navItem("pipeline", "Pipeline", "pipeline")}
          {navItem("companies", "Companies", "companies")}
          {navItem("people", "People", "people")}
          <div className="group">Insights</div>
          {navItem("market", "Market", "market")}
          {navItem("agent", "Agent tasks", "agent")}

          <div className="spacer" />
          {navItem("sources", "Sources", "sources")}
          {navItem("profile", "Profile", "profile")}
          {navItem("settings", "Settings", "settings")}
          <div className="side-foot">
            {running > 0 ? (
              <span className="tasks" title="Background tasks">
                <Icon name="task" />
                {running} running
              </span>
            ) : (
              <span className="tasks muted">No tasks</span>
            )}
            {warning ? (
              <span className="warn-dot" role="img" aria-label={warningText} title={warningText}>
                !
              </span>
            ) : null}
          </div>
        </aside>

        <main className="main">
          <header className="top">
            <button type="button" className="btn btn-ghost menu-btn" aria-label="Open menu" onClick={() => setNavOpen(true)}>
              <Icon name="menu" />
            </button>
            <span className="title">{TITLES[route.object]}</span>
            <div className="grow" />
            <Button className="top-search" onClick={() => commandOpen.set(() => true)} aria-label="Search">
              <Icon name="search" /> <span className="hide-sm">Search</span>
            </Button>
            <Button
              variant="primary"
              onClick={() => {
                go({ object: "shortlist", filters: {}, view: undefined });
                toast("Open a job and press A to start an application", "info");
              }}
            >
              +<span className="hide-sm"> Application</span>
            </Button>
          </header>
          <div className="content">
            <Suspense fallback={<div className="vloading">Loading…</div>}>
              <Page />
            </Suspense>
          </div>
        </main>

        {route.open ? (
          <>
            <button type="button" className="panel-scrim" aria-label="Close panel" onClick={closePanel} />
            <Panel open={route.open} />
          </>
        ) : null}
      </div>

      {menu ? <CommandMenu onClose={() => commandOpen.set(() => false)} /> : null}
      <Toast />
    </>
  );
}
