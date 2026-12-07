import { useEffect, useRef, useState } from "react";
import { get, invalidate, send, useGet } from "../api";
import { toast } from "../store";
import { Markdown } from "../ui/Markdown";
import type {
  Paged,
  Profile as ProfileData,
  ProfileContact,
  ProfileFilters,
  RemoteType,
  ShortlistRow,
} from "../types";

const REMOTE: { value: RemoteType; label: string }[] = [
  { value: "fully_remote", label: "Fully remote" },
  { value: "hybrid", label: "Hybrid" },
  { value: "onsite", label: "Onsite" },
  { value: "unknown", label: "Unknown" },
];

const CURRENCIES = ["EUR", "USD", "GBP"];

type FilterDraft = {
  roles: string;
  excludeTitles: string;
  countries: string;
  cities: string;
  remote: RemoteType[];
  minSalary: string;
  minSalaryCurrency: string;
  languages: string;
  stopCompanies: string;
};

type Draft = {
  about: string;
  resume: string;
  filters: FilterDraft;
  contact: ProfileContact;
};

function text(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)) : [];
}

function list(value: string): string[] {
  const items = value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  const seen = new Set<string>();
  return items.filter((item) => {
    const key = item.toLowerCase();
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function filtersOf(value: Record<string, unknown>): ProfileFilters {
  const remote = strings(value.remote).filter((item): item is RemoteType =>
    REMOTE.some((option) => option.value === item),
  );
  return {
    roles: strings(value.roles),
    exclude_titles: strings(value.exclude_titles),
    countries: strings(value.countries),
    cities: strings(value.cities),
    remote,
    min_salary: typeof value.min_salary === "number" ? value.min_salary : null,
    min_salary_currency: text(value.min_salary_currency, "EUR"),
    languages: strings(value.languages),
    stop_companies: strings(value.stop_companies),
  };
}

function contactOf(value: Record<string, unknown>): ProfileContact {
  return {
    name: text(value.name),
    email: text(value.email),
    phone: text(value.phone),
    location: text(value.location),
    linkedin: text(value.linkedin),
    github: text(value.github),
    website: text(value.website),
  };
}

function draftOf(profile: ProfileData): Draft {
  const filters = filtersOf(profile.filters);
  return {
    about: profile.about_md,
    resume: profile.resume_md,
    filters: {
      roles: filters.roles.join(", "),
      excludeTitles: filters.exclude_titles.join(", "),
      countries: filters.countries.join(", "),
      cities: filters.cities.join(", "),
      remote: filters.remote,
      minSalary: filters.min_salary === null ? "" : String(filters.min_salary),
      minSalaryCurrency: filters.min_salary_currency,
      languages: filters.languages.join(", "),
      stopCompanies: filters.stop_companies.join(", "),
    },
    contact: contactOf(profile.contact),
  };
}

function MarkdownField({
  label,
  value,
  rows,
  onChange,
}: {
  label: string;
  value: string;
  rows: number;
  onChange(value: string): void;
}) {
  const [preview, setPreview] = useState(false);
  return (
    <section className="profile-sec">
      <div className="profile-sec-head">
        <h2>{label}</h2>
        <button type="button" className="btn btn-ghost" onClick={() => setPreview((on) => !on)}>
          {preview ? "Edit" : "Preview"}
        </button>
      </div>
      {preview ? (
        <div className="md-preview">
          <Markdown text={value} />
        </div>
      ) : (
        <textarea
          className="md-input"
          rows={rows}
          value={value}
          aria-label={label}
          spellCheck={false}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </section>
  );
}

export function Profile() {
  const profile = useGet<ProfileData>("/api/profile");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState(false);
  const [stale, setStale] = useState<number | null>(null);
  const loaded = useRef<string | null>(null);

  useEffect(() => {
    const data = profile.data;
    if (!data || loaded.current === data.hash) return;
    loaded.current = data.hash;
    setDraft(draftOf(data));
  }, [profile.data]);

  const setFilter = <K extends keyof FilterDraft>(key: K, value: FilterDraft[K]) =>
    setDraft((current) =>
      current ? { ...current, filters: { ...current.filters, [key]: value } } : current,
    );

  const setContact = (key: keyof ProfileContact, value: string) =>
    setDraft((current) =>
      current ? { ...current, contact: { ...current.contact, [key]: value } } : current,
    );

  const toggleRemote = (value: RemoteType) =>
    setDraft((current) => {
      if (!current) return current;
      const on = current.filters.remote.includes(value);
      return {
        ...current,
        filters: {
          ...current.filters,
          remote: on
            ? current.filters.remote.filter((item) => item !== value)
            : [...current.filters.remote, value],
        },
      };
    });

  const save = () => {
    if (!draft || saving) return;
    const salary = draft.filters.minSalary.trim();
    const filters: ProfileFilters = {
      roles: list(draft.filters.roles),
      exclude_titles: list(draft.filters.excludeTitles),
      countries: list(draft.filters.countries),
      cities: list(draft.filters.cities),
      remote: draft.filters.remote,
      min_salary: salary === "" || Number.isNaN(Number(salary)) ? null : Number(salary),
      min_salary_currency: draft.filters.minSalaryCurrency,
      languages: list(draft.filters.languages),
      stop_companies: list(draft.filters.stopCompanies),
    };
    setSaving(true);
    void send<ProfileData>("PUT", "/api/profile", {
      about_md: draft.about,
      resume_md: draft.resume,
      filters,
      contact: draft.contact,
    })
      .then(async (saved) => {
        loaded.current = saved.hash;
        setDraft(draftOf(saved));
        toast("Profile saved");
        try {
          const page = await get<Paged<ShortlistRow>>("/api/shortlist", { stale: 1, limit: 0 });
          setStale(page.total);
        } catch {
          setStale(null);
        }
        invalidate("/api/profile");
      })
      .catch(() => undefined)
      .finally(() => setSaving(false));
  };

  const reevaluate = () => {
    if (busy) return;
    setBusy(true);
    void send<{ queued: number }>("POST", "/api/shortlist/reevaluate", {
      verdicts: ["shortlist", "later"],
    })
      .then(() => {
        setStale(0);
        toast("Shortlist re-evaluated");
        invalidate("/api/shortlist");
        invalidate("/api/jobs");
        invalidate("/api/today");
      })
      .catch(() => undefined)
      .finally(() => setBusy(false));
  };

  return (
    <div className="objpage">
      <div className="objbar">
        <span className="vcount">Profile</span>
        {profile.data ? <span className="muted">hash {profile.data.hash}</span> : null}
        <span className="grow" />
        <button type="button" className="btn btn-primary" onClick={save} disabled={!draft || saving}>
          {saving ? "Saving…" : "Save profile"}
        </button>
      </div>

      <div className="objscroll profile-page">
        {profile.error ? <div className="verror">{profile.error}</div> : null}

        {stale !== null && stale > 0 ? (
          <div className="stale-banner" role="status">
            <span>Scores are stale for {stale} jobs</span>
            <button type="button" className="btn" onClick={reevaluate} disabled={busy}>
              {busy ? "Re-evaluating…" : "Re-evaluate shortlist"}
            </button>
          </div>
        ) : null}

        {!draft ? (
          <p className="muted">{profile.loading ? "Loading profile…" : "Profile not found."}</p>
        ) : (
          <>
            <MarkdownField
              label="About"
              value={draft.about}
              rows={10}
              onChange={(value) => setDraft((current) => (current ? { ...current, about: value } : current))}
            />
            <MarkdownField
              label="Resume"
              value={draft.resume}
              rows={14}
              onChange={(value) => setDraft((current) => (current ? { ...current, resume: value } : current))}
            />

            <section className="profile-sec">
              <div className="profile-sec-head">
                <h2>Filters</h2>
              </div>
              <div className="profile-form">
                <label>
                  Roles
                  <input
                    value={draft.filters.roles}
                    placeholder="engineer, developer"
                    onChange={(event) => setFilter("roles", event.target.value)}
                  />
                </label>
                <label>
                  Exclude titles
                  <input
                    value={draft.filters.excludeTitles}
                    placeholder="intern, manager"
                    onChange={(event) => setFilter("excludeTitles", event.target.value)}
                  />
                </label>
                <label>
                  Countries
                  <input
                    value={draft.filters.countries}
                    placeholder="Germany, Netherlands"
                    onChange={(event) => setFilter("countries", event.target.value)}
                  />
                </label>
                <label>
                  Cities for office or hybrid roles
                  <input
                    value={draft.filters.cities}
                    placeholder="Berlin, Amsterdam"
                    onChange={(event) => setFilter("cities", event.target.value)}
                  />
                </label>
                <label>
                  Languages
                  <input
                    value={draft.filters.languages}
                    placeholder="en, de"
                    onChange={(event) => setFilter("languages", event.target.value)}
                  />
                </label>
                <label>
                  Stop companies
                  <input
                    value={draft.filters.stopCompanies}
                    onChange={(event) => setFilter("stopCompanies", event.target.value)}
                  />
                </label>
                <label>
                  Min salary
                  <input
                    type="number"
                    min="0"
                    value={draft.filters.minSalary}
                    onChange={(event) => setFilter("minSalary", event.target.value)}
                  />
                </label>
                <label>
                  Currency
                  <select
                    value={draft.filters.minSalaryCurrency}
                    onChange={(event) => setFilter("minSalaryCurrency", event.target.value)}
                  >
                    {CURRENCIES.map((currency) => (
                      <option key={currency} value={currency}>
                        {currency}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="profile-remote">
                  <span>Remote</span>
                  <div className="profile-checks">
                    {REMOTE.map((option) => (
                      <label key={option.value} className="check">
                        <input
                          type="checkbox"
                          checked={draft.filters.remote.includes(option.value)}
                          onChange={() => toggleRemote(option.value)}
                        />
                        {option.label}
                      </label>
                    ))}
                  </div>
                </div>
              </div>
            </section>

            <section className="profile-sec">
              <div className="profile-sec-head">
                <h2>Contact</h2>
              </div>
              <div className="profile-form">
                {(
                  [
                    ["name", "Name"],
                    ["email", "Email"],
                    ["phone", "Phone"],
                    ["location", "Location"],
                    ["linkedin", "LinkedIn"],
                    ["github", "GitHub"],
                    ["website", "Website"],
                  ] as [keyof ProfileContact, string][]
                ).map(([key, label]) => (
                  <label key={key}>
                    {label}
                    <input
                      value={draft.contact[key]}
                      type={key === "email" ? "email" : key === "website" || key === "linkedin" || key === "github" ? "url" : "text"}
                      onChange={(event) => setContact(key, event.target.value)}
                    />
                  </label>
                ))}
              </div>
            </section>
          </>
        )}
      </div>
    </div>
  );
}
