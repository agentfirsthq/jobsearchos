import type { AppStatus } from "../types";
import { Chip } from "./Chip";

type Tone = "neutral" | "accent" | "good" | "warn" | "bad" | "violet";

const LABELS: Record<AppStatus, string> = {
  draft: "Draft",
  applied: "Applied",
  screening: "Screening",
  interview: "Interview",
  final: "Final",
  offer: "Offer",
  accepted: "Accepted",
  rejected: "Rejected",
  withdrawn: "Withdrawn",
  ghosted: "Ghosted",
};

const TONES: Record<AppStatus, Tone> = {
  draft: "neutral",
  applied: "accent",
  screening: "warn",
  interview: "violet",
  final: "violet",
  offer: "good",
  accepted: "good",
  rejected: "bad",
  withdrawn: "neutral",
  ghosted: "bad",
};

export function statusLabel(status: AppStatus): string {
  return LABELS[status];
}

export function Status({ status }: { status: AppStatus }) {
  return <Chip tone={TONES[status]}>{LABELS[status]}</Chip>;
}

export { TONES as statusTones };
