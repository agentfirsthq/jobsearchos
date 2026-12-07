import { createServer } from "node:http";

const PORT = 8790;

function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const rnd = mulberry32(20261205);
const pick = (list) => list[Math.floor(rnd() * list.length)];
const chance = (p) => rnd() < p;
const int = (min, max) => min + Math.floor(rnd() * (max - min + 1));
const iso = (daysAgo, hour = 9) => {
  const d = new Date();
  d.setDate(d.getDate() - daysAgo);
  d.setHours(hour, int(0, 59), 0, 0);
  return d.toISOString();
};
const dateOnly = (daysAhead) => {
  const d = new Date();
  d.setDate(d.getDate() + daysAhead);
  return d.toISOString().slice(0, 10);
};

const COMPANIES = [
  "Linear", "Vercel", "Supabase", "Mistral", "Hugging Face", "Cohere", "Langfuse", "Doist",
  "Personio", "GitLab", "Zapier", "Ashby", "Lever", "Notion", "Figma", "Stripe", "Revolut",
  "Datadog", "Sentry", "Fly.io", "Railway", "Neon", "Turso", "Deno", "Bun", "Prisma",
  "Cal.com", "Resend", "Clerk", "WorkOS", "Retool", "Hex", "Modal", "Replicate", "Together",
  "Mozilla", "Elastic", "Snyk", "Grafana Labs", "PostHog", "Temporal", "Airbyte", "Dagster",
];

const SOURCES = [
  "ats:ashby", "ats:lever", "ats:greenhouse", "ats:workable", "remoteok",
  "stepstone", "weworkremotely", "linkedin",
];

const TITLES = [
  "Senior Backend Engineer", "Staff Engineer, Platform", "ML Engineer", "AI Engineer",
  "Founding Engineer", "Senior Python Developer", "Full Stack Engineer", "Frontend Engineer",
  "LLM Engineer", "Backend Engineer (Go/Python)", "Platform Engineer", "Data Engineer",
  "DevOps Engineer", "Site Reliability Engineer", "Senior Frontend Engineer",
  "Product Engineer", "Solutions Engineer", "Engineering Manager", "Applied Scientist",
  "MLOps Engineer", "Security Engineer", "QA Automation Engineer", "Technical Lead",
  "Principal Engineer", "Software Engineer, Growth",
];

const LOCATIONS = [
  ["Remote · EU", "fully_remote", "EU"],
  ["Remote · Worldwide", "fully_remote", ""],
  ["Berlin", "hybrid", "DE"],
  ["Paris / Remote FR", "hybrid", "FR"],
  ["London", "hybrid", "GB"],
  ["Amsterdam", "hybrid", "NL"],
  ["Munich", "onsite", "DE"],
  ["Lisbon", "onsite", "PT"],
  ["Remote · US", "fully_remote", "US"],
  ["Dublin", "hybrid", "IE"],
  ["Remote", "unknown", ""],
];

const CURRENCIES = ["EUR", "EUR", "EUR", "USD", "GBP"];
const VERDICTS = ["shortlist", "later", "reject"];

const now = Date.now();
const SKILL_POOL = ["Python", "TypeScript", "PostgreSQL", "Kubernetes", "React", "AWS", "Go", "LLMs", "Terraform", "Rust"];
const jobs = [];
for (let i = 0; i < 2100; i++) {
  const [location, remote_type, country] = pick(LOCATIONS);
  const title = pick(TITLES);
  const company = pick(COMPANIES);
  const source = pick(SOURCES);
  const seenAgo = int(0, 55);
  const hasSalary = chance(0.72);
  const base = int(60, 130) * 1000;
  const closed = chance(0.03);
  jobs.push({
    id: `job-${i + 1}`,
    title,
    company,
    url: `https://example.com/jobs/${i + 1}`,
    location,
    remote_type,
    country,
    salary_min: hasSalary ? base : null,
    salary_max: hasSalary ? base + int(10, 50) * 1000 : null,
    salary_currency: hasSalary ? pick(CURRENCIES) : null,
    posted_at: iso(seenAgo + int(0, 5), int(6, 20)),
    source,
    first_seen_at: iso(seenAgo, int(6, 20)),
    last_seen_at: iso(Math.max(0, seenAgo - int(0, 3)), int(6, 20)),
    closed_at: closed ? iso(int(0, 6)) : null,
    is_new: false,
    tags: chance(0.12) ? ["referral"] : [],
    skills: SKILL_POOL.filter(() => chance(0.2)),
    score: int(0, 5),
    ghost: chance(0.08) ? [pick(["reposted", "old", "no_salary"])] : [],
    description: `${title} at ${company}. We are building modern developer tools and need someone who enjoys ownership, small teams and shipping quickly.`,
  });
  if (i < 20) Object.assign(jobs[i], { first_seen_at: iso(0, 10), is_new: true });
}

const matches = [];
for (let i = 0; i < jobs.length; i += 5) {
  if (chance(0.35)) continue;
  const job = jobs[i];
  const verdict = pick(VERDICTS);
  const score = int(1, 5);
  matches.push({
    job_id: job.id,
    title: job.title,
    company: job.company,
    score,
    verdict,
    stage: verdict === "reject" ? "filter" : pick(["filter", "llm", "manual"]),
    reasons: {
      failed_filters: [],
      dimensions: {
        role: score, seniority: int(2, 5), stack: score, location: int(3, 5), salary: int(2, 5), company: int(2, 5),
      },
      pros: ["Remote in EU", "Stack overlap"],
      cons: ["Seniority slightly above profile"],
      summary: "Strong stack overlap and remote-friendly.",
      keywords: ["python", "postgres", "llm"],
      note: "",
    },
    profile_hash: "abc123",
    model: "mock-llm",
    decided_by: verdict === "reject" ? "system" : "you",
    created_at: iso(int(0, 20)),
    updated_at: iso(int(0, 5)),
  });
}

const documents = [];
let docId = 0;
for (const m of matches.slice(0, 80)) {
  const kinds = ["resume", "cover_letter"];
  for (const kind of kinds) {
    if (kind === "cover_letter" && chance(0.45)) continue;
    const version = int(1, 2);
    docId += 1;
    documents.push({
      id: docId,
      job_id: m.job_id,
      kind,
      version,
      source_md: `# ${kind === "resume" ? "Resume" : "Cover letter"}\n\nTailored for ${m.company} — ${m.title}.`,
      pdf_path: chance(0.7) ? `/tmp/doc-${docId}.pdf` : null,
      origin: version > 1 ? "edited" : "generated",
      profile_hash: "abc123",
      model: "mock-llm",
      created_at: iso(int(0, 15)),
    });
  }
}

const applications = [];
let appId = 0;
const STATUSES = ["draft", "applied", "screening", "interview", "final", "offer", "accepted", "rejected", "withdrawn", "ghosted"];
const ACTIVE = new Set(["draft", "applied", "screening", "interview", "final", "offer"]);
const appJobs = jobs.filter((j) => j.id).slice(20, 90);
for (let i = 0; i < 28; i++) {
  const job = appJobs[i * 2];
  if (!job) break;
  appId += 1;
  const status = i < 6 ? pick(["applied", "screening", "interview", "final", "offer"]) : pick(STATUSES);
  const appliedAgo = int(1, 30);
  applications.push({
    id: appId,
    job_id: job.id,
    title: job.title,
    company: job.company,
    url: job.url,
    status,
    channel: pick(["ats", "site", "email", "referral", "recruiter", "other"]),
    document_ids: documents.filter((d) => d.job_id === job.id).map((d) => d.id),
    applied_at: ["draft", "withdrawn"].includes(status) ? null : iso(appliedAgo),
    next_action: chance(0.5) ? pick(["Follow up", "Recruiter call", "Tech interview", "Send portfolio", "Decide"]) : null,
    next_action_at: chance(0.55) ? iso(int(-3, 9), int(9, 17)) : null,
    posting_closed_at: job.closed_at,
    notes: chance(0.3) ? "Reached out to the hiring manager on LinkedIn." : "",
    created_at: iso(appliedAgo + 2),
    updated_at: iso(int(0, 4)),
  });
}

const events = [];
let eventId = 0;
const addEvent = (application_id, type, actor, data, at) => {
  eventId += 1;
  events.push({ id: eventId, application_id, type, actor, data: data || {}, at: at || iso(0) });
};
for (const app of applications) {
  addEvent(app.id, "created", "you", { title: app.title }, app.created_at);
  if (app.applied_at) addEvent(app.id, "status_change", "you", { from: "draft", to: "applied" }, app.applied_at);
  if (["screening", "interview", "final", "offer"].includes(app.status)) {
    addEvent(app.id, "status_change", "you", { from: "applied", to: app.status }, iso(int(0, 8)));
  }
  if (chance(0.4)) addEvent(app.id, "interview", "you", { text: "Call with recruiter" }, iso(int(0, 5)));
  if (chance(0.3)) addEvent(app.id, "note", "you", { text: "Team uses Python and Postgres." }, iso(int(0, 3)));
}

const prep = [];
let prepId = 0;
for (const app of applications.slice(0, 5)) {
  prepId += 1;
  prep.push({
    id: prepId,
    application_id: app.id,
    stage: pick(["screening", "interview", "final"]),
    pack: { questions: ["Tell us about yourself"] },
    pack_md: "## Prep\n\n- Tell us about yourself",
    model: "mock-llm",
    created_at: iso(int(0, 6)),
  });
}

const offers = [];
let offerId = 0;
for (const app of applications.filter((a) => a.status === "offer").slice(0, 3)) {
  offerId += 1;
  offers.push({
    id: offerId,
    application_id: app.id,
    base: int(80, 120) * 1000,
    bonus: int(5, 20) * 1000,
    equity: "0.1% over 4y",
    currency: "EUR",
    benefits: { vacation_days: 30, remote: "full" },
    deadline: dateOnly(int(5, 20)),
    notes: "",
    created_at: iso(int(0, 3)),
    updated_at: iso(int(0, 3)),
  });
}

const contacts = [];
let contactId = 0;
const RELATIONS = ["recruiter", "referrer", "interviewer", "hiring_manager", "other"];
for (let i = 0; i < 34; i++) {
  const company = pick(COMPANIES);
  contactId += 1;
  contacts.push({
    id: contactId,
    company,
    name: pick(["Anna Kim", "Tom Reed", "Marta Silva", "Jonas Weber", "Priya Nair", "Lukas Meyer", "Sofia Rossi", "Dan Brown", "Yuki Tanaka", "Omar Haddad"]),
    role: pick(["Recruiter", "Engineering Manager", "Staff Engineer", "Talent Partner", "CTO"]),
    email: `contact${contactId}@example.com`,
    link: "https://linkedin.com/in/example",
    relation: pick(RELATIONS),
    notes: "",
    created_at: iso(int(0, 40)),
    updated_at: iso(int(0, 10)),
  });
}
const applicationContacts = [];
for (const app of applications.slice(0, 10)) {
  applicationContacts.push({ application_id: app.id, contact_id: contacts[(app.id * 3) % contacts.length].id });
}

const BUILTIN = {
  jobs: [
    ["All open", { mode: "table", filters: { include_closed: false }, sort: "new", columns: ["title", "company", "location", "salary", "score", "verdict", "source", "seen"], group_by: null }],
    ["New since last run", { mode: "table", filters: { new_only: true }, sort: "new", columns: ["title", "company", "location", "score", "source", "seen"], group_by: null }],
    ["Remote EU", { mode: "table", filters: { remote: "fully_remote", country: "" }, sort: "score", columns: ["title", "company", "location", "salary", "score", "source"], group_by: null }],
    ["Prefilter passed", { mode: "table", filters: { min_score: 3 }, sort: "score", columns: ["title", "company", "location", "score", "source"], group_by: null }],
    ["Hide ghosts", { mode: "table", filters: { hide_ghost: true }, sort: "new", columns: ["title", "company", "location", "salary", "score"], group_by: null }],
  ],
  shortlist: [
    ["To review", { mode: "table", filters: { verdict: "shortlist", has_application: false }, sort: "score", columns: ["title", "company", "score", "reasons"], group_by: null }],
    ["Needs resume", { mode: "table", filters: { verdict: "shortlist", has_resume: false }, sort: "score", columns: ["title", "company", "score"], group_by: null }],
    ["Later", { mode: "table", filters: { verdict: "later" }, sort: "score", columns: ["title", "company", "score"], group_by: null }],
    ["Rejected", { mode: "table", filters: { verdict: "reject" }, sort: "score", columns: ["title", "company", "score"], group_by: null }],
  ],
  pipeline: [
    ["Active", { mode: "board", filters: { status: "active" }, sort: "next_action", columns: ["title", "company", "status", "next_action"], group_by: "status" }],
    ["Waiting on them", { mode: "table", filters: { status: ["applied", "screening"] }, sort: "next_action", columns: ["title", "company", "status", "next_action"], group_by: null }],
    ["Archived", { mode: "table", filters: { status: ["accepted", "rejected", "withdrawn", "ghosted"] }, sort: "updated", columns: ["title", "company", "status"], group_by: null }],
  ],
  people: [
    ["All", { mode: "table", filters: {}, sort: "updated", columns: ["name", "company", "role", "relation"], group_by: null }],
    ["Recruiters", { mode: "table", filters: { relation: "recruiter" }, sort: "updated", columns: ["name", "company", "role"], group_by: null }],
    ["Referrers", { mode: "table", filters: { relation: "referrer" }, sort: "updated", columns: ["name", "company", "role"], group_by: null }],
  ],
  documents: [
    ["All", { mode: "table", filters: {}, sort: "updated", columns: ["title", "kind", "version", "created"], group_by: null }],
    ["Resumes", { mode: "table", filters: { kind: "resume" }, sort: "updated", columns: ["title", "version", "created"], group_by: null }],
    ["Cover letters", { mode: "table", filters: { kind: "cover_letter" }, sort: "updated", columns: ["title", "version", "created"], group_by: null }],
  ],
  companies: [
    ["All", { mode: "table", filters: {}, sort: "name", columns: ["name", "open_jobs", "applications", "contacts"], group_by: null }],
    ["Applied to", { mode: "table", filters: { filter: "applied" }, sort: "name", columns: ["name", "open_jobs", "applications"], group_by: null }],
    ["Hiring now", { mode: "table", filters: { filter: "hiring" }, sort: "open_jobs", columns: ["name", "open_jobs", "applications"], group_by: null }],
  ],
};

const views = [];
let viewId = 0;
for (const [object, defs] of Object.entries(BUILTIN)) {
  defs.forEach(([name, config], index) => {
    viewId += 1;
    views.push({ id: viewId, object, name, config, position: index, builtin: true });
  });
}

const tasks = [];
let taskId = 0;
function createTask(kind, subject, payload, onDone) {
  taskId += 1;
  const task = {
    id: taskId,
    kind,
    status: "queued",
    subject: subject || null,
    payload: payload || {},
    result: null,
    error: null,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    started_at: null,
    finished_at: null,
  };
  tasks.push(task);
  setTimeout(() => {
    task.status = "running";
    task.started_at = new Date().toISOString();
    task.updated_at = task.started_at;
    setTimeout(() => {
      try {
        if (onDone) onDone(task);
        task.status = "done";
      } catch (err) {
        task.status = "failed";
        task.error = String(err && err.message ? err.message : err);
      }
      task.finished_at = new Date().toISOString();
      task.updated_at = task.finished_at;
    }, 1500);
  }, 1500);
  return task;
}

const settings = {
  config_file: "/srv/jobsearchos/config/config.yaml",
  config_exists: true,
  languages: ["en", "ru"],
  values: {
    trawl: { every_hours: 6, heuristic_score: true },
    match: { prefilter_min: 60, per_run: 50, auto_evaluate: true },
    hunt: { follow_up_days: 7, ghost_after_days: 21, auto_prep: true },
    digest: { hour_utc: 7, telegram: true },
  },
  system: { server: "127.0.0.1:8790", data_dir: "/srv/jobsearchos/data", db_path: "/srv/jobsearchos/data/jobsearch.db", trawl_config: "/srv/jobsearchos/config/trawl.yaml" },
  llm: { configured: true, base_url: "https://opencode.ai/zen/v1", model: "mimo-v2.5-free", min_interval: 10 },
  telegram: false,
};

const profile = {
  about_md: "# About\n\nProduct-minded engineer with 5 years in Python and TypeScript.",
  resume_md: "# Resume\n\n## Experience\n\nSenior engineer at Acme.",
  filters: { country: "EU", min_score: 3 },
  contact: { name: "Ada", email: "you@example.com" },
  hash: "abc123",
};

function jobSummary(job) {
  const match = matches.find((m) => m.job_id === job.id);
  const app = applications.find((a) => a.job_id === job.id);
  return {
    ...job,
    match: match ? { score: match.score, verdict: match.verdict, stale: match.profile_hash !== profile.hash } : null,
    application: app ? { id: app.id, status: app.status } : null,
  };
}

function paginate(items, limit, offset) {
  return { total: items.length, items: items.slice(offset, offset + limit) };
}

function num(v, fallback) {
  const n = Number(v);
  return Number.isFinite(n) ? n : fallback;
}

function jobFiltered(params) {
  let items = jobs.slice();
  const view = params.view != null ? views.find((v) => v.id === Number(params.view)) : null;
  const f = { ...(view ? view.config.filters : {}), ...params };
  const q = String(f.q || "").toLowerCase();
  if (q) items = items.filter((j) => `${j.title} ${j.company}`.toLowerCase().includes(q));
  if (f.country) items = items.filter((j) => (j.country || "").toLowerCase() === String(f.country).toLowerCase());
  if (f.remote) items = items.filter((j) => j.remote_type === f.remote);
  if (f.source) items = items.filter((j) => j.source === f.source);
  if (f.skill) items = items.filter((j) => j.skills.some((s) => s.toLowerCase() === String(f.skill).toLowerCase()));
  if (f.days) items = items.filter((j) => now - new Date(j.first_seen_at).getTime() <= num(f.days, 30) * 864e5);
  if (f.new_only === "true" || f.new_only === true) {
    items = items.filter((j) => now - new Date(j.first_seen_at).getTime() <= 3 * 864e5);
  }
  if (f.hide_ghost === "true" || f.hide_ghost === true) items = items.filter((j) => j.ghost.length === 0);
  if (f.include_closed !== "true" && f.include_closed !== true) items = items.filter((j) => j.closed_at === null);
  if (f.min_score) {
    items = items.filter((j) => {
      const m = matches.find((x) => x.job_id === j.id);
      return m && m.score >= num(f.min_score, 0);
    });
  }
  const sort = String(f.sort || view?.config.sort || "new");
  if (sort === "score") items.sort((a, b) => (matches.find((m) => m.job_id === b.id)?.score || 0) - (matches.find((m) => m.job_id === a.id)?.score || 0));
  else if (sort === "updated") items.sort((a, b) => b.last_seen_at.localeCompare(a.last_seen_at));
  else items.sort((a, b) => b.first_seen_at.localeCompare(a.first_seen_at));
  return { items, f, view };
}

function shortlistItems(params) {
  const view = params.view != null ? views.find((v) => v.id === Number(params.view)) : null;
  const f = { ...(view ? view.config.filters : {}), ...params };
  let items = matches.map((m) => {
    const job = jobs.find((j) => j.id === m.job_id) || {};
    const app = applications.find((a) => a.job_id === m.job_id);
    const docs = documents.filter((d) => d.job_id === m.job_id && d.kind === "resume");
    return {
      ...m,
      url: job.url || null,
      location: job.location || null,
      remote_type: job.remote_type || null,
      salary_min: job.salary_min ?? null,
      salary_max: job.salary_max ?? null,
      salary_currency: job.salary_currency ?? null,
      open: job.closed_at == null,
      ghost: job.ghost || [],
      application: app ? { id: app.id, status: app.status } : null,
      has_application: Boolean(app),
      has_resume: docs.length > 0,
      stale: m.profile_hash !== profile.hash,
    };
  });
  if (f.verdict) items = items.filter((m) => (Array.isArray(f.verdict) ? f.verdict.includes(m.verdict) : m.verdict === f.verdict));
  if (f.min_score) items = items.filter((m) => m.score >= num(f.min_score, 0));
  if (f.stale === "true" || f.stale === true) items = items.filter((m) => m.stale);
  if (f.has_application === "true" || f.has_application === true || f.has_application === "false" || f.has_application === false) {
    const want = f.has_application === true || f.has_application === "true";
    items = items.filter((m) => m.has_application === want);
  }
  if (f.has_resume === "true" || f.has_resume === true || f.has_resume === "false" || f.has_resume === false) {
    const want = f.has_resume === true || f.has_resume === "true";
    items = items.filter((m) => m.has_resume === want);
  }
  items.sort((a, b) => b.score - a.score);
  return items;
}

function applicationItems(params) {
  let items = applications.slice();
  {
    const statuses = String(params.status || "active").split(",");
    if (statuses.length === 1 && statuses[0] === "active") items = items.filter((a) => ACTIVE.has(a.status));
    else items = items.filter((a) => statuses.includes(a.status));
  }
  if (params.company) items = items.filter((a) => (a.company || "").toLowerCase() === String(params.company).toLowerCase());
  items.sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  return items;
}

function countsByStatus() {
  const counts = {};
  for (const s of STATUSES) counts[s] = 0;
  for (const a of applications) counts[a.status] += 1;
  return counts;
}

function timelineFor(app) {
  const entries = [];
  const job = jobs.find((j) => j.id === app.job_id);
  if (job) {
    entries.push({ at: job.first_seen_at, actor: "system", kind: "found", title: `Found on ${job.source}`, data: { job_id: job.id } });
    if (job.closed_at) entries.push({ at: job.closed_at, actor: "system", kind: "posting_closed", title: "Posting closed", data: {} });
  }
  const match = matches.find((m) => m.job_id === app.job_id);
  if (match) {
    entries.push({ at: match.updated_at, actor: match.decided_by, kind: "evaluated", title: `Scored ${match.score}/5: ${match.reasons.summary}`, data: { score: match.score } });
  }
  for (const ev of events.filter((e) => e.application_id === app.id)) {
    entries.push({ at: ev.at, actor: ev.actor, kind: ev.type, title: eventTitle(ev), data: ev.data });
  }
  entries.sort((a, b) => b.at.localeCompare(a.at));
  return entries;
}

function eventTitle(ev) {
  if (ev.type === "status_change") return `Status: ${ev.data.from || "?"} → ${ev.data.to || "?"}`;
  if (ev.type === "note") return ev.data.text || "Note";
  if (ev.type === "interview") return ev.data.text || "Interview";
  if (ev.type === "created") return `Application created for ${ev.data.title || "job"}`;
  if (ev.type === "offer_saved") return "Offer saved";
  if (ev.type === "prep_created") return `Prep pack ready: ${ev.data.stage || ""}`;
  return ev.type;
}

function companies() {
  const map = new Map();
  for (const job of jobs) {
    const key = (job.company || "").trim().toLowerCase();
    if (!key) continue;
    if (!map.has(key)) map.set(key, { name: job.company, open_jobs: 0, applications: {}, contacts: 0, last_activity: null, spellings: new Map() });
    const c = map.get(key);
    c.spellings.set(job.company, (c.spellings.get(job.company) || 0) + 1);
    if (!job.closed_at) c.open_jobs += 1;
  }
  for (const app of applications) {
    const key = (app.company || "").trim().toLowerCase();
    if (!key || !map.has(key)) continue;
    const c = map.get(key);
    c.applications[app.status] = (c.applications[app.status] || 0) + 1;
    if (!c.last_activity || app.updated_at > c.last_activity) c.last_activity = app.updated_at;
  }
  for (const contact of contacts) {
    const key = (contact.company || "").trim().toLowerCase();
    if (!key || !map.has(key)) continue;
    map.get(key).contacts += 1;
  }
  const items = [...map.values()].map((c) => {
    let best = c.name;
    let bestN = 0;
    for (const [name, n] of c.spellings) if (n > bestN) { best = name; bestN = n; }
    return { name: best, open_jobs: c.open_jobs, applications: c.applications, contacts: c.contacts, last_activity: c.last_activity };
  });
  return items;
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let data = "";
    req.on("data", (chunk) => { data += chunk; });
    req.on("end", () => {
      if (!data) return resolve({});
      try { resolve(JSON.parse(data)); } catch (err) { reject(err); }
    });
    req.on("error", reject);
  });
}

function send(res, status, body, headers = {}) {
  const payload = body === undefined ? "" : JSON.stringify(body);
  res.writeHead(status, { "Content-Type": "application/json; charset=utf-8", ...headers });
  res.end(payload);
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host || "127.0.0.1"}`);
  const path = url.pathname;
  const params = Object.fromEntries(url.searchParams.entries());
  const method = req.method || "GET";

  const route = (re, fn) => {
    const m = path.match(re);
    if (m) {
      fn(m);
      return true;
    }
    return false;
  };

  try {
    if (method === "GET" && route(/^\/api\/jobs$/, () => {
      const { items } = jobFiltered(params);
      const limit = num(params.limit, 50);
      const offset = num(params.offset, 0);
      send(res, 200, paginate(items.map(jobSummary), limit, offset));
    })) return;

    if (method === "POST" && route(/^\/api\/jobs\/([^/]+)\/evaluate$/, (m) => {
      const job = jobs.find((j) => j.id === m[1]);
      if (!job) return send(res, 404, { error: "job not found" });
      let match = matches.find((x) => x.job_id === job.id);
      if (!match) {
        match = { job_id: job.id, title: job.title, company: job.company, score: int(1, 5), verdict: "shortlist", stage: "llm", reasons: { failed_filters: [], dimensions: {}, pros: [], cons: [], summary: "Evaluated.", keywords: [], note: "" }, profile_hash: profile.hash, model: "mock-llm", decided_by: "system", created_at: new Date().toISOString(), updated_at: new Date().toISOString() };
        matches.push(match);
      }
      match.updated_at = new Date().toISOString();
      send(res, 200, match);
    })) return;

    if (method === "POST" && route(/^\/api\/jobs\/([^/]+)\/tailor$/, async (m) => {
      const job = jobs.find((j) => j.id === m[1]);
      if (!job) return send(res, 404, { error: "job not found" });
      const body = await readBody(req);
      const task = createTask("tailor", `job:${job.id}`, { job_id: job.id, kind: body.kind || "resume" }, (t) => {
        const kind = body.kind || "resume";
        const versions = documents.filter((d) => d.job_id === job.id && d.kind === kind);
        docId += 1;
        documents.push({ id: docId, job_id: job.id, kind, version: versions.length + 1, source_md: `# Tailored ${kind}\n\nFor ${job.company}.`, pdf_path: null, origin: "generated", profile_hash: profile.hash, model: "mock-llm", created_at: new Date().toISOString() });
        t.result = { document_id: docId };
      });
      send(res, 200, { task });
    })) return;

    if (method === "GET" && route(/^\/api\/jobs\/([^/]+)$/, (m) => {
      const job = jobs.find((j) => j.id === m[1]);
      if (!job) return send(res, 404, { error: "job not found" });
      const match = matches.find((x) => x.job_id === job.id);
      const app = applications.find((a) => a.job_id === job.id);
      const docs = documents.filter((d) => d.job_id === job.id);
      const latest = {};
      for (const d of docs) if (!latest[d.kind] || latest[d.kind].version < d.version) latest[d.kind] = d;
      const market = job.salary_min ? { n: int(12, 60), p25: job.salary_min - 5000, p50: Math.round(((job.salary_min || 0) + (job.salary_max || 0)) / 2), p75: (job.salary_max || 0) + 5000, currency: job.salary_currency || "EUR" } : null;
      send(res, 200, { job, match: match || null, documents: Object.values(latest), application: app || null, market });
    })) return;

    if (method === "GET" && route(/^\/api\/shortlist$/, () => {
      const items = shortlistItems(params);
      send(res, 200, paginate(items, num(params.limit, 50), num(params.offset, 0)));
    })) return;

    if (method === "POST" && route(/^\/api\/shortlist\/reevaluate$/, async () => {
      const body = await readBody(req);
      const verdicts = body.verdicts || ["shortlist", "later"];
      const stale = matches.filter((m) => m.profile_hash !== profile.hash && verdicts.includes(m.verdict));
      for (const m of stale) {
        createTask("evaluate", `match:${m.job_id}`, { job_id: m.job_id, force: true }, (t) => {
          m.updated_at = new Date().toISOString();
          m.profile_hash = profile.hash;
          t.result = { job_id: m.job_id };
        });
      }
      send(res, 200, { queued: stale.length });
    })) return;

    if (method === "POST" && route(/^\/api\/verdict$/, async () => {
      const body = await readBody(req);
      const ids = body.job_ids || [];
      for (const id of ids) {
        let match = matches.find((m) => m.job_id === id);
        if (!match) {
          const job = jobs.find((j) => j.id === id);
          if (!job) continue;
          match = { job_id: id, title: job.title, company: job.company, score: int(1, 5), verdict: body.verdict, stage: "manual", reasons: { failed_filters: [], dimensions: {}, pros: [], cons: [], summary: "", keywords: [], note: body.note || "" }, profile_hash: profile.hash, model: null, decided_by: "you", created_at: new Date().toISOString(), updated_at: new Date().toISOString() };
          matches.push(match);
        }
        match.verdict = body.verdict;
        match.stage = "manual";
        match.decided_by = "you";
        match.updated_at = new Date().toISOString();
      }
      send(res, 200, { updated: ids.length });
    })) return;

    if (method === "GET" && route(/^\/api\/documents$/, () => {
      let items = documents.slice();
      if (params.job_id) items = items.filter((d) => d.job_id === params.job_id);
      if (params.kind) items = items.filter((d) => d.kind === params.kind);
      items.sort((a, b) => b.created_at.localeCompare(a.created_at));
      send(res, 200, paginate(items.map(({ source_md, ...d }) => d), num(params.limit, 100), num(params.offset, 0)));
    })) return;

    if (method === "GET" && route(/^\/api\/documents\/(\d+)\/pdf$/, (m) => {
      const doc = documents.find((d) => d.id === Number(m[1]));
      if (!doc || !doc.pdf_path) return send(res, 404, { error: "no pdf" });
      res.writeHead(200, { "Content-Type": "application/pdf" });
      res.end("%PDF-1.4\n% mock\n");
    })) return;

    if (method === "GET" && route(/^\/api\/documents\/(\d+)$/, (m) => {
      const doc = documents.find((d) => d.id === Number(m[1]));
      if (!doc) return send(res, 404, { error: "document not found" });
      send(res, 200, { ...doc, pdf_url: doc.pdf_path ? `/api/documents/${doc.id}/pdf` : null });
    })) return;

    if (method === "PUT" && route(/^\/api\/documents\/(\d+)$/, async (m) => {
      const doc = documents.find((d) => d.id === Number(m[1]));
      if (!doc) return send(res, 404, { error: "document not found" });
      const body = await readBody(req);
      const latest = Math.max(...documents.filter((d) => d.job_id === doc.job_id && d.kind === doc.kind).map((d) => d.version));
      docId += 1;
      const next = { ...doc, id: docId, version: latest + 1, origin: "edited", source_md: body.source_md || doc.source_md, created_at: new Date().toISOString() };
      documents.push(next);
      send(res, 200, next);
    })) return;

    if (method === "GET" && route(/^\/api\/applications$/, () => {
      send(res, 200, paginate(applicationItems(params), num(params.limit, 200), num(params.offset, 0)));
    })) return;

    if (method === "POST" && route(/^\/api\/applications$/, async () => {
      const body = await readBody(req);
      const job = jobs.find((j) => j.id === body.job_id);
      if (!job) return send(res, 404, { error: "job not found" });
      if (applications.some((a) => a.job_id === job.id)) return send(res, 409, { error: "application already exists" });
      appId += 1;
      const app = {
        id: appId, job_id: job.id, title: job.title, company: job.company, url: job.url,
        status: body.status || "draft", channel: body.channel || "site",
        document_ids: body.document_ids || documents.filter((d) => d.job_id === job.id).map((d) => d.id),
        applied_at: body.status && body.status !== "draft" ? new Date().toISOString() : null,
        next_action: null, next_action_at: null, posting_closed_at: job.closed_at,
        notes: body.notes || "", created_at: new Date().toISOString(), updated_at: new Date().toISOString(),
      };
      applications.push(app);
      addEvent(app.id, "created", "you", { title: app.title });
      send(res, 200, app);
    })) return;

    if (method === "GET" && route(/^\/api\/applications\/(\d+)$/, (m) => {
      const app = applications.find((a) => a.id === Number(m[1]));
      if (!app) return send(res, 404, { error: "application not found" });
      const job = jobs.find((j) => j.id === app.job_id) || null;
      send(res, 200, {
        application: app,
        timeline: timelineFor(app),
        prep: prep.filter((p) => p.application_id === app.id),
        offer: offers.find((o) => o.application_id === app.id) || null,
        contacts: contacts.filter((c) => applicationContacts.some((ac) => ac.application_id === app.id && ac.contact_id === c.id)),
        documents: app.document_ids.map((id) => documents.find((d) => d.id === id)).filter(Boolean),
        job,
        market: job && job.salary_min ? { n: 20, p25: job.salary_min - 5000, p50: job.salary_min + 10000, p75: (job.salary_max || job.salary_min) + 5000, currency: job.salary_currency || "EUR" } : null,
      });
    })) return;

    if (method === "PATCH" && route(/^\/api\/applications\/(\d+)$/, async (m) => {
      const app = applications.find((a) => a.id === Number(m[1]));
      if (!app) return send(res, 404, { error: "application not found" });
      const body = await readBody(req);
      if (body.status) {
        const from = app.status;
        app.status = body.status;
        addEvent(app.id, "status_change", "you", { from, to: body.status });
      }
      for (const key of ["next_action", "notes", "channel"]) if (body[key] !== undefined) app[key] = body[key];
      if (body.clear_next_action) { app.next_action = null; app.next_action_at = null; }
      else if (body.next_action_at !== undefined) app.next_action_at = body.next_action_at;
      if (body.document_ids !== undefined) app.document_ids = body.document_ids;
      if (body.note) addEvent(app.id, "note", "you", { text: body.note });
      app.updated_at = new Date().toISOString();
      send(res, 200, app);
    })) return;

    if (method === "DELETE" && route(/^\/api\/applications\/(\d+)$/, (m) => {
      const i = applications.findIndex((a) => a.id === Number(m[1]));
      if (i < 0) return send(res, 404, { error: "application not found" });
      applications.splice(i, 1);
      send(res, 200, { ok: true });
    })) return;

    if (method === "POST" && route(/^\/api\/applications\/(\d+)\/log$/, async (m) => {
      const app = applications.find((a) => a.id === Number(m[1]));
      if (!app) return send(res, 404, { error: "application not found" });
      const body = await readBody(req);
      addEvent(app.id, body.type || "note", "you", { text: body.text || "", stage: body.stage, with: body.with, scheduled_at: body.scheduled_at });
      app.updated_at = new Date().toISOString();
      send(res, 200, { ok: true, timeline: timelineFor(app) });
    })) return;

    if (method === "POST" && route(/^\/api\/applications\/(\d+)\/prep$/, async (m) => {
      const app = applications.find((a) => a.id === Number(m[1]));
      if (!app) return send(res, 404, { error: "application not found" });
      const body = await readBody(req);
      const stage = body.stage || "interview";
      const task = createTask("prep", `application:${app.id}`, { application_id: app.id, stage }, (t) => {
        prepId += 1;
        prep.push({ id: prepId, application_id: app.id, stage, pack: { questions: ["Tell us about yourself"] }, pack_md: "## Prep\n\n- Tell us about yourself", model: "mock-llm", created_at: new Date().toISOString() });
        addEvent(app.id, "prep_created", "agent", { stage });
        t.result = { prep_id: prepId };
      });
      send(res, 200, { task });
    })) return;

    if (method === "PUT" && route(/^\/api\/applications\/(\d+)\/offer$/, async (m) => {
      const app = applications.find((a) => a.id === Number(m[1]));
      if (!app) return send(res, 404, { error: "application not found" });
      const body = await readBody(req);
      let offer = offers.find((o) => o.application_id === app.id);
      if (!offer) {
        offerId += 1;
        offer = { id: offerId, application_id: app.id, base: null, bonus: null, equity: null, currency: null, benefits: {}, deadline: null, notes: "", created_at: new Date().toISOString(), updated_at: new Date().toISOString() };
        offers.push(offer);
      }
      for (const key of ["base", "bonus", "equity", "currency", "benefits", "deadline", "notes"]) if (body[key] !== undefined) offer[key] = body[key];
      if (offer.currency) offer.currency = String(offer.currency).toUpperCase();
      offer.updated_at = new Date().toISOString();
      addEvent(app.id, "offer_saved", "you", { offer_id: offer.id });
      send(res, 200, offer);
    })) return;

    if (method === "POST" && route(/^\/api\/applications\/(\d+)\/counter$/, async (m) => {
      const app = applications.find((a) => a.id === Number(m[1]));
      if (!app) return send(res, 404, { error: "application not found" });
      const body = await readBody(req);
      send(res, 200, { text: `Thanks — based on the market and my experience I was hoping for ${body.target || "a higher base"}.` });
    })) return;

    if (method === "POST" && route(/^\/api\/applications\/(\d+)\/autofill$/, (m) => {
      const app = applications.find((a) => a.id === Number(m[1]));
      if (!app) return send(res, 404, { error: "application not found" });
      send(res, 200, { submitted: false, fields: { total: 19, filled: 18 }, error: "playwright not installed" });
    })) return;

    if (method === "POST" && route(/^\/api\/applications\/(\d+)\/contacts\/(\d+)$/, (m) => {
      const app = applications.find((a) => a.id === Number(m[1]));
      const contact = contacts.find((c) => c.id === Number(m[2]));
      if (!app || !contact) return send(res, 404, { error: "not found" });
      if (!applicationContacts.some((ac) => ac.application_id === app.id && ac.contact_id === contact.id)) {
        applicationContacts.push({ application_id: app.id, contact_id: contact.id });
      }
      send(res, 200, { ok: true });
    })) return;

    if (method === "GET" && route(/^\/api\/offers\/compare$/, () => {
      const ids = params.ids ? String(params.ids).split(",").map(Number) : null;
      const rows = offers
        .filter((o) => !ids || ids.includes(o.application_id))
        .map((o) => {
          const app = applications.find((a) => a.id === o.application_id);
          const total_cash = (o.base || 0) + (o.bonus || 0);
          const days_left = o.deadline ? Math.ceil((new Date(o.deadline).getTime() - now) / 864e5) : null;
          return { application_id: o.application_id, title: app?.title || "", company: app?.company || "", currency: o.currency, base: o.base, bonus: o.bonus, total_cash, equity: o.equity, benefits: o.benefits, deadline: o.deadline, days_left, market: null };
        });
      send(res, 200, rows);
    })) return;

    if (method === "GET" && route(/^\/api\/contacts$/, () => {
      let items = contacts.slice();
      if (params.company) items = items.filter((c) => (c.company || "").toLowerCase() === String(params.company).toLowerCase());
      if (params.relation) items = items.filter((c) => c.relation === params.relation);
      if (params.q) {
        const q = String(params.q).toLowerCase();
        items = items.filter((c) => `${c.name} ${c.company} ${c.role}`.toLowerCase().includes(q));
      }
      if (params.application_id) {
        const ids = applicationContacts.filter((ac) => ac.application_id === Number(params.application_id)).map((ac) => ac.contact_id);
        items = items.filter((c) => ids.includes(c.id));
      }
      items.sort((a, b) => b.updated_at.localeCompare(a.updated_at));
      send(res, 200, paginate(items, 200, 0));
    })) return;

    if (method === "POST" && route(/^\/api\/contacts$/, async () => {
      const body = await readBody(req);
      contactId += 1;
      const contact = { id: contactId, company: body.company || null, name: body.name || "Unnamed", role: body.role || null, email: body.email || null, link: body.link || null, relation: body.relation || "other", notes: body.notes || "", created_at: new Date().toISOString(), updated_at: new Date().toISOString() };
      contacts.push(contact);
      send(res, 200, contact);
    })) return;

    if (method === "GET" && route(/^\/api\/contacts\/(\d+)$/, (m) => {
      const contact = contacts.find((c) => c.id === Number(m[1]));
      if (!contact) return send(res, 404, { error: "contact not found" });
      const appIds = applicationContacts.filter((ac) => ac.contact_id === contact.id).map((ac) => ac.application_id);
      send(res, 200, { ...contact, applications: applications.filter((a) => appIds.includes(a.id)) });
    })) return;

    if (method === "PATCH" && route(/^\/api\/contacts\/(\d+)$/, async (m) => {
      const contact = contacts.find((c) => c.id === Number(m[1]));
      if (!contact) return send(res, 404, { error: "contact not found" });
      const body = await readBody(req);
      for (const key of ["company", "name", "role", "email", "link", "relation", "notes"]) if (body[key] !== undefined) contact[key] = body[key];
      contact.updated_at = new Date().toISOString();
      send(res, 200, contact);
    })) return;

    if (method === "DELETE" && route(/^\/api\/contacts\/(\d+)$/, (m) => {
      const i = contacts.findIndex((c) => c.id === Number(m[1]));
      if (i < 0) return send(res, 404, { error: "contact not found" });
      contacts.splice(i, 1);
      send(res, 200, { ok: true });
    })) return;

    if (method === "GET" && route(/^\/api\/companies$/, () => {
      let items = companies();
      const filter = params.view ? views.find((v) => v.id === Number(params.view))?.config.filters.filter : params.filter;
      if (filter === "applied") items = items.filter((c) => Object.keys(c.applications).length > 0);
      if (filter === "hiring") items = items.filter((c) => c.open_jobs > 0);
      if (params.q) {
        const q = String(params.q).toLowerCase();
        items = items.filter((c) => c.name.toLowerCase().includes(q));
      }
      items.sort((a, b) => b.open_jobs - a.open_jobs);
      send(res, 200, { total: items.length, items });
    })) return;

    if (method === "GET" && route(/^\/api\/today$/, () => {
      const counts = countsByStatus();
      const activeStatuses = ["interview", "final"];
      const interviews = applications.filter((a) => activeStatuses.includes(a.status)).map((a) => {
        const latest = events.filter((e) => e.application_id === a.id && e.type === "interview").sort((x, y) => y.at.localeCompare(x.at))[0];
        return { ...a, latest_interview: latest || null };
      });
      const newShortlist = matches.filter((m) => m.verdict === "shortlist" && now - new Date(m.created_at).getTime() <= 3 * 864e5 && !applications.some((a) => a.job_id === m.job_id));
      const closedPostings = applications.filter((a) => a.posting_closed_at && now - new Date(a.posting_closed_at).getTime() <= 7 * 864e5 && ACTIVE.has(a.status));
      const due = applications.filter((a) => a.next_action_at && new Date(a.next_action_at).getTime() <= now + 2 * 864e5).sort((a, b) => (a.next_action_at || "").localeCompare(b.next_action_at || ""));
      send(res, 200, { ready: applications.filter((a) => a.status === "draft").map((a) => ({ ...a, document_ids: a.document_ids ?? [] })), due, interviews, new_shortlist: newShortlist, closed_postings: closedPostings, tasks: { queued: tasks.filter((t) => t.status === "queued").length, running: tasks.filter((t) => t.status === "running").length, failed_24h: 0 }, counts });
    })) return;

    if (method === "GET" && route(/^\/api\/timeline$/, () => {
      if (params.application_id) {
        const app = applications.find((a) => a.id === Number(params.application_id));
        if (!app) return send(res, 404, { error: "application not found" });
        return send(res, 200, timelineFor(app));
      }
      if (params.job_id) {
        const app = applications.find((a) => a.job_id === params.job_id);
        if (!app) return send(res, 200, []);
        return send(res, 200, timelineFor(app));
      }
      send(res, 200, []);
    })) return;

    if (method === "GET" && route(/^\/api\/search$/, () => {
      const q = String(params.q || "").toLowerCase();
      const jobsFound = q ? jobs.filter((j) => `${j.title} ${j.company}`.toLowerCase().includes(q)).slice(0, 5) : [];
      const appsFound = q ? applications.filter((a) => `${a.title} ${a.company}`.toLowerCase().includes(q)).slice(0, 5) : [];
      const contactsFound = q ? contacts.filter((c) => `${c.name} ${c.company}`.toLowerCase().includes(q)).slice(0, 5) : [];
      const companiesFound = q ? companies().filter((c) => c.name.toLowerCase().includes(q)).slice(0, 5) : [];
      const docsFound = q ? documents.filter((d) => `${d.job_id} ${d.kind}`.toLowerCase().includes(q)).slice(0, 5) : [];
      send(res, 200, {
        jobs: jobsFound.map((j) => ({ type: "job", id: j.id, title: j.title, subtitle: j.company })),
        applications: appsFound.map((a) => ({ type: "application", id: String(a.id), title: a.title, subtitle: a.company })),
        contacts: contactsFound.map((c) => ({ type: "contact", id: String(c.id), title: c.name, subtitle: c.company })),
        companies: companiesFound.map((c) => ({ type: "company", id: c.name, title: c.name, subtitle: `${c.open_jobs} open` })),
        documents: docsFound.map((d) => ({ type: "document", id: String(d.id), title: `${d.kind} v${d.version}`, subtitle: d.job_id })),
      });
    })) return;

    if (method === "GET" && route(/^\/api\/views$/, () => {
      const object = params.object;
      send(res, 200, views.filter((v) => !object || v.object === object).sort((a, b) => a.position - b.position));
    })) return;

    if (method === "POST" && route(/^\/api\/views$/, async () => {
      const body = await readBody(req);
      viewId += 1;
      const view = { id: viewId, object: body.object, name: body.name, config: body.config, position: views.filter((v) => v.object === body.object).length, builtin: false };
      views.push(view);
      send(res, 200, view);
    })) return;

    if (method === "PATCH" && route(/^\/api\/views\/(\d+)$/, async (m) => {
      const view = views.find((v) => v.id === Number(m[1]));
      if (!view) return send(res, 404, { error: "view not found" });
      if (view.builtin) return send(res, 409, { error: "builtin views cannot be edited" });
      const body = await readBody(req);
      for (const key of ["name", "config", "position"]) if (body[key] !== undefined) view[key] = body[key];
      send(res, 200, view);
    })) return;

    if (method === "DELETE" && route(/^\/api\/views\/(\d+)$/, (m) => {
      const i = views.findIndex((v) => v.id === Number(m[1]));
      if (i < 0) return send(res, 404, { error: "view not found" });
      if (views[i].builtin) return send(res, 409, { error: "builtin views cannot be deleted" });
      views.splice(i, 1);
      send(res, 200, { ok: true });
    })) return;

    if (method === "GET" && route(/^\/api\/tasks$/, () => {
      let items = tasks.slice().sort((a, b) => b.id - a.id);
      if (params.status) items = items.filter((t) => t.status === params.status);
      if (params.subject) items = items.filter((t) => t.subject === params.subject);
      send(res, 200, items.slice(0, 50));
    })) return;

    if (method === "GET" && route(/^\/api\/tasks\/(\d+)$/, (m) => {
      const task = tasks.find((t) => t.id === Number(m[1]));
      if (!task) return send(res, 404, { error: "task not found" });
      send(res, 200, task);
    })) return;

    if (method === "POST" && route(/^\/api\/trawl\/run$/, () => {
      const task = createTask("trawl_run", null, {}, (t) => { t.result = { new: 0, gone: 0, closed: [] }; });
      send(res, 200, { task });
    })) return;

    if (method === "GET" && route(/^\/api\/sources$/, () => {
      const sources = SOURCES.map((source) => {
        const history = Array.from({ length: int(1, 12) }, () => int(0, 400));
        const failing = chance(0.1);
        return {
          source,
          status: failing ? "failing" : "ok",
          last_count: history[history.length - 1],
          typical_count: history[0],
          history,
          last_error: failing ? "HTTP 503" : null,
          seconds: 1.2,
        };
      });
      send(res, 200, { sources, runs: Array.from({ length: 10 }, (_, i) => ({ id: i + 1, started_at: iso(9 - i, 7), finished_at: iso(9 - i, 8), new: [140, 96, 120, 88, 75, 110, 64, 92, 58, 81][i], seen: jobs.length - 90 + i * 9, gone: [12, 5, 9, 4, 7, 11, 3, 6, 8, 5][i] })) });
    })) return;

    if (method === "GET" && route(/^\/api\/stats$/, () => {
      send(res, 200, {
        total_open: jobs.filter((j) => !j.closed_at).length,
        sources: SOURCES.length,
        last_run: { id: 1, started_at: iso(0), finished_at: iso(0), new: 0, seen: jobs.length, gone: 0 },
        countries: [],
        source_names: SOURCES,
        counts: countsByStatus(),
      });
    })) return;

    if (method === "GET" && route(/^\/api\/profile$/, () => send(res, 200, profile))) return;

    if (method === "PUT" && route(/^\/api\/profile$/, async () => {
      const body = await readBody(req);
      for (const key of ["about_md", "resume_md", "filters", "contact"]) if (body[key] !== undefined) profile[key] = body[key];
      profile.hash = Math.random().toString(36).slice(2, 8);
      send(res, 200, profile);
    })) return;

    if (method === "GET" && route(/^\/api\/settings$/, () => send(res, 200, settings))) return;

    if (method === "PUT" && route(/^\/api\/settings$/, async () => {
      const body = await readBody(req);
      for (const [section, values] of Object.entries(body)) {
        if (section === "languages") settings.languages = [...new Set(values)].sort();
        else Object.assign(settings.values[section], values);
      }
      send(res, 200, settings);
    })) return;

    if (method === "GET" && route(/^\/api\/meta$/, () => {
      send(res, 200, { version: "0.1.0-mock", typst: true, autofill: false, llm_configured: true, telegram: false, trawl_ready: true });
    })) return;

    if (method === "GET" && route(/^\/api\/insights$/, () => {
      const open = jobs.filter((j) => !j.closed_at);
      const byJob = new Map(matches.map((m) => [m.job_id, m.verdict]));
      const engine = (j) => (Number(j.id.slice(4)) * 37 + 11) % 100;
      const buckets = Array.from({ length: 10 }, (_, b) => ({ from: b * 10, to: b === 9 ? 100 : b * 10 + 9, count: 0, shortlist: 0, reject: 0 }));
      for (const j of open) {
        const b = buckets[Math.min(9, Math.floor(engine(j) / 10))];
        b.count += 1;
        const v = byJob.get(j.id);
        if (v === "shortlist") b.shortlist += 1;
        if (v === "reject") b.reject += 1;
      }
      const verdicts = { shortlist: 0, later: 0, reject: 0, unrated: 0 };
      for (const j of open) verdicts[byJob.get(j.id) ?? "unrated"] += 1;
      const order = ["draft", "applied", "screening", "interview", "final", "offer", "accepted", "rejected", "withdrawn", "ghosted"];
      const medians = { draft: 2.5, applied: 9, screening: 6, interview: 11, final: 5, offer: 3 };
      const stages = order.map((status) => ({ status, count: applications.filter((a) => a.status === status).length, median_days: medians[status] ?? null }));
      const applied = applications.filter((a) => a.status !== "draft").length;
      const replied = applications.filter((a) => !["draft", "applied", "ghosted", "withdrawn"].includes(a.status)).length;
      const weekly = Array.from({ length: 8 }, (_, i) => ({ week: dateOnly(-7 * (7 - i)), applied: [3, 5, 2, 6, 4, 7, 5, 3][i] }));
      send(res, 200, { jobs: { total_open: open.length, scored: matches.length, buckets, verdicts }, pipeline: { stages, applied, replied, reply_rate: applied ? replied / applied : null, weekly } });
    })) return;

    if (method === "GET" && route(/^\/api\/market$/, () => {
      const open = jobs.filter((j) => !j.closed_at);
      const weeks = Array.from({ length: 8 }, (_, i) => {
        const end = 7 * (7 - i);
        return {
          week: dateOnly(-end - 6),
          new: jobs.filter((j) => { const d = (now - Date.parse(j.first_seen_at)) / 864e5; return d >= end && d < end + 7; }).length,
          closed: [14, 9, 17, 11, 8, 13, 10, 12][i],
          posted: [96, 104, 88, 121, 117, 132, 140, 61][i],
        };
      });
      const count = (key) => Object.entries(open.reduce((acc, j) => { if (j[key]) acc[j[key]] = (acc[j[key]] ?? 0) + 1; return acc; }, {}));
      const remote_mix = { fully_remote: 0, hybrid: 0, onsite: 0, unknown: 0 };
      for (const j of open) remote_mix[j.remote_type in remote_mix ? j.remote_type : "unknown"] += 1;
      const companies = count("company").map(([company, n]) => ({ company, count: n })).sort((a, b) => b.count - a.count).slice(0, 8);
      const countries = Object.entries(open.reduce((acc, j) => { if (j.country) acc[j.country] = (acc[j.country] ?? 0) + 1; return acc; }, {}))
        .map(([value, count]) => ({ value, count })).sort((a, b) => b.count - a.count).slice(0, 8);
      const skills = [["Python", 0.41, true], ["TypeScript", 0.37, true], ["PostgreSQL", 0.29, true], ["Kubernetes", 0.24, false], ["React", 0.22, true], ["AWS", 0.21, false], ["Go", 0.17, false], ["LLMs", 0.15, true], ["Terraform", 0.11, false], ["Rust", 0.08, false]]
        .map(([skill, share, in_resume]) => ({ skill, share, jobs: Math.round(share * open.length), in_resume }));
      const salary = ["EUR", "USD", "GBP"].map((currency) => {
        const mids = open.filter((j) => j.salary_currency === currency).map((j) => (j.salary_min + j.salary_max) / 2).sort((a, b) => a - b);
        const q = (p) => Math.round(mids[Math.floor(p * (mids.length - 1))] ?? 0);
        return { currency, count: mids.length, p25: q(0.25), p50: q(0.5), p75: q(0.75) };
      }).filter((b) => b.count >= 3);
      send(res, 200, {
        weeks, countries, skills, salary, remote_mix, companies, total_open: open.length,
        remote_share: open.filter((j) => j.remote_type === "fully_remote").length / Math.max(1, open.length),
        salary_missing: open.filter((j) => !j.salary_currency).length,
      });
    })) return;

    if (method === "GET" && route(/^\/api\/agent$/, () => {
      const days = Array.from({ length: 14 }, (_, i) => ({ day: dateOnly(i - 13), done: [4, 6, 3, 8, 5, 2, 7, 9, 4, 6, 8, 5, 10, 7][i], failed: i === 9 || i === 12 ? 1 : 0, other: i === 13 ? 2 : 0 }));
      const recent = [...events].sort((a, b) => b.at.localeCompare(a.at)).slice(0, 20).map((e) => ({
        at: e.at, actor: e.actor, kind: e.type, status: null,
        title: (applications.find((a) => a.id === e.application_id) ?? {}).title ?? "Application",
        ref: { kind: "application", id: e.application_id },
      }));
      send(res, 200, {
        days,
        by_kind: [{ kind: "evaluate_batch", count: 41, failed: 1 }, { kind: "trawl_run", count: 28, failed: 0 }, { kind: "tailor", count: 17, failed: 1 }, { kind: "prep", count: 6, failed: 0 }],
        recent,
        queue: {
          drafts: applications.filter((a) => a.status === "draft").length,
          documents: Math.min(9, documents.length),
          followups_due: applications.filter((a) => a.next_action_at && a.next_action_at <= dateOnly(0)).length,
          failed_tasks: 2,
        },
      });
    })) return;

    send(res, 404, { error: "not found" });
  } catch (err) {
    send(res, 500, { error: String(err && err.message ? err.message : err) });
  }
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`mock server on http://127.0.0.1:${PORT}`);
});
