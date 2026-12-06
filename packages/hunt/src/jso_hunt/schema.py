"""SQLite migrations for the hunt package."""

MIGRATIONS: list[str] = [
    """
CREATE TABLE applications (
  id               INTEGER PRIMARY KEY,
  job_id           TEXT NOT NULL UNIQUE,
  title            TEXT NOT NULL,          -- snapshot from JobRecord
  company          TEXT,
  url              TEXT,
  status           TEXT NOT NULL CHECK (status IN
                     ('draft','applied','screening','interview','final','offer',
                      'accepted','rejected','withdrawn','ghosted')),
  channel          TEXT NOT NULL DEFAULT 'site' CHECK (channel IN
                     ('ats','site','email','referral','recruiter','other')),
  document_ids_json TEXT NOT NULL DEFAULT '[]',   -- match document ids used for this application
  applied_at       TEXT,
  next_action      TEXT,
  next_action_at   TEXT,                   -- date or datetime; NULL = nothing planned
  posting_closed_at TEXT,
  notes            TEXT NOT NULL DEFAULT '',
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL
);
CREATE INDEX applications_status ON applications(status);
CREATE INDEX applications_next ON applications(next_action_at) WHERE next_action_at IS NOT NULL;

CREATE TABLE events (
  id              INTEGER PRIMARY KEY,
  application_id  INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
  type            TEXT NOT NULL CHECK (type IN
                    ('created','status_change','note','email','call','interview','posting_closed',
                     'documents_changed','prep_created','offer_saved','followup_due','autofill')),
  actor           TEXT NOT NULL CHECK (actor IN ('you','agent','system')),
  data_json       TEXT NOT NULL DEFAULT '{}',
  at              TEXT NOT NULL
);
CREATE INDEX events_app ON events(application_id, at);

CREATE TABLE contacts (
  id          INTEGER PRIMARY KEY,
  company     TEXT,
  name        TEXT NOT NULL,
  role        TEXT,
  email       TEXT,
  link        TEXT,
  relation    TEXT NOT NULL DEFAULT 'other' CHECK (relation IN
                ('recruiter','referrer','interviewer','hiring_manager','other')),
  notes       TEXT NOT NULL DEFAULT '',
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE INDEX contacts_company ON contacts(company COLLATE NOCASE);

CREATE TABLE application_contacts (
  application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
  contact_id     INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
  PRIMARY KEY (application_id, contact_id)
);

CREATE TABLE prep (
  id              INTEGER PRIMARY KEY,
  application_id  INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
  stage           TEXT NOT NULL CHECK (stage IN ('screening','interview','final')),
  pack_json       TEXT NOT NULL,          -- PrepPack as JSON
  pack_md         TEXT NOT NULL,          -- rendered from pack_json
  model           TEXT,
  created_at      TEXT NOT NULL
);
CREATE INDEX prep_app ON prep(application_id, stage, created_at DESC);

CREATE TABLE offers (
  id              INTEGER PRIMARY KEY,
  application_id  INTEGER NOT NULL UNIQUE REFERENCES applications(id) ON DELETE CASCADE,
  base            INTEGER,               -- yearly
  bonus           INTEGER,               -- yearly target
  equity          TEXT,                  -- free text: "0.1% over 4y, 1y cliff"
  currency        TEXT,
  benefits_json   TEXT NOT NULL DEFAULT '{}',   -- {"vacation_days": 30, "remote": "full", ...} free keys
  deadline        TEXT,                  -- date
  notes           TEXT NOT NULL DEFAULT '',
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL
);
""",
]
