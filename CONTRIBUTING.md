# Contributing

Issues and pull requests are welcome. For anything bigger than a fix, open an issue first so we can agree on the shape.

## Setup

```bash
uv sync
cd web && npm ci
```

## Checks

Run these before opening a pull request. CI runs the same.

```bash
uv run pytest -q
uvx ruff check . && uvx ruff format --check .
cd web && npm run build
```

## Working on the UI

The UI runs against a mock API with fixture data, so you need no database, LLM or trawl run:

```bash
cd web
npm run mock    # mock API on :8790
npm run dev     # Vite dev server, proxies /api to :8790
```

## Rules the code relies on

- **Packages never import each other.** `jso_match` and `jso_hunt` depend only on `jso_core`. Anything that connects them goes in `app/src/jobsearchos/wiring.py`.
- **Every UI action is also an MCP tool.** A new feature adds the service function, the HTTP route and the MCP tool together.
- **Nothing submits an application.** Autofill stops before the submit button; a person always presses it.
- **Resumes never gain facts.** Tailoring may reorder and rephrase, never invent experience.
- **Job collection lives in [jobtrawl](https://github.com/agentfirsthq/jobtrawl).** New sources and detectors go there, not here.

See [docs/architecture.md](docs/architecture.md) for how the pieces fit.
