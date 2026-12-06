import { get, invalidate, send, waitTask } from "../api";
import { reloadView } from "../keys";
import { go } from "../route";
import { runningTasks, toast } from "../store";
import type {
  AppStatus,
  Application,
  ApplicationDetail,
  Contact,
  JobDetail,
  ObjectId,
  OpenKind,
  Task,
  View,
} from "../types";
import { statusLabel } from "../ui/Status";

export type CommandAction = {
  id: string;
  label: string;
  scope?: "record" | "global";
  submenu?: CommandAction[];
  run(): Promise<void> | void;
};

export type CommandContext = {
  open?: { kind: OpenKind; id: string };
  object: ObjectId;
  autofill: boolean;
};

const OBJECTS: { id: ObjectId; label: string }[] = [
  { id: "today", label: "Today" },
  { id: "jobs", label: "Jobs" },
  { id: "shortlist", label: "Shortlist" },
  { id: "pipeline", label: "Pipeline" },
  { id: "companies", label: "Companies" },
  { id: "people", label: "People" },
  { id: "documents", label: "Documents" },
  { id: "sources", label: "Sources" },
  { id: "profile", label: "Profile" },
];

const STATUSES: AppStatus[] = [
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

const DAY = 86_400_000;

function refresh(prefixes: string[], message?: string): void {
  for (const prefix of prefixes) invalidate(prefix);
  reloadView();
  if (message) toast(message);
}

function runTask(
  label: string,
  request: Promise<{ task: Task }>,
  prefixes: string[],
  finished: string,
): void {
  runningTasks.set((count) => count + 1);
  toast(`${label} started`);
  request
    .then(({ task }) => {
      waitTask(task.id, (result) => {
        runningTasks.set((count) => Math.max(0, count - 1));
        for (const prefix of prefixes) invalidate(prefix);
        reloadView();
        if (result.status === "failed") toast(result.error ?? `${label} failed`, "error");
        else toast(finished);
      });
    })
    .catch(() => {
      runningTasks.set((count) => Math.max(0, count - 1));
    });
}

function verdict(jobId: string, value: "shortlist" | "reject"): void {
  void send("POST", "/api/verdict", { job_ids: [jobId], verdict: value })
    .then(() => {
      refresh(
        ["/api/jobs", "/api/shortlist", "/api/today"],
        value === "shortlist" ? "Shortlisted" : "Rejected",
      );
    })
    .catch(() => undefined);
}

async function applyToJob(jobId: string, status: AppStatus): Promise<void> {
  try {
    const detail = await get<JobDetail>(`/api/jobs/${encodeURIComponent(jobId)}`);
    if (detail.application) {
      if (status !== "draft" && detail.application.status !== status) {
        await send("PATCH", `/api/applications/${detail.application.id}`, { status });
      }
      refresh(
        ["/api/applications", "/api/jobs", "/api/today"],
        status === "applied" ? "Marked applied" : "Application opened",
      );
      go({ open: { kind: "application", id: String(detail.application.id) } });
      return;
    }
    const application = await send<Application>("POST", "/api/applications", { job_id: jobId, status });
    refresh(
      ["/api/applications", "/api/jobs", "/api/today"],
      status === "applied" ? "Applied" : "Application created",
    );
    go({ open: { kind: "application", id: String(application.id) } });
  } catch {
    // send() reports the failure as a toast
  }
}

function openPosting(jobId: string): void {
  void get<JobDetail>(`/api/jobs/${encodeURIComponent(jobId)}`)
    .then((detail) => {
      if (detail.job.url) {
        window.open(detail.job.url, "_blank", "noopener,noreferrer");
      } else {
        toast("This job has no posting URL", "error");
      }
    })
    .catch(() => undefined);
}

function jobActions(jobId: string, path: string): CommandAction[] {
  return [
    {
      id: "job-evaluate",
      label: "Evaluate",
      scope: "record",
      run: async () => {
        try {
          await send("POST", `${path}/evaluate`);
          refresh(["/api/jobs", "/api/shortlist", "/api/today"], "Job evaluated");
        } catch {
          // send() reports the failure as a toast
        }
      },
    },
    { id: "job-shortlist", label: "Shortlist", scope: "record", run: () => verdict(jobId, "shortlist") },
    { id: "job-reject", label: "Reject", scope: "record", run: () => verdict(jobId, "reject") },
    {
      id: "job-tailor-resume",
      label: "Tailor resume",
      scope: "record",
      run: () =>
        runTask(
          "Tailoring resume",
          send("POST", `${path}/tailor`, { kind: "resume" }),
          ["/api/jobs", "/api/documents", "/api/timeline"],
          "Resume ready",
        ),
    },
    {
      id: "job-tailor-cover",
      label: "Tailor cover letter",
      scope: "record",
      run: () =>
        runTask(
          "Tailoring cover letter",
          send("POST", `${path}/tailor`, { kind: "cover_letter" }),
          ["/api/jobs", "/api/documents", "/api/timeline"],
          "Cover letter ready",
        ),
    },
    {
      id: "job-application",
      label: "Create application",
      scope: "record",
      run: () => applyToJob(jobId, "draft"),
    },
    {
      id: "job-applied",
      label: "Mark applied",
      scope: "record",
      run: () => applyToJob(jobId, "applied"),
    },
    { id: "job-posting", label: "Open posting", scope: "record", run: () => openPosting(jobId) },
  ];
}

function snooze(path: string, days: number): void {
  const at = new Date(Date.now() + days * DAY).toISOString();
  void send("PATCH", path, { next_action_at: at })
    .then(() => {
      refresh(
        ["/api/applications", "/api/today"],
        `Snoozed ${days} day${days === 1 ? "" : "s"}`,
      );
    })
    .catch(() => undefined);
}

function addContact(path: string): void {
  void get<ApplicationDetail>(path)
    .then((detail) => {
      const name = window.prompt("Contact name");
      if (!name?.trim()) return;
      return send<Contact>("POST", "/api/contacts", {
        name: name.trim(),
        company: detail.job?.company ?? detail.application.company,
        relation: "recruiter",
      }).then((contact) =>
        send("POST", `${path}/contacts/${contact.id}`).then(() => {
          refresh(["/api/contacts", "/api/applications"], "Contact added");
        }),
      );
    })
    .catch(() => undefined);
}

function draftCounter(path: string): void {
  void send<{ text: string }>("POST", `${path}/counter`)
    .then((result) => {
      if (navigator.clipboard !== undefined) {
        void navigator.clipboard.writeText(result.text).catch(() => undefined);
      }
      refresh([], "Counter draft ready");
    })
    .catch(() => undefined);
}

type AutofillResult = { submitted: boolean; fields: { total: number; filled: number }; error?: string };

function applicationActions(path: string, autofill: boolean): CommandAction[] {
  const actions: CommandAction[] = [
    {
      id: "application-status",
      label: "Set status →",
      scope: "record",
      run: () => undefined,
      submenu: STATUSES.map((status) => ({
        id: `application-status-${status}`,
        label: statusLabel(status),
        run: async () => {
          try {
            await send("PATCH", path, { status });
            refresh(["/api/applications", "/api/today"], "Status updated");
          } catch {
            // send() reports the failure as a toast
          }
        },
      })),
    },
    {
      id: "application-note",
      label: "Log note",
      scope: "record",
      run: async () => {
        const text = window.prompt("Log a note");
        if (!text?.trim()) return;
        try {
          await send("POST", `${path}/log`, { type: "note", text: text.trim() });
          refresh(["/api/applications", "/api/timeline", "/api/today"], "Note logged");
        } catch {
          // send() reports the failure as a toast
        }
      },
    },
    { id: "application-snooze-1d", label: "Snooze 1d", scope: "record", run: () => snooze(path, 1) },
    { id: "application-snooze-3d", label: "Snooze 3d", scope: "record", run: () => snooze(path, 3) },
    { id: "application-snooze-1w", label: "Snooze 1w", scope: "record", run: () => snooze(path, 7) },
    {
      id: "application-prep",
      label: "Build prep pack",
      scope: "record",
      run: () =>
        runTask(
          "Building prep pack",
          send("POST", `${path}/prep`, { stage: "interview" }),
          ["/api/applications", "/api/timeline"],
          "Prep pack ready",
        ),
    },
  ];

  if (autofill) {
    actions.push({
      id: "application-autofill",
      label: "Autofill form",
      scope: "record",
      run: async () => {
        try {
          const result = await send<AutofillResult>("POST", `${path}/autofill`);
          const { filled, total } = result.fields;
          if (result.submitted) refresh(["/api/applications"], `Autofilled ${filled}/${total} fields`);
          else toast(result.error ?? `Autofilled ${filled}/${total} fields`, "error");
        } catch {
          // send() reports the failure as a toast
        }
      },
    });
  }

  actions.push(
    { id: "application-contact", label: "Add contact", scope: "record", run: () => addContact(path) },
    { id: "application-counter", label: "Draft counter", scope: "record", run: () => draftCounter(path) },
  );

  return actions;
}

function toggleTheme(): void {
  const root = document.documentElement;
  const current =
    root.dataset.theme ??
    (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const next = current === "dark" ? "light" : "dark";
  root.dataset.theme = next;
  toast(`${next === "dark" ? "Dark" : "Light"} theme`);
}

function globalActions(object: ObjectId): CommandAction[] {
  return [
    ...OBJECTS.map<CommandAction>((item) => ({
      id: `go-${item.id}`,
      label: `Go to ${item.label}`,
      scope: "global",
      run: () => go({ object: item.id, view: undefined, filters: {}, open: undefined }),
    })),
    {
      id: "trawl-run",
      label: "Run trawl now",
      scope: "global",
      run: () =>
        runTask(
          "Trawling",
          send("POST", "/api/trawl/run"),
          ["/api/jobs", "/api/shortlist", "/api/today", "/api/stats", "/api/sources"],
          "Trawl finished",
        ),
    },
    {
      id: "new-view",
      label: "New view",
      scope: "global",
      run: async () => {
        try {
          const view = await send<View>("POST", "/api/views", {
            object,
            name: "New view",
            config: { mode: "table", filters: {}, sort: "new", columns: [], group_by: null },
          });
          invalidate("/api/views");
          toast("View created");
          go({ view: view.id, filters: {} });
        } catch {
          // send() reports the failure as a toast
        }
      },
    },
    { id: "toggle-theme", label: "Toggle theme", scope: "global", run: toggleTheme },
  ];
}

export function actionsFor(ctx: CommandContext): CommandAction[] {
  const record: CommandAction[] = [];
  if (ctx.open?.kind === "job") {
    record.push(...jobActions(ctx.open.id, `/api/jobs/${encodeURIComponent(ctx.open.id)}`));
  } else if (ctx.open?.kind === "application") {
    record.push(
      ...applicationActions(
        `/api/applications/${encodeURIComponent(ctx.open.id)}`,
        ctx.autofill,
      ),
    );
  }
  return [...record, ...globalActions(ctx.object)];
}
