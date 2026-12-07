export type ObjectId =
  | "today"
  | "jobs"
  | "shortlist"
  | "pipeline"
  | "companies"
  | "people"
  | "documents"
  | "sources"
  | "profile"
  | "market"
  | "agent"
  | "settings";

export type OpenKind = "job" | "application" | "contact" | "document" | "company";

export type RemoteType = "fully_remote" | "hybrid" | "onsite" | "unknown";
export type Verdict = "shortlist" | "later" | "reject";
export type MatchStage = "filter" | "llm" | "manual";
export type Actor = "you" | "agent" | "system";

export type AppStatus =
  | "draft"
  | "applied"
  | "screening"
  | "interview"
  | "final"
  | "offer"
  | "accepted"
  | "rejected"
  | "withdrawn"
  | "ghosted";

export interface Job {
  id: string;
  title: string;
  company: string | null;
  url: string | null;
  location: string | null;
  remote_type: RemoteType;
  country: string | null;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string | null;
  posted_at: string | null;
  source: string;
  first_seen_at: string;
  is_new: boolean;
  last_seen_at: string;
  closed_at: string | null;
  tags: string[];
  skills: string[];
  score: number | null;
  ghost: string[];
  description?: string | null;
}

export interface MatchSummary {
  score: number | null;
  verdict: Verdict;
  stale: boolean;
}

export interface ApplicationSummary {
  id: number;
  status: AppStatus;
}

export interface JobRow extends Job {
  match: MatchSummary | null;
  application: ApplicationSummary | null;
}

export interface Reasons {
  failed_filters: string[];
  dimensions: Record<string, number>;
  pros: string[];
  cons: string[];
  summary: string;
  keywords: string[];
  note: string;
}

export interface Match {
  job_id: string;
  title: string;
  company: string | null;
  score: number | null;
  verdict: Verdict;
  stage: MatchStage;
  reasons: Reasons;
  profile_hash: string;
  model: string | null;
  decided_by: Actor;
  created_at: string;
  updated_at: string;
}

export interface ShortlistRow extends Match {
  url: string | null;
  location: string | null;
  remote_type: RemoteType | null;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string | null;
  open: boolean;
  ghost: string[];
  application: ApplicationSummary | null;
  has_application: boolean;
  has_resume: boolean;
  stale: boolean;
}

export interface Document {
  id: number;
  job_id: string;
  kind: "resume" | "cover_letter";
  version: number;
  pdf_path: string | null;
  origin: "generated" | "edited";
  profile_hash: string;
  model: string | null;
  created_at: string;
  source_md?: string;
  pdf_url?: string | null;
}

export interface Application {
  id: number;
  job_id: string;
  title: string;
  company: string | null;
  url: string | null;
  status: AppStatus;
  channel: string;
  document_ids: number[];
  applied_at: string | null;
  next_action: string | null;
  next_action_at: string | null;
  posting_closed_at: string | null;
  notes: string;
  created_at: string;
  updated_at: string;
}

export interface Contact {
  id: number;
  company: string | null;
  name: string;
  role: string | null;
  email: string | null;
  link: string | null;
  relation: "recruiter" | "referrer" | "interviewer" | "hiring_manager" | "other";
  notes: string;
  created_at: string;
  updated_at: string;
  applications?: Application[];
}

export interface Prep {
  id: number;
  application_id: number;
  stage: "screening" | "interview" | "final";
  pack: Record<string, unknown>;
  pack_md: string;
  model: string | null;
  created_at: string;
}

export interface Offer {
  id: number;
  application_id: number;
  base: number | null;
  bonus: number | null;
  equity: string | null;
  currency: string | null;
  benefits: Record<string, unknown>;
  deadline: string | null;
  notes: string;
  created_at: string;
  updated_at: string;
}

export interface TimelineEntry {
  at: string;
  actor: Actor;
  kind: string;
  title: string;
  data: Record<string, unknown>;
}

export interface MarketStats {
  n: number;
  p25: number | null;
  p50: number | null;
  p75: number | null;
  currency: string;
}

export interface JobDetail {
  job: Job;
  match: Match | null;
  documents: Document[];
  application: Application | null;
  market: MarketStats | null;
}

export interface ApplicationDetail {
  application: Application;
  timeline: TimelineEntry[];
  prep: Prep[];
  offer: Offer | null;
  contacts: Contact[];
  documents: Document[];
  job: Job | null;
  market: MarketStats | null;
}

export interface Task {
  id: number;
  kind: string;
  status: "queued" | "running" | "done" | "failed";
  subject: string | null;
  payload: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface ViewConfig {
  mode: "table" | "board";
  filters: Record<string, unknown>;
  sort: string;
  columns: string[];
  group_by: string | null;
}

export interface View {
  id: number;
  object: string;
  name: string;
  config: ViewConfig;
  position: number;
  builtin: boolean;
}

export interface Paged<T> {
  total: number;
  items: T[];
}

export interface Today {
  ready: Application[];
  due: Application[];
  interviews: Application[];
  new_shortlist: ShortlistRow[];
  closed_postings: Application[];
  tasks: { queued: number; running: number; failed_24h: number };
  counts: Record<AppStatus, number>;
}

export interface Stats {
  total_open: number;
  sources: number;
  last_run: { id: number; started_at: string; finished_at: string | null; new: number; seen: number; gone: number } | null;
  countries: { value: string; count: number }[];
  source_names: { value: string; count: number }[];
  counts: Record<AppStatus, number>;
}

export interface Meta {
  version: string;
  typst: boolean;
  autofill: boolean;
  llm_configured: boolean;
  telegram: boolean;
  trawl_ready: boolean;
}

export interface SettingsValues {
  trawl: { every_hours: number; heuristic_score: boolean };
  match: { prefilter_min: number; per_run: number; auto_evaluate: boolean };
  hunt: { follow_up_days: number; ghost_after_days: number; auto_prep: boolean };
  digest: { hour_utc: number; telegram: boolean };
}

export interface Settings {
  config_file: string;
  config_exists: boolean;
  values: SettingsValues;
  languages: string[];
  system: { server: string; data_dir: string; db_path: string; trawl_config: string };
  llm: { configured: boolean; base_url: string; model: string; min_interval: number };
  telegram: boolean;
}

export interface Profile {
  about_md: string;
  resume_md: string;
  filters: Record<string, unknown>;
  contact: Record<string, unknown>;
  hash: string;
}

export interface CompanyRow {
  name: string;
  open_jobs: number;
  applications: Record<string, number>;
  contacts: number;
  last_activity: string | null;
  info: CompanyInfo | null;
}

export interface CompanyInfo {
  website: string | null;
  size: string | null;
  funding: string | null;
  hq: string | null;
  linkedin: string | null;
  summary: string | null;
  sources: Record<string, string>;
  enriched_at: string;
}

export interface SearchItem {
  type: "job" | "application" | "contact" | "company" | "document";
  id: string;
  title: string;
  subtitle: string;
}

export interface SearchResults {
  jobs: SearchItem[];
  applications: SearchItem[];
  contacts: SearchItem[];
  companies: SearchItem[];
  documents: SearchItem[];
}

export interface TodayInterview extends Application {
  latest_interview: {
    id: number;
    application_id: number;
    type: string;
    actor: Actor;
    data: Record<string, unknown>;
    at: string;
  } | null;
}

export interface SourceHealth {
  source: string;
  status: "ok" | "empty" | "degraded" | "failing";
  last_count: number;
  typical_count: number;
  history: number[];
  last_error: string | null;
  seconds: number | null;
}

export interface TrawlRun {
  id: number;
  started_at: string;
  finished_at: string | null;
  new: number;
  seen: number;
  gone: number;
}

export interface SourcesResponse {
  sources: SourceHealth[];
  runs: TrawlRun[];
}

export interface ProfileFilters {
  roles: string[];
  exclude_titles: string[];
  countries: string[];
  cities: string[];
  remote: RemoteType[];
  min_salary: number | null;
  min_salary_currency: string;
  languages: string[];
  stop_companies: string[];
}

export interface ProfileContact {
  name: string;
  email: string;
  phone: string;
  location: string;
  linkedin: string;
  github: string;
  website: string;
}

export interface JobsInsight {
  total_open: number;
  scored: number;
  buckets: { from: number; to: number; count: number; shortlist: number; reject: number }[];
  verdicts: { shortlist: number; later: number; reject: number; unrated: number };
}

export interface PipelineInsight {
  stages: { status: AppStatus; count: number; median_days: number | null }[];
  applied: number;
  replied: number;
  reply_rate: number | null;
  weekly: { week: string; applied: number }[];
}

export interface Insights {
  jobs: JobsInsight;
  pipeline: PipelineInsight;
}

export interface Market {
  weeks: { week: string; new: number; closed: number; posted: number }[];
  total_open: number;
  countries: { value: string; count: number }[];
  companies: { company: string; count: number }[];
  remote_share: number | null;
  remote_mix: { fully_remote?: number; hybrid?: number; onsite?: number; unknown?: number };
  skills: { skill: string; jobs: number; share: number; in_resume: boolean }[];
  salary: { currency: string; count: number; p25: number; p50: number; p75: number }[];
  salary_missing: number;
}

export interface AgentActivity {
  days: { day: string; done: number; failed: number; other: number }[];
  by_kind: { kind: string; count: number; failed: number }[];
  recent: {
    at: string;
    actor: Actor;
    kind: string;
    title: string;
    status: string | null;
    ref: { kind: "job" | "application" | "task"; id: string | number } | null;
  }[];
  queue: { drafts: number; documents: number; followups_due: number; failed_tasks: number };
}
