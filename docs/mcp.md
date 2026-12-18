# MCP integration

kb-scout speaks the Model Context Protocol over **stdio** (what harnesses spawn) and **streamable HTTP** (what remote
agents and Open WebUI use). Both transports share one tool surface from `kb_scout/tools.py`; a tool call behaves the
same on either.

## Tools

| tool | arguments | result |
|---|---|---|
| `kb_search` | `query` (required), `limit` (8, max 50), `offset` (0), `tags`, `domain`, `host`, `relax` (true) | JSON `{query, n, hits, returned, offset, next_offset, relaxed, limit}` |
| `kb_show` | `id` (required), `max_chars` (0 = to end), `offset` (0) | markdown title/metadata/body plus structured `{...,etag,body,offset,next_offset,total_chars,truncated}` |
| `kb_list` | `tag`, `domain`, `limit` (100, max 500), `offset` (0) | JSON `{docs, total, count, offset, next_offset}` |
| `kb_gaps` | `days` (7), `limit` (30, max 100) | JSON `{days, limit, misses:[[count, query]], frequent:[[count, query]]}` |
| `kb_stats` | — | JSON: doc count, bytes, domains, tags, index path/build time, `writes_enabled`, query+prune counts |
| `kb_put` | `text` (full markdown incl. frontmatter), `etag` (optional), `path` (optional, new docs only), `dry_run` (false) | JSON `{ok, id, path, etag, created}` or `{ok:false, code, error}`; needs a write token; stale `etag` gives 409 |

Tool results carry `structuredContent` alongside the text block; every tool also has a `title` and
`annotations` (`readOnlyHint` for read tools, `destructiveHint` for `kb_put`) and an `outputSchema`. Failures (missing document,
refused write, invalid arguments) set `isError: true` and include a structured error payload. `initialize`
and modern `server/discover` include the same concise `instructions` string telling agents how to search,
continue long documents, read `kb_gaps`, and use ETag-protected writes.

Search terms are ANDed for coverage; when no non-meta document matches all terms and `relax` is true,
the server retries with OR and returns `relaxed: true`. `n` is the total match count; `returned` is the
page size; use `offset`/`next_offset` to page. `kb_show` uses character offsets (`offset` and `next_offset`)
and returns `total_chars` and `truncated`; `kb_put.path` is only used when creating a new document and must be
a safe relative `.md` path under `KB_ROOT` (for example `ops/gateway.md`).

`kb_put dry_run=true` validates the token, target path, existing-document conflict and ETag, then returns the
target/created/etag without writing. Documents are also exposed as resources: `resources/list` returns
`{resources:[{uri:"kb://doc/<id>",name,title,description,mimeType:"text/markdown"}]}`,
`resources/templates/list` advertises `kb://doc/{id}`, and `resources/read` accepts
`{"uri":"kb://doc/<id>"}` and returns `contents:[{uri,mimeType,text}]` (body). Both legacy and modern
transports support these methods; server capabilities advertise `resources: {}`.

There is deliberately **no delete tool**: removing documents is an operator action (`kb-scout delete`, `POST /delete`).

## Wire protocol

- JSON-RPC 2.0. Legacy clients use `initialize`, `ping`, `tools/list`, `tools/call`, plus
  `notifications/*` (no reply) and the empty listings `resources/list`, `resources/templates/list`, `prompts/list`.
  Legacy `initialize` echoes a supported `2025-06-18` / `2025-03-26` / `2024-11-05` or answers
  `2025-06-18`.
- Modern `2026-07-28` clients use per-request `_meta` (`io.modelcontextprotocol/protocolVersion`,
  `clientCapabilities`), `server/discover`, and stateless `tools/list` / `tools/call`. Modern results include
  `resultType: "complete"` and `_meta["io.modelcontextprotocol/serverInfo"]`. `initialize`/`ping` are not part
  of the modern path. Unsupported versions return `-32022` with the supported list; missing capabilities
  return `-32602`. `serverInfo.version` is the package version.
- Batches are supported. Notifications get `202 Accepted` (HTTP) or no line (stdio).
- Unknown methods return `-32601`; tool failures return an `isError: true` content block so the agent can recover
  without a broken session.
- HTTP: `POST /mcp` with `Accept: text/event-stream` answers a single SSE frame (`event: message`), otherwise plain
  JSON. Modern HTTP requests must send `MCP-Protocol-Version` matching the request `_meta` (mismatch is
  `400` / `-32020`). Bodies may use `Content-Length` or `Transfer-Encoding: chunked`; malformed lengths/chunking
  are `400`, anything over 2 MB is `413`.

## stdio config (one JSON object, any harness)

```json
{
  "mcpServers": {
    "kb": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/miomao656/kb-scout", "kb-scout",
               "--root", "/home/me/kb", "mcp"]
    }
  }
}
```

If the package is installed (`./install.sh`), use `{"command": "kb-scout", "args": ["--root", "/home/me/kb", "mcp"]}`.
`kb-scout harness dsh|pi|opencode|generic` prints a copy-paste config/command for the selected harness
without editing your files; the command uses the current `--root`/`KB_ROOT` and installed command path.
Harness-specific notes:

- **DSH**: mount through `@deepseek-ai/dsh-mcp-client` in `~/.dsh/cordis.patch.yml` with `serverName: kb`,
  `transport: stdio`, `command: kb-scout`, `args: ["--root", "/home/me/kb", "mcp"]`. Tool names become
  `mcp__kb__kb_search` etc.
- **pi**: `pi mcp add kb -- kb-scout --root /home/me/kb mcp`.
- **opencode**: `opencode mcp add kb --global -- kb-scout --root /home/me/kb mcp`.

## HTTP

```sh
kb-scout --root ~/kb serve --bind 127.0.0.1 --port 8117
curl -s localhost:8117/mcp -H 'content-type: application/json' \
     -d '{"jsonrpc":"2.0","id":1,"method":"tools/call",
          "params":{"name":"kb_search","arguments":{"query":"dns gateway"}}}'
```

Remote MCP clients take `{ "url": "http://host:8117/mcp" }`. REST stays available for scripts:
`/search?q=&tags=&domain=&limit=`, `/show?id=&max_chars=`, `/list`, `/gaps`, `/stats`, `/health`, `/doctor`,
`/pruned`, and token-gated `POST /put`, `POST /delete`.

## Writes over MCP

`kb_put` is disabled unless the server can find a token:

- stdio: `KB_TOKEN` environment variable, or `<root>/_meta/token` read by `KB` (no env needed if the file exists).
- HTTP: header `X-KB-Token` (or `Authorization: Bearer …`) on the `POST /mcp` request; `--token` only supplies a
  server-side fallback for tool calls.

`kb_show` includes the current document `etag`; pass it as `kb_put.etag` (or `POST /put` `etag` / `If-Match`) to
reject a stale update with 409. Omit it to preserve the legacy last-writer-wins behavior.
