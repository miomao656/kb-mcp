# Onboarding — a searchable KB in five minutes

`kb-scout` turns a folder of markdown files into a ranked knowledge base that any agent can call over MCP. Markdown is
the source of truth; the SQLite index is disposable. Pick the track that matches what you need.

```mermaid
flowchart LR
  A[install<br/>install.sh or pip] --> B[point at a docs folder<br/>KB_ROOT]
  B --> C[index<br/>kb-scout reindex]
  C --> D[use: CLI / MCP / REST]
  D --> E[connect a harness<br/>stdio or HTTP]
```

The full illustrated flow is in [docs/diagrams/onboarding.html](docs/diagrams/onboarding.html).

## Track A — as a library (3 lines of Python)

```sh
python3 -m pip install --user "git+https://github.com/miomao656/kb-scout"
```

```python
from kb_scout import KB
kb = KB("~/kb")
kb.search("dns gateway", limit=5)["hits"]        # ranked ids + snippets
kb.show("gateway")["body"]                        # full document
```

Use it in your own script/tool; no server, no dependencies beyond the standard library.

## Track B — as a CLI over a folder of notes

```sh
./install.sh                                   # uv → pipx → pip, whichever exists
export KB_ROOT=~/kb                            # markdown tree; default ~/.kb
kb-scout reindex                                 # build the index
kb-scout search "switch uplink"                  # ranked hits
kb-scout show gateway                            # one document
kb-scout stats                                   # docs, domains, build time
```

Write access is opt-in: create `<KB_ROOT>/_meta/token` (chmod 600) and pass `--token` to `put`/`delete`.

## Track C — as an MCP server for agents

```sh
# serve MCP + REST + dashboard on localhost
kb-scout serve --bind 127.0.0.1 --port 8117
# or stdio (what harnesses spawn)
kb-scout mcp
```

Wire a harness:

| harness | how |
|---|---|
| DSH | `@deepseek-ai/dsh-mcp-client` entry with `command: kb-scout`, `args: ["--root", "/home/me/kb", "mcp"]` |
| pi | `pi mcp add kb -- kb-scout --root /home/me/kb mcp` |
| opencode | `opencode mcp add kb --global -- kb-scout --root /home/me/kb mcp` |
| generic JSON | `{"mcpServers": {"kb": {"command": "kb-scout", "args": ["--root", "/home/me/kb", "mcp"]}}}` |
| HTTP-only client | `{ "url": "http://127.0.0.1:8117/mcp" }` |

Tools: `kb_search`, `kb_show` (optional `max_chars`), `kb_list`, `kb_gaps`, `kb_stats`, `kb_put` (token-gated).

## Track D — as a long-running service

```sh
./install.sh --systemd          # systemd --user unit on 127.0.0.1:8117
curl -s 127.0.0.1:8117/health   # {"ok": true, "docs": N, ...}
```

Keep it alive after logout with `sudo loginctl enable-linger $(id -un)`. Full deployment notes:
[docs/deployment.md](docs/deployment.md).

## Verify checklist

| check | expected |
|---|---|
| `kb-scout --version` | the version you installed |
| `kb-scout reindex` | `rebuilt` (first time) then `up to date` |
| `kb-scout search <word>` | hits with ids and snippets; `n` matches the real count |
| `curl -s 127.0.0.1:8117/health` | `ok: true`, `docs` > 0 |
| MCP `initialize` | negotiated protocol version, `serverInfo.version` = installed version |
| `kb-scout doctor` | `ok`, or a list of duplicate ids / unsafe ids / secret-looking lines |

## Curation loop (why it stays useful)

Every search is logged. `kb-scout gaps --days 7` shows the queries that found nothing — that is your documentation
backlog, ranked by frequency. Write the doc, reindex, and the next agent finds it. Details:
[docs/operations.md](docs/operations.md).

## Troubleshooting

| symptom | fix |
|---|---|
| new document missing from search | wait ≤30 s (lazy rebuild) or `kb-scout reindex --force` |
| no results at all | `kb-scout stats` (docs count), `kb-scout doctor`, check `KB_ROOT` |
| `kb_put` refuses | no token file, or the MCP client sent no token |
| REST `/put` returns 403 | send `X-KB-Token`; `serve --token` is only the MCP fallback |
| 413 from `/mcp` | request over 2 MB — write documents with `/put`, not one MCP frame |
| port busy | `kb-scout serve --port 8120` |
