import { useEffect } from "react";
import { get, invalidate, send } from "./api";
import { go, useRoute } from "./route";
import {
  clearSelection,
  commandOpen,
  createStore,
  selection,
  toggleSelection,
  toast,
} from "./store";
import type { AppStatus, Application, JobDetail } from "./types";
import { loadedList } from "./view/useView";

export const viewCursor = createStore(0);
export const viewReload = createStore(0);

const PIPELINE_STATUSES: AppStatus[] = [
  "draft",
  "applied",
  "screening",
  "interview",
  "final",
  "offer",
];

export function reloadView(): void {
  viewReload.set((tick) => tick + 1);
}

function focusFilter(): void {
  const input = document.getElementById("view-filter");
  if (input instanceof HTMLInputElement) {
    input.focus();
    input.select();
  }
}

function setVerdict(jobId: string, verdict: "shortlist" | "reject"): void {
  void send("POST", "/api/verdict", { job_ids: [jobId], verdict })
    .then(() => {
      invalidate("/api/jobs");
      invalidate("/api/shortlist");
      invalidate("/api/today");
      reloadView();
      toast(verdict === "shortlist" ? "Shortlisted" : "Rejected");
    })
    .catch(() => undefined);
}

function applyToJob(jobId: string): void {
  void get<JobDetail>(`/api/jobs/${encodeURIComponent(jobId)}`)
    .then((detail) => {
      if (detail.application) {
        go({ open: { kind: "application", id: String(detail.application.id) } });
        return;
      }
      return send<Application>("POST", "/api/applications", { job_id: jobId, status: "draft" }).then(
        (application) => {
          invalidate("/api/applications");
          invalidate("/api/jobs");
          invalidate("/api/today");
          reloadView();
          toast("Application created");
          go({ open: { kind: "application", id: String(application.id) } });
        },
      );
    })
    .catch(() => undefined);
}

function setPipelineStatus(applicationId: string, status: AppStatus): void {
  void send("PATCH", `/api/applications/${encodeURIComponent(applicationId)}`, { status })
    .then(() => {
      invalidate("/api/applications");
      invalidate("/api/today");
      reloadView();
      toast("Status updated");
    })
    .catch(() => undefined);
}

function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
}

export function useGlobalKeys(): void {
  const route = useRoute();

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;

      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        commandOpen.set((open) => !open);
        return;
      }

      if (event.key === "Escape") {
        if (route.open) {
          event.preventDefault();
          go({ open: undefined, tab: undefined });
        } else if (commandOpen.get()) {
          event.preventDefault();
          commandOpen.set(() => false);
        } else if (selection.get().size > 0) {
          event.preventDefault();
          clearSelection();
        }
        return;
      }

      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (isTyping(event.target)) return;
      if (commandOpen.get() || route.open) return;

      if (event.key === "/") {
        event.preventDefault();
        focusFilter();
        return;
      }

      const list = loadedList.get();
      if (!list || list.object !== route.object || list.keys.length === 0) return;

      const length = list.keys.length;
      const cursor = Math.min(Math.max(viewCursor.get(), 0), length - 1);
      const key = list.keys[cursor];

      const move = (next: number) => {
        event.preventDefault();
        viewCursor.set(() => Math.min(Math.max(next, 0), length - 1));
      };

      switch (event.key) {
        case "j":
        case "ArrowDown":
          move(cursor + 1);
          return;
        case "k":
        case "ArrowUp":
          move(cursor - 1);
          return;
        case "Enter":
          if (event.target instanceof HTMLButtonElement || event.target instanceof HTMLAnchorElement) return;
          event.preventDefault();
          go({ open: { kind: list.kind, id: key } });
          return;
        case "x":
          if (list.object === "jobs" || list.object === "shortlist") {
            event.preventDefault();
            toggleSelection(key);
          }
          return;
        case "s":
          if (list.object === "jobs" || list.object === "shortlist") {
            event.preventDefault();
            setVerdict(key, "shortlist");
          }
          return;
        case "r":
          if (list.object === "jobs" || list.object === "shortlist") {
            event.preventDefault();
            setVerdict(key, "reject");
          }
          return;
        case "a":
          if (list.object === "jobs" || list.object === "shortlist") {
            event.preventDefault();
            applyToJob(key);
          }
          return;
        default:
          break;
      }

      if (event.key >= "1" && event.key <= "9" && list.object === "pipeline") {
        const status = PIPELINE_STATUSES[Number(event.key) - 1];
        if (status) {
          event.preventDefault();
          setPipelineStatus(key, status);
        }
      }
    };

    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [route.open, route.object]);
}
