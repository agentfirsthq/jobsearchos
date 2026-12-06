import type { CSSProperties, ReactNode } from "react";

export type Tone = "blue" | "red" | "green" | "amber" | "muted";

export function Card({
  title,
  sub,
  action,
  className,
  children,
}: {
  title?: ReactNode;
  sub?: ReactNode;
  action?: ReactNode;
  className?: string;
  children?: ReactNode;
}) {
  return (
    <section className={["d-card", className].filter(Boolean).join(" ")}>
      {title || action ? (
        <header className="d-head">
          <div>
            {title ? <h2 className="d-title">{title}</h2> : null}
            {sub ? <p className="d-sub">{sub}</p> : null}
          </div>
          {action}
        </header>
      ) : null}
      {children}
    </section>
  );
}

export function Big({ value, unit, children }: { value: ReactNode; unit?: ReactNode; children?: ReactNode }) {
  return (
    <div className="d-bigrow">
      <span className="d-big">
        {value}
        {unit ? <small>{unit}</small> : null}
      </span>
      {children ? <span className="d-note">{children}</span> : null}
    </div>
  );
}

export function Pill({ tone, children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`d-pill${tone ? ` d-${tone}` : ""}`}>{children}</span>;
}

type Part = { value: number; tone: Tone };
export type Bar = { label: string; value?: number; parts?: Part[]; title?: string };

function total(bar: Bar): number {
  return bar.parts ? bar.parts.reduce((sum, part) => sum + part.value, 0) : (bar.value ?? 0);
}

/** Vertical bars. Past bars are faded, the last one is solid unless `solid` says otherwise. */
export function Bars({
  bars,
  height = 120,
  solid = (index, count) => index === count - 1,
  axis = true,
  onPick,
}: {
  bars: Bar[];
  height?: number;
  solid?: (index: number, count: number) => boolean;
  axis?: boolean;
  onPick?: (bar: Bar, index: number) => void;
}) {
  const max = Math.max(1, ...bars.map(total));
  return (
    <div className="d-bars-wrap">
      <div className="d-bars" style={{ height }} role="img" aria-label={bars.map((b) => `${b.label}: ${total(b)}`).join(", ")}>
        {bars.map((bar, index) => {
          const parts = bar.parts ?? [{ value: bar.value ?? 0, tone: "blue" as Tone }];
          const filled = solid(index, bars.length);
          const value = total(bar);
          return (
            <button
              type="button"
              key={`${bar.label}-${index}`}
              className={`d-col${filled ? " d-now" : ""}`}
              title={bar.title ?? `${bar.label}: ${value}`}
              onClick={onPick ? () => onPick(bar, index) : undefined}
              disabled={!onPick}
            >
              {filled && value > 0 ? <span className="d-val">{value}</span> : null}
              {parts.map((part, i) =>
                part.value > 0 ? (
                  <i
                    key={i}
                    className={`d-seg d-${part.tone}${filled ? "" : " d-faded"}`}
                    style={{ height: `${(part.value / max) * 100}%` }}
                  />
                ) : null,
              )}
              {value === 0 ? <i className="d-seg d-zero" /> : null}
            </button>
          );
        })}
      </div>
      {axis && bars.length ? (
        <div className="d-axis">
          <span>{bars[0].label}</span>
          {bars.length > 2 ? <span>{bars[Math.floor(bars.length / 2)].label}</span> : null}
          <span>{bars[bars.length - 1].label}</span>
        </div>
      ) : null}
    </div>
  );
}

export type HRow = {
  label: ReactNode;
  value: number;
  display?: ReactNode;
  note?: ReactNode;
  tone?: Tone;
  faded?: boolean;
  onClick?: () => void;
};

export function HBars({ rows, max }: { rows: HRow[]; max?: number }) {
  const top = max ?? (Math.max(0, ...rows.map((row) => row.value)) || 1);
  return (
    <ul className="d-hbars">
      {rows.map((row, index) => {
        const body = (
          <>
            <span className="d-hrow">
              <span className="d-hlabel">{row.label}</span>
              {row.note ? <em>{row.note}</em> : null}
              <b>{row.display ?? row.value.toLocaleString("en-GB")}</b>
            </span>
            <span className="d-track">
              <i
                className={`d-${row.tone ?? "blue"}${row.faded ? " d-faded" : ""}`}
                style={{ width: `${Math.max(row.value > 0 ? 2 : 0, (row.value / top) * 100)}%` } as CSSProperties}
              />
            </span>
          </>
        );
        return (
          <li key={index}>
            {row.onClick ? (
              <button type="button" className="d-hbtn" onClick={row.onClick}>
                {body}
              </button>
            ) : (
              body
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** A headline number with one sentence and the action it calls for. */
export function Insight({
  title,
  value,
  unit,
  lede,
  note,
  cta,
  onCta,
}: {
  title: ReactNode;
  value: ReactNode;
  unit?: ReactNode;
  lede: ReactNode;
  note?: ReactNode;
  cta?: ReactNode;
  onCta?: () => void;
}) {
  return (
    <Card title={title} className="d-insight">
      <Big value={value} unit={unit} />
      <p className="d-lede">{lede}</p>
      {note ? <p className="d-sub d-insight-note">{note}</p> : null}
      {cta ? (
        <button type="button" className="btn btn-primary d-cta" onClick={onCta}>
          {cta}
        </button>
      ) : null}
    </Card>
  );
}

export function NoData({ children }: { children: ReactNode }) {
  return <p className="d-nodata">{children}</p>;
}

export function pct(value: number | null | undefined, digits = 0): string {
  return value === null || value === undefined ? "—" : `${(value * 100).toFixed(digits)}%`;
}

export function shortWeek(iso: string): string {
  const d = new Date(`${iso}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}
