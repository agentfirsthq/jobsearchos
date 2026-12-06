import { useGet } from "../api";
import { money } from "../format";
import { go } from "../route";
import type { Market as MarketData, Stats } from "../types";
import { Icon } from "../ui/Icon";
import { Bars, Big, Card, HBars, NoData, Pill, pct, shortWeek } from "../ui/Charts";

function jobsWith(filters: Record<string, string>) {
  go({ object: "jobs", view: undefined, filters, open: undefined, tab: undefined });
}

export function Market() {
  const market = useGet<MarketData>("/api/market", { weeks: 8 });
  const stats = useGet<Stats>("/api/stats");
  const data = market.data;

  if (!data) {
    return <div className="dash">{market.error ? <div className="verror">{market.error}</div> : <div className="vloading">Loading market…</div>}</div>;
  }

  const weeks = data.weeks;
  const last = weeks[weeks.length - 1];
  const prev = weeks[weeks.length - 2];
  const delta = last && prev && prev.new > 0 ? (last.new - prev.new) / prev.new : null;
  const missing = data.skills.filter((s) => !s.in_resume).slice(0, 3);
  // One scale for every currency band so their widths compare; padded so the p25 and p75 ends never touch the track edge.
  const lo = Math.min(...data.salary.map((b) => b.p25)) * 0.8;
  const span = Math.max(...data.salary.map((b) => b.p75)) * 1.1 - lo || 1;
  const at = (value: number) => `${((value - lo) / span) * 100}%`;

  return (
    <div className="dash">
      <div className="dash-grid">
        <Card title="New postings" sub={`Per week, last ${weeks.length} weeks`}>
          <Big value={(last?.new ?? 0).toLocaleString("en-GB")} unit="this week">
            {delta !== null ? <Pill tone={delta >= 0 ? "green" : undefined}>
                {delta >= 0 ? "+" : "−"}
                {pct(Math.abs(delta))} vs last week
              </Pill> : null}
          </Big>
          <Bars
            bars={weeks.map((w) => ({
              label: shortWeek(w.week),
              value: w.new,
              title: `${shortWeek(w.week)}: ${w.new} new, ${w.closed} closed`,
            }))}
          />
        </Card>

        <Card title="Where the jobs are" sub="Open jobs by country">
          <Big value={(stats.data?.total_open ?? 0).toLocaleString("en-GB")} unit="open">
            {data.remote_share !== null ? <Pill>{pct(data.remote_share)} fully remote</Pill> : null}
          </Big>
          {data.countries.length ? (
            <HBars
              rows={data.countries.map((c) => ({
                label: c.value,
                value: c.count,
                onClick: () => jobsWith({ country: c.value }),
              }))}
            />
          ) : (
            <NoData>No country on open jobs yet.</NoData>
          )}
        </Card>

        <Card title="Skills in demand" sub="Share of open jobs. Checked skills are in your resume." className="dash-tall">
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
                note: `${s.jobs} jobs`,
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

        <Card title="Salary bands" sub="Midpoint of posted ranges · p25 – p75">
          {data.salary.length ? (
            <ul className="d-bands">
              {data.salary.map((band) => {
                return (
                  <li key={band.currency}>
                    <span className="d-hrow">
                      <span className="d-hlabel">{band.currency}</span>
                      <em>{band.count} jobs</em>
                      <b>{money(band.p50, band.currency)}</b>
                    </span>
                    <span className="d-track d-band">
                      <i className="d-blue d-faded" style={{ left: at(band.p25), width: `${((band.p75 - band.p25) / span) * 100}%` }} />
                      <i className="d-dot" style={{ left: at(band.p50) }} />
                    </span>
                    <span className="d-axis">
                      <span>p25 {money(band.p25, band.currency)}</span>
                      <span>p75 {money(band.p75, band.currency)}</span>
                    </span>
                  </li>
                );
              })}
            </ul>
          ) : (
            <NoData>Too few postings state a salary with a currency.</NoData>
          )}
          {data.salary_missing ? <p className="d-sub">{data.salary_missing.toLocaleString("en-GB")} open jobs give no salary.</p> : null}
        </Card>

        <Card title="Closed postings" sub="Per week · roles that disappeared">
          <Big value={(last?.closed ?? 0).toLocaleString("en-GB")} unit="this week" />
          <Bars bars={weeks.map((w) => ({ label: shortWeek(w.week), parts: [{ value: w.closed, tone: "muted" }] }))} />
        </Card>
      </div>
    </div>
  );
}
