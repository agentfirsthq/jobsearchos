import type { ReactNode } from "react";
import { useGet } from "../api";
import { money } from "../format";
import { go } from "../route";
import type { Market as MarketData } from "../types";
import { CompanyAvatar } from "../ui/CompanyAvatar";
import { Icon } from "../ui/Icon";
import { Bars, Card, HBars, NoData, Pill, pct, shortWeek, type Tone } from "../ui/Charts";

function jobsWith(filters: Record<string, string>) {
  go({ object: "jobs", view: undefined, filters, open: undefined, tab: undefined });
}

const MODES: { key: keyof MarketData["remote_mix"]; label: string; tone: Tone; filter?: string }[] = [
  { key: "fully_remote", label: "Fully remote", tone: "blue", filter: "fully_remote" },
  { key: "hybrid", label: "Hybrid", tone: "amber", filter: "hybrid" },
  { key: "onsite", label: "On-site", tone: "red", filter: "onsite" },
  { key: "unknown", label: "Not stated", tone: "muted" },
];

function Kpi({ label, value, sub, accent }: { label: string; value: ReactNode; sub?: ReactNode; accent?: boolean }) {
  return (
    <div className={`mkt-kpi${accent ? " mkt-kpi-accent" : ""}`}>
      <span className="mkt-kpi-label">{label}</span>
      <span className="mkt-kpi-value">{value}</span>
      {sub ? <span className="mkt-kpi-sub">{sub}</span> : null}
    </div>
  );
}

const num = (value: number) => value.toLocaleString("en-GB");

export function Market() {
  const market = useGet<MarketData>("/api/market", { weeks: 12 });
  const data = market.data;

  if (!data) {
    return <div className="dash">{market.error ? <div className="verror">{market.error}</div> : <div className="vloading">Loading market…</div>}</div>;
  }

  const weeks = data.weeks;
  const last = weeks[weeks.length - 1];
  const done = weeks.slice(-5, -1);
  // The current week is partial, so it is compared with the average full week before it.
  const usual = done.length ? done.reduce((sum, w) => sum + w.posted, 0) / done.length : 0;
  const mix = data.remote_mix;
  const mixTotal = MODES.reduce((sum, mode) => sum + (mix[mode.key] ?? 0), 0);
  const withSalary = data.total_open ? 1 - data.salary_missing / data.total_open : null;
  const lead = data.salary[0];
  const missing = data.skills.filter((s) => !s.in_resume).slice(0, 3);

  return (
    <div className="dash">
      <div className="mkt-kpis">
        <Kpi
          accent
          label="Open jobs"
          value={num(data.total_open)}
          sub={last?.new ? `${num(last.new)} new to you this week` : "nothing new this week"}
        />
        <Kpi
          label="Posted this week"
          value={num(last?.posted ?? 0)}
          sub={usual ? `a full week averages ${num(Math.round(usual))}` : "by the board's posting date"}
        />
        <Kpi label="Fully remote" value={pct(data.remote_share)} sub="of jobs that state a work mode" />
        <Kpi
          label="State a salary"
          value={pct(withSalary)}
          sub={`${num(data.total_open - data.salary_missing)} of ${num(data.total_open)} open jobs`}
        />
        <Kpi
          label={lead ? `Median ${lead.currency} salary` : "Median salary"}
          value={lead ? money(lead.p50, lead.currency) : "—"}
          sub={lead ? `${money(lead.p25, lead.currency)} – ${money(lead.p75, lead.currency)} middle half` : "too few ranges yet"}
        />
      </div>

      <div className="mkt-grid">
        <Card
          title="Posting activity"
          sub={`Jobs posted per week on the boards, last ${weeks.length} weeks. The current week is still running.`}
          className="mkt-span8"
          action={last?.closed ? <Pill tone="muted">{num(last.closed)} closed this week</Pill> : null}
        >
          <Bars
            height={168}
            bars={weeks.map((w) => ({
              label: shortWeek(w.week),
              value: w.posted,
              title: `Week of ${shortWeek(w.week)}: ${w.posted} posted, ${w.new} new to you, ${w.closed} closed`,
            }))}
          />
        </Card>

        <Card title="Work mode" sub="Open jobs by how they are worked" className="mkt-span4">
          {mixTotal ? (
            <>
              <div className="mkt-stack" role="img" aria-label={MODES.map((m) => `${m.label}: ${mix[m.key] ?? 0}`).join(", ")}>
                {MODES.map((mode) =>
                  mix[mode.key] ? (
                    <i
                      key={mode.key}
                      className={`d-${mode.tone}${mode.key === "unknown" ? " d-faded" : ""}`}
                      style={{ flexGrow: mix[mode.key] }}
                      title={`${mode.label}: ${mix[mode.key]}`}
                    />
                  ) : null,
                )}
              </div>
              <ul className="mkt-legend">
                {MODES.map((mode) => {
                  const count = mix[mode.key] ?? 0;
                  const body = (
                    <>
                      <span className={`mkt-swatch d-${mode.tone}${mode.key === "unknown" ? " d-faded" : ""}`} />
                      <span className="mkt-legend-label">{mode.label}</span>
                      <em>{num(count)}</em>
                      <b>{pct(count / mixTotal)}</b>
                    </>
                  );
                  const filter = mode.filter;
                  return (
                    <li key={mode.key}>
                      {filter && count ? (
                        <button type="button" onClick={() => jobsWith({ remote: filter })}>
                          {body}
                        </button>
                      ) : (
                        <span>{body}</span>
                      )}
                    </li>
                  );
                })}
              </ul>
            </>
          ) : (
            <NoData>No open jobs yet.</NoData>
          )}
        </Card>

        <Card title="Skills in demand" sub="Share of open jobs. Checked skills are in your resume." className="mkt-span4 mkt-tall">
          {data.skills.length ? (
            <HBars
              rows={data.skills.map((s) => ({
                label: (
                  <>
                    {s.skill} {s.in_resume ? <Icon name="check" size={12} className="d-ok" /> : null}
                  </>
                ),
                value: s.share,
                display: pct(s.share, s.share < 0.1 ? 1 : 0),
                note: `${num(s.jobs)} jobs`,
                tone: s.in_resume ? "blue" : "muted",
                onClick: () => jobsWith({ skill: s.skill }),
              }))}
            />
          ) : (
            <NoData>No skills found in open jobs yet.</NoData>
          )}
          {missing.length ? (
            <div className="d-callout">
              Missing from your resume: <b>{missing.map((s) => s.skill).join(", ")}</b>
              <small>Add them to Profile if you have the experience — match scores read the resume.</small>
            </div>
          ) : null}
        </Card>

        <Card title="Where the jobs are" sub="Open jobs by country" className="mkt-span4">
          {data.countries.length ? (
            <HBars
              rows={data.countries.map((c) => ({
                label: c.value === "Worldwide" ? "Anywhere (worldwide)" : c.value,
                value: c.count,
                tone: c.value === "Worldwide" ? "green" : "blue",
                onClick: () => jobsWith({ country: c.value }),
              }))}
            />
          ) : (
            <NoData>No country on open jobs yet.</NoData>
          )}
        </Card>

        <Card title="Who is hiring" sub="Companies with the most open jobs" className="mkt-span4">
          {data.companies.length ? (
            <HBars
              rows={data.companies.map((c) => ({
                label: (
                  <span className="mkt-company">
                    <CompanyAvatar name={c.company} />
                    {c.company}
                  </span>
                ),
                value: c.count,
                onClick: () => jobsWith({ q: c.company }),
              }))}
            />
          ) : (
            <NoData>No companies on open jobs yet.</NoData>
          )}
        </Card>

        <Card
          title="Salary bands"
          sub="Midpoint of posted ranges per currency. The bar is the middle half (p25 – p75), the mark is the median."
          className="mkt-span8"
        >
          {data.salary.length ? (
            <ul className="mkt-bands">
              {data.salary.map((band) => {
                // Each currency has its own scale; padding keeps the labels inside the track.
                const lo = band.p25 * 0.6;
                const span = band.p75 * 1.3 - lo || 1;
                const at = (value: number) => `${((value - lo) / span) * 100}%`;
                return (
                  <li key={band.currency}>
                    <span className="mkt-band-cur">
                      <b>{band.currency}</b>
                      <em>{num(band.count)} jobs</em>
                    </span>
                    <span className="mkt-band-track">
                      <i className="mkt-band-range" style={{ left: at(band.p25), width: `${((band.p75 - band.p25) / span) * 100}%` }} />
                      <i className="mkt-band-mid" style={{ left: at(band.p50) }} />
                      <span className="mkt-band-lbl mkt-band-lbl-start" style={{ left: at(band.p25) }}>
                        {money(band.p25, band.currency)}
                      </span>
                      <span className="mkt-band-lbl" style={{ left: at(band.p75) }}>
                        {money(band.p75, band.currency)}
                      </span>
                    </span>
                    <span className="mkt-band-med">{money(band.p50, band.currency)}</span>
                  </li>
                );
              })}
            </ul>
          ) : (
            <NoData>Too few postings state a salary with a currency.</NoData>
          )}
          {data.salary_missing ? (
            <p className="d-sub mkt-foot">{num(data.salary_missing)} open jobs give no salary and are not counted.</p>
          ) : null}
        </Card>
      </div>
    </div>
  );
}
