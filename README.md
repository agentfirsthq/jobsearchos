# JobSearchOS

[![CI](https://github.com/agentfirsthq/jobsearchos/actions/workflows/ci.yml/badge.svg)](https://github.com/agentfirsthq/jobsearchos/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**JobSearchOS is an open-source, self-hosted AI job search assistant and job application tracker.** It finds jobs on 28 job boards and company career pages, scores each one against your profile with an LLM, tailors your resume and cover letter per job, tracks every application in a CRM and prepares you for interviews. Every feature is also an MCP tool, so Claude, Cursor, Codex or any MCP client can run your job search while you review and approve in a web UI. One Docker container, one SQLite file, your data stays on your machine.

![Today: new jobs per run, the pipeline by stage, the agent queue and what is due](docs/screenshots/today.webp)

- **Find.** Collects postings from 28 job boards and from company career pages on Greenhouse, Lever, Ashby, Workable and more, through [jobtrawl](https://github.com/agentfirsthq/jobtrawl). Duplicates are merged; closed postings and likely ghost jobs are flagged.
- **Match.** Hard filters from your profile, then an LLM rubric (role, seniority, stack, location, salary, company) that scores each job 1–5 with reasons. Tailors a resume and cover letter per job, as Markdown and PDF, without inventing facts.
- **Hunt.** A CRM for one job search: pipeline board, follow-ups, contacts, interview prep packs, offers compared against market salaries. Autofills Greenhouse, Lever, Ashby and Workable forms; **you press submit**.
- **Agent-first.** Every action in the UI is also an MCP tool. Point Claude, Cursor or any MCP client at it and let the agent triage, tailor and prepare while you approve.
- **Light.** A standard-library HTTP server, SQLite and a small static React UI. Works with any OpenAI-compatible LLM, including free ones.

## Contents

- [Quick start](#quick-start)
- [Set it up for your search](#set-it-up-for-your-search)
- [Use it from an agent](#use-it-from-an-agent)
- [CLI](#cli)
- [How it works](#how-it-works)
- [Development](#development)
- [How it compares](#how-it-compares)
- [FAQ](#faq)

## Quick start

### Docker

```bash
git clone https://github.com/agentfirsthq/jobsearchos && cd jobsearchos
docker compose run --rm jobsearchos jso init     # writes your configs into ./config
docker compose up -d                             # http://127.0.0.1:8790
```

Configs live in `./config` and the database in `./data`, both mounted into the container. LLM and Telegram settings go in `.env` (see [.env.example](.env.example)).

### uv

```bash
git clone https://github.com/agentfirsthq/jobsearchos && cd jobsearchos
uv sync
(cd web && npm ci && npm run build)
uv run jso init
uv run jso trawl run      # first collection, a few minutes
uv run jso serve          # http://127.0.0.1:8790
```

PDF resumes need [Typst](https://github.com/typst/typst) on `PATH` (the Docker image includes it). Form autofill needs Playwright: `uv sync --extra apply && uv run playwright install chromium`.

## Set it up for your search

`jso init` copies five files into `config/`. Edit them before the first run:

| File | What it holds |
|---|---|
| `profile.md` | Who you are and what you want, in plain words. The LLM reads it when scoring. |
| `profile.yaml` | Hard filters: target roles, excluded titles, countries, remote, minimum salary, stop-companies. Applied before any LLM call. |
| `resume.md` | Your master resume. Tailored copies are made from it and never add facts it does not contain. |
| `trawl.yaml` | Which sources and company boards to collect. See the [jobtrawl README](https://github.com/agentfirsthq/jobtrawl#set-it-up-for-your-search). |
| `config.yaml` | Schedule and limits: trawl interval, prefilter score, LLM evaluations per run, follow-up and ghosting days, digest hour. |

The LLM is optional. Without `LLM_API_KEY`, jobs are still collected and ranked by the heuristic score, and LLM scoring, documents and prep packs stay off. To turn them on, set `LLM_API_KEY` for any OpenAI-compatible endpoint (`LLM_BASE_URL`, `LLM_MODEL`). With only a key, it uses a free model on [OpenCode Zen](https://opencode.ai/zen), throttled by `LLM_MIN_INTERVAL`.

## Use it from an agent

`jso mcp` is an MCP server on stdio. Add it to your client:

```json
{
  "mcpServers": {
    "jobsearchos": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/jobsearchos", "jso", "mcp"]
    }
  }
}
```

With Docker, use `"command": "docker"` and `"args": ["compose", "-f", "/path/to/jobsearchos/docker-compose.yml", "exec", "-T", "jobsearchos", "jso", "mcp"]`.

| Group | Tools |
|---|---|
| Find | `trawl_search`, `trawl_get`, `trawl_new`, `trawl_health`, `trawl_run` |
| Match | `match_evaluate`, `match_shortlist`, `match_set_verdict`, `match_tailor`, `match_documents` |
| Hunt | `hunt_apply`, `hunt_update`, `hunt_pipeline`, `hunt_application`, `hunt_due`, `hunt_prep`, `hunt_offers`, `hunt_contacts` |
| Overview | `os_today`, `os_search`, `os_timeline`, `os_task`, `os_profile`, `os_market`, `os_insights`, `os_agent_activity` |

A good first prompt: *"Look at today's shortlist in JobSearchOS, tailor a resume for the three best fits and prepare the applications. Don't submit anything."* The applications appear in the UI as drafts for you to review and submit.

Every change is logged with its actor, so each job's timeline shows what you did, what the agent did and what the system did.

![Agent tasks: what waits for your approval, agent runs per day and the activity log](docs/screenshots/agent.webp)

<table>
  <tr>
    <td><img src="docs/screenshots/job-panel.webp" alt="Jobs list with the score breakdown of the open job"></td>
    <td><img src="docs/screenshots/pipeline.webp" alt="Pipeline board with reply rate and days in stage"></td>
  </tr>
  <tr>
    <td align="center">Jobs: why a job scored what it did</td>
    <td align="center">Pipeline: every application by stage</td>
  </tr>
</table>

## CLI

Everything in the UI and over MCP also works from the terminal. Output is JSON, so it pipes into `jq`.

```text
jso init                            copy example configs, migrate the database
jso trawl run | search | health     collect jobs, search them, check sources
jso match run | list | show         score jobs against your profile
jso match verdict | tailor          shortlist or reject, tailor a resume or cover letter
jso hunt add | list | show          track applications
jso hunt status | log | today       move stages, log calls and notes, see what is due
jso hunt prep | autofill            build an interview prep pack, fill an application form
jso hunt offer | compare | counter  save offers, compare them, draft a counter
jso hunt contacts | contact-add     recruiters, referrers, interviewers
jso serve                           HTTP API, web UI, scheduler and worker
jso mcp                             MCP server on stdio
jso schedule                        scheduler and worker without HTTP
jso tasks                           background task queue
```

## How it works

![Market: postings per week, countries, salary bands and skills in demand](docs/screenshots/market.webp)

Three processes share one SQLite database and never import each other: **trawl** ([jobtrawl](https://github.com/agentfirsthq/jobtrawl)) finds jobs, **match** decides which are worth it, **hunt** tracks everything from the first application to the offer. A small app wires them together: a finished trawl queues evaluations, an interview stage queues a prep pack, a closed posting shows up on its application. Details in [docs/architecture.md](docs/architecture.md).

```
app/              jobsearchos: CLI, HTTP API, MCP server, wiring, scheduler
packages/core/    shared records, profile, LLM client
packages/match/   scoring and tailoring
packages/hunt/    applications, prep, offers, autofill
web/              React UI
config/           example configs
```

## Development

```bash
uv sync
uv run pytest -q
uvx ruff check . && uvx ruff format --check .
cd web && npm ci && npm run build
```

The UI runs against a mock API with no database: `npm run mock` in one terminal, `npm run dev` in another. See [CONTRIBUTING.md](CONTRIBUTING.md).

## How it compares

| | JobSearchOS | Hosted job trackers | Auto-apply bots |
|---|---|---|---|
| Where your data lives | Your machine, one SQLite file | Vendor cloud | Varies |
| Finds jobs for you | 28 boards + company career pages | Usually you add them | Yes |
| Scores fit with reasons | LLM rubric + hard filters | Some | Rarely |
| Tailored resume per job | Yes, never adds facts | Paid tiers | Generic |
| Submits applications | Never: autofills, you press submit | No | Yes, in bulk |
| Driven by an AI agent | Every action is an MCP tool | No | Own bot only |
| Price | Free, MIT | Subscription | Subscription |

Pick JobSearchOS if you want an AI agent to do the search and the paperwork but keep the final decision, and you are fine running one container.

## FAQ

**How do I use Claude to search for jobs?**
Run `jso mcp` and add it to Claude Desktop or Claude Code as an MCP server (see [Use it from an agent](#use-it-from-an-agent)). Then ask Claude to review today's shortlist, tailor resumes for the best fits and prepare applications. It works the same way in Cursor, Codex CLI and other MCP clients that run local servers.

**Is there a free, open-source alternative to paid job trackers and AI job search tools?**
Yes. JobSearchOS is MIT-licensed and self-hosted. It covers job discovery, fit scoring, resume tailoring, an application pipeline, follow-ups, interview prep and offer comparison in one app.

**Does it apply to jobs automatically?**
No. It fills in Greenhouse, Lever, Ashby and Workable application forms, and you review and press submit. Mass auto-apply gets accounts flagged and wastes recruiters' time.

**Which job boards does it search?**
28 sources, including remote-job boards, regional boards and company career pages on Greenhouse, Lever, Ashby and Workable. You choose them in `config/trawl.yaml`; the collectors live in [jobtrawl](https://github.com/agentfirsthq/jobtrawl).

**Do I need an OpenAI or Anthropic API key?**
No. Without a key, jobs are collected and ranked by a heuristic score. With a key for any OpenAI-compatible endpoint, including free models, you also get LLM scoring, tailored documents and interview prep.

**How does it spot ghost jobs?**
It flags postings that stay open for weeks or get reposted, and marks postings that have closed. Flags are shown, not hidden, so you decide.

**Is my data private?**
Everything is stored in a local SQLite file. Nothing leaves your machine except requests to job boards and, if you configure one, to your LLM provider.

## License

[MIT](LICENSE)
