<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img src="assets/logo.svg" alt="kb-mcp" width="140">
  </picture>
</p>

# kb-mcp

**A zero-dependency markdown knowledge base for agent harnesses** — SQLite FTS5 search over a folder of markdown
files, exposed as an MCP server (stdio + HTTP), a CLI, a REST API and a dashboard.

Markdown is the source of truth. The index is disposable. No database server, no embeddings, no background daemon,
no Python dependencies.

```bash
./install.sh                              # one command: uv → pipx → pip --user
kb-mcp --root ~/kb serve --port 8117      # MCP + REST + dashboard
```

[![ci](https://github.com/miomao656/kb-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/miomao656/kb-mcp/actions/workflows/ci.yml)

## What you get

- **Ranked search** — FTS5 BM25 (`title ×10, tags ×5, hosts ×3, body ×1`) + recency boost, diacritic folding,
  tag/domain filters.
- **MCP tools** — `kb_search`, `kb_show`, `kb_list`, `kb_gaps`, `kb_stats`, `kb_put` over stdio or `POST /mcp`.
- **Modern MCP** — dual-era support: `server/discover` and stateless `2026-07-28` requests, plus legacy
  `initialize` clients (`2025-06-18`, `2025-03-26`, `2024-11-05`).
- **Curated by evidence** — every query is logged; `kb_gaps` shows the queries that found nothing (your docs backlog).
- **Safe by default** — reads only; writes need a token file, and every deletion is audited.
- **Safe concurrent writes** — atomic UTF-8 writes, optional SHA-256 ETags (`etag` / `If-Match`) to reject stale
  updates with 409, and a cross-process index lock.
- **Fast** — ~0.08 s rebuild for 300 docs, single-digit-ms HTTP search, no dependencies.

## Install

```bash
./install.sh                     # CLI + library; add --systemd for a user service
./install.sh --print-mcp         # print the MCP JSON for your harness
./install.sh --uninstall
```

Or straight from the release / git:

```bash
uv tool install "git+https://github.com/miomao656/kb-mcp"
python3 -m pip install --user https://github.com/miomao656/kb-mcp/releases/download/v0.3.0/kb_mcp-0.3.0-py3-none-any.whl
```

Python 3.10+, stdlib only.

## 60-second start

```bash
mkdir -p ~/kb/ops && cat > ~/kb/ops/gateway.md <<'MD'
---
id: gateway
title: Gateway configuration
tags: [net]
---

The gateway runs the DNS resolver on port 53.
MD

kb-mcp --root ~/kb reindex
kb-mcp --root ~/kb search "dns resolver"     # ranked hits + snippets
kb-mcp --root ~/kb serve --port 8117         # MCP + REST + dashboard on :8117
```

## Connect an agent

| harness | config |
|---|---|
| DSH | `@deepseek-ai/dsh-mcp-client` entry, `command: kb-mcp`, `args: ["--root", "/home/me/kb", "mcp"]` |
| pi | `pi mcp add kb -- kb-mcp --root /home/me/kb mcp` |
| opencode | `opencode mcp add kb --global -- kb-mcp --root /home/me/kb mcp` |
| generic | `{"mcpServers": {"kb": {"command": "kb-mcp", "args": ["--root", "/home/me/kb", "mcp"]}}}` |
| HTTP-only | `{ "url": "http://127.0.0.1:8117/mcp" }` |

Tool names appear as `kb_search`/`kb_show` (or `mcp__kb__kb_search` in DSH).

## Docs

| doc | contents |
|---|---|
| [ONBOARDING.md](ONBOARDING.md) | five-minute paths: library, CLI, MCP server, systemd service + verify checklist |
| [docs/diagrams/onboarding.html](docs/diagrams/onboarding.html) | illustrated flow: install → index → use → wire a harness |
| [docs/architecture.md](docs/architecture.md) | data model, index lifecycle, ranking, concurrency, security |
| [docs/mcp.md](docs/mcp.md) | tools, JSON-RPC details, protocol negotiation, harness configs |
| [docs/deployment.md](docs/deployment.md) | systemd, exposure/auth, backups, upgrades, Docker |
| [docs/operations.md](docs/operations.md) | curation loop, deletion audit, performance, troubleshooting |
| [USE-CASES.md](USE-CASES.md) | supported contract: 52 use cases → the test proving each |
| [CHANGELOG.md](CHANGELOG.md) | version history |

Writes (opt-in): create `<root>/_meta/token`, then `kb-mcp put`/`POST /put` (REST requires `X-KB-Token`).
Pass `--etag` / `etag` / `If-Match` to make an update conditional on the current document version.
The dashboard is read-only until a token is entered. Bind to localhost or put it behind your own auth.

## Development

```bash
uv run pytest --cov=kb_mcp --cov-branch  # 128 tests, 100 % statement / 99 % branch (gate 95 %)
uv run ruff check src tests
bash -n install.sh
```

MIT licensed.
