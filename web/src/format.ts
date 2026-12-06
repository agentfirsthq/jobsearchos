const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

export function relative(value: string | null | undefined): string {
  if (!value) return "";
  const at = new Date(value).getTime();
  if (Number.isNaN(at)) return "";
  const diff = Date.now() - at;
  if (diff < 0) {
    const ahead = -diff;
    if (ahead < HOUR) return `in ${Math.max(1, Math.round(ahead / MINUTE))}m`;
    if (ahead < DAY) return `in ${Math.round(ahead / HOUR)}h`;
    return `in ${Math.round(ahead / DAY)}d`;
  }
  if (diff < MINUTE) return "just now";
  if (diff < HOUR) return `${Math.round(diff / MINUTE)}m ago`;
  if (diff < DAY) return `${Math.round(diff / HOUR)}h ago`;
  if (diff < 30 * DAY) return `${Math.round(diff / DAY)}d ago`;
  if (diff < 365 * DAY) return `${Math.round(diff / (30 * DAY))}mo ago`;
  return `${Math.round(diff / (365 * DAY))}y ago`;
}

export function shortDate(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

export function dateTime(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function salary(min: number | null, max: number | null, currency: string | null): string {
  if (min === null && max === null) return "—";
  const symbol =
    currency === "EUR" ? "€" : currency === "USD" ? "$" : currency === "GBP" ? "£" : currency ? `${currency} ` : "";
  const compact = (n: number) => (n >= 1000 ? `${Math.round(n / 1000)}k` : String(n));
  if (min !== null && max !== null) return `${symbol}${compact(min)}–${compact(max)}`;
  return `${symbol}${compact((min ?? max) as number)}`;
}

export function money(value: number | null | undefined, currency: string | null): string {
  if (value === null || value === undefined) return "—";
  const symbol = currency === "EUR" ? "€" : currency === "USD" ? "$" : currency === "GBP" ? "£" : "";
  const body = value.toLocaleString("en-GB");
  return symbol ? `${symbol}${body}` : currency ? `${currency} ${body}` : body;
}

export function titleCase(value: string): string {
  return value
    .replace(/_/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

const GHOST_LABELS: Record<string, string> = {
  closed: "posting closed",
  reposted: "reposted",
  long_open: "open for a long time",
  no_salary: "no salary listed",
};

export function ghostLabels(codes: string[]): string {
  return codes.map((code) => GHOST_LABELS[code] ?? code.replace(/_/g, " ")).join(", ");
}
