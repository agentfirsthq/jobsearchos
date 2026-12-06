import { useEffect, useState } from "react";
import { invalidate, send, useGet } from "../../api";
import { money, shortDate } from "../../format";
import type { Offer as OfferRecord } from "../../types";

type OfferRow = {
  application_id: number;
  title: string;
  company: string;
  currency: string | null;
  base: number | null;
  bonus: number | null;
  total_cash: number;
  equity: string | null;
  benefits: Record<string, unknown>;
  deadline: string | null;
  days_left: number | null;
  market: null;
};

export function Offer({ applicationId, offer }: { applicationId: number; offer: OfferRecord | null }) {
  const [base, setBase] = useState(offer?.base?.toString() ?? "");
  const [bonus, setBonus] = useState(offer?.bonus?.toString() ?? "");
  const [equity, setEquity] = useState(offer?.equity ?? "");
  const [currency, setCurrency] = useState(offer?.currency ?? "EUR");
  const [deadline, setDeadline] = useState(offer?.deadline?.slice(0, 10) ?? "");
  const [notes, setNotes] = useState(offer?.notes ?? "");
  const [target, setTarget] = useState("");
  const [draft, setDraft] = useState("");
  const [copied, setCopied] = useState(false);
  const comparison = useGet<OfferRow[]>("/api/offers/compare");

  useEffect(() => {
    setBase(offer?.base?.toString() ?? "");
    setBonus(offer?.bonus?.toString() ?? "");
    setEquity(offer?.equity ?? "");
    setCurrency(offer?.currency ?? "EUR");
    setDeadline(offer?.deadline?.slice(0, 10) ?? "");
    setNotes(offer?.notes ?? "");
  }, [offer?.id, offer?.updated_at]);

  const save = () => {
    const payload = {
      base: base ? Number(base) : null,
      bonus: bonus ? Number(bonus) : null,
      equity: equity || null,
      currency: currency || null,
      deadline: deadline || null,
      notes,
    };
    void send<OfferRecord>("PUT", `/api/applications/${applicationId}/offer`, payload)
      .then(() => {
        invalidate("/api/applications");
        invalidate("/api/offers/compare");
        invalidate("/api/timeline");
      })
      .catch(() => undefined);
  };

  const counter = () => {
    void send<{ text: string }>("POST", `/api/applications/${applicationId}/counter`, {
      target: target ? Number(target) : null,
    })
      .then((result) => setDraft(result.text))
      .catch(() => undefined);
  };

  const copy = () => {
    if (!draft || !navigator.clipboard) return;
    void navigator.clipboard
      .writeText(draft)
      .then(() => {
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1500);
      })
      .catch(() => setCopied(false));
  };

  return (
    <div className="offer">
      <section>
        <h3 className="sec-title">Offer</h3>
        <div className="offer-form">
          <label>
            <span className="k">Base</span>
            <input inputMode="numeric" value={base} onChange={(event) => setBase(event.target.value)} />
          </label>
          <label>
            <span className="k">Bonus</span>
            <input inputMode="numeric" value={bonus} onChange={(event) => setBonus(event.target.value)} />
          </label>
          <label>
            <span className="k">Currency</span>
            <input value={currency} onChange={(event) => setCurrency(event.target.value.toUpperCase())} maxLength={3} />
          </label>
          <label>
            <span className="k">Equity</span>
            <input value={equity} onChange={(event) => setEquity(event.target.value)} />
          </label>
          <label>
            <span className="k">Deadline</span>
            <input type="date" value={deadline} onChange={(event) => setDeadline(event.target.value)} />
          </label>
          <label className="offer-notes">
            <span className="k">Notes</span>
            <textarea rows={2} value={notes} onChange={(event) => setNotes(event.target.value)} />
          </label>
        </div>
        <button type="button" className="btn btn-primary" onClick={save}>
          Save offer
        </button>
      </section>

      <section>
        <h3 className="sec-title">Compare offers</h3>
        {comparison.error ? <div className="panel-error">{comparison.error}</div> : null}
        {comparison.data && comparison.data.length > 0 ? (
          <div className="compare-wrap">
            <table className="compare">
              <thead>
                <tr>
                  <th>Role</th>
                  <th>Base</th>
                  <th>Bonus</th>
                  <th>Total</th>
                  <th>Equity</th>
                  <th>Deadline</th>
                </tr>
              </thead>
              <tbody>
                {comparison.data.map((row) => (
                  <tr key={row.application_id}>
                    <td>
                      <b>{row.title}</b>
                      <div className="muted">{row.company}</div>
                    </td>
                    <td>{money(row.base, row.currency)}</td>
                    <td>{money(row.bonus, row.currency)}</td>
                    <td>{money(row.total_cash, row.currency)}</td>
                    <td>{row.equity ?? "—"}</td>
                    <td>
                      {shortDate(row.deadline)}
                      {row.days_left !== null ? <span className="muted"> · {row.days_left}d</span> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted">{comparison.loading ? "Loading offers…" : "No offers to compare yet."}</p>
        )}
      </section>

      <section>
        <h3 className="sec-title">Draft counter</h3>
        <div className="prep-bar">
          <label>
            <span className="k">Target base</span>
            <input inputMode="numeric" value={target} onChange={(event) => setTarget(event.target.value)} />
          </label>
          <button type="button" className="btn" onClick={counter}>
            Draft counter
          </button>
          {draft ? (
            <button type="button" className="btn" onClick={copy}>
              {copied ? "Copied" : "Copy"}
            </button>
          ) : null}
        </div>
        {draft ? <pre className="counter-text">{draft}</pre> : null}
      </section>
    </div>
  );
}
