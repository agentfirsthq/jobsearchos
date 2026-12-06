import type { FocusEvent } from "react";
import { invalidate, send } from "../api";
import { dateTime, relative, salary, titleCase } from "../format";
import type { Application, Job } from "../types";

function save(id: number, body: Record<string, unknown>): void {
  void send<Application>("PATCH", `/api/applications/${id}`, body)
    .then(() => {
      invalidate("/api/applications");
      invalidate("/api/jobs");
      invalidate("/api/timeline");
      invalidate("/api/today");
    })
    .catch(() => undefined);
}

export function ApplicationFields({ application }: { application: Application }) {
  const saveNext = (event: FocusEvent<HTMLInputElement>) => {
    const form = event.currentTarget.form;
    if (!form) return;
    const data = new FormData(form);
    save(application.id, {
      next_action: String(data.get("next_action") ?? ""),
      next_action_at: String(data.get("next_action_at") ?? "") || null,
    });
  };

  return (
    <div className="fields">
      <label className="fields-row">
        <span className="k">Status</span>
        <select
          value={application.status}
          onChange={(event) => save(application.id, { status: event.target.value })}
        >
          {[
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
          ].map((status) => (
            <option key={status} value={status}>
              {titleCase(status)}
            </option>
          ))}
        </select>
      </label>

      <label className="fields-row">
        <span className="k">Channel</span>
        <input
          defaultValue={application.channel}
          onBlur={(event) => {
            if (event.currentTarget.value !== application.channel) {
              save(application.id, { channel: event.currentTarget.value });
            }
          }}
        />
      </label>

      <form className="fields-row" onSubmit={(event) => event.preventDefault()}>
        <span className="k">Next action</span>
        <div className="fields-inline">
          <input name="next_action" defaultValue={application.next_action ?? ""} onBlur={saveNext} />
          <input
            name="next_action_at"
            type="date"
            defaultValue={application.next_action_at ? application.next_action_at.slice(0, 10) : ""}
            onBlur={saveNext}
          />
        </div>
      </form>

      <label className="fields-row fields-notes">
        <span className="k">Notes</span>
        <textarea
          rows={3}
          defaultValue={application.notes}
          onBlur={(event) => {
            if (event.currentTarget.value !== application.notes) {
              save(application.id, { notes: event.currentTarget.value });
            }
          }}
        />
      </label>
    </div>
  );
}

export function JobFields({ job }: { job: Job }) {
  const remote =
    job.remote_type === "fully_remote"
      ? "Fully remote"
      : job.remote_type === "hybrid"
        ? "Hybrid"
        : job.remote_type === "onsite"
          ? "Onsite"
          : "Unknown";

  const rows: [string, string, string?][] = [
    ["Location", job.location ?? "—"],
    ["Remote", remote],
    ["Country", job.country || "—"],
    ["Salary", salary(job.salary_min, job.salary_max, job.salary_currency)],
    ["Source", job.source],
    ["Posted", job.posted_at ? dateTime(job.posted_at) : "—"],
    ["First seen", job.first_seen_at ? `${relative(job.first_seen_at)} · ${dateTime(job.first_seen_at)}` : "—"],
  ];

  return (
    <div className="fields">
      {rows.map(([label, value, title]) => (
        <div className="fields-row" key={label}>
          <span className="k">{label}</span>
          <span title={title}>{value}</span>
        </div>
      ))}
    </div>
  );
}
