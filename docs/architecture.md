# Architecture

JobSearchOS is three processes glued together by a small app. Each process owns its own tables in one SQLite file. The app is the only place that knows all three.

```
 Trawl (find)              Match (decide + prepare)          Hunt (apply → offer)
 ───────────────           ────────────────────────          ─────────────────────
 sources, ATS boards       fit score vs your profile         application records
 dedup, ghost flags   ──►  shortlist / reject           ──►  form autofill, you submit
 lifecycle (gone,          tailored resume + cover letter    stages, follow-ups, contacts
 closed, reposted)                                           interview prep, offers

 owns: jobs, runs          owns: matches, documents          owns: applications, events,
                                                             contacts, prep, offers
                         \_________________ app _________________/
               profile · one DB · wiring · scheduler · task queue · MCP · HTTP API · web UI
```

## Rules that hold it together

- **Packages never import each other.** `jso_match` and `jso_hunt` depend only on `jso_core`. They take plain records in and write their own tables.
- **Trawl is [jobtrawl](https://github.com/agentfirsthq/jobtrawl)**, used as a pinned dependency. It carries no JobSearchOS code. `app/src/jobsearchos/adapters/trawl.py` is the only module that knows its column names; everything else sees a `JobRecord`.
- **Agents do the work, people approve it.** Every action the UI offers is also an MCP tool. Nothing submits an application on its own: autofill stops before the submit button.

## Layout

```
packages/core     jso_core     records, profile loader, LLM client, MCP plumbing, migrations
packages/match    jso_match    evaluate (filters + LLM rubric), tailor (Markdown → PDF via Typst)
packages/hunt     jso_hunt     pipeline, follow-ups, contacts, prep packs, offers, ATS autofill
app               jobsearchos  CLI, HTTP API, MCP server, wiring, scheduler, tasks, insights
web                            React + Vite UI served by `jso serve`
config                         example configs, copied by `jso init`
```

## Data

One file, `data/jobsearch.db` by default. Each package creates and migrates only its own tables.

| Owner | Tables |
|---|---|
| trawl | `jobs`, `runs`, `run_sources`, `rejected` |
| match | `matches`, `documents` |
| hunt | `applications`, `events`, `contacts`, `prep`, `offers` |
| app | `views`, `tasks`, `kv` |

Application statuses: `draft → applied → screening → interview → final → offer → accepted | rejected | withdrawn | ghosted`.

The profile is `config/profile.md` (free text the LLM reads) plus `config/profile.yaml` (hard filters: roles, countries, remote, minimum salary, stop-companies). Match stores a hash of the profile with each score, so a changed profile marks old scores stale.

## Wiring

`app/src/jobsearchos/wiring.py` is an ordered table of rules that react to domain events:

| Event | Action |
|---|---|
| trawl run finished | queue evaluation of new open jobs that passed the heuristic prefilter |
| trawl marks a job closed | add a `posting_closed` event to its application |
| application moves to interview or final | queue an interview prep pack |
| application moves to offer | open an offer record |
| match shortlists a job | add it to the next Telegram notification |
| you apply to a job match did not shortlist | shortlist it, so the record stays consistent |

The UI, the CLI and the MCP tools all go through the same services, so a card dragged on the board fires the same rules as an agent calling `hunt_update`.

## Processes at runtime

`jso serve` runs the HTTP API, the web UI, the scheduler and a task worker in one process. The scheduler runs a trawl every `trawl.every_hours` and a daily digest. Slow work (LLM evaluation, tailoring, prep packs) goes through the queue in the `tasks` table, so the API never waits on an LLM. `jso mcp` is a separate stdio process over the same database.
