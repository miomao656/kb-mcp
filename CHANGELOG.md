# Changelog

## 1.1.2 — 2026-12-18

### Fixed

- Modern `2026-07-28` `tools/list`, `resources/list`, `resources/templates/list`,
  `resources/read` and `prompts/list` results now include the required `ttlMs` (0 = no cache)
  and `cacheScope: "private"` fields. DSH's MCP client rejected the previous results with
  `Invalid result for tools/list: ttlMs ... cacheScope ...`, leaving kb-scout tools unavailable
  despite a healthy HTTP endpoint. `tools/call` remains non-cacheable.
- Added a regression test (`test_modern_cacheable_results_include_ttl_and_scope`).

## 1.1.1 — 2026-12-18

### Quality

- Added 15 targeted edge-case tests covering defensive platform/pool/query-log/index-recovery
  branches; the suite now reports **100 % statement and 100 % branch coverage** (173 tests).
- CI coverage gate raised from 95 % to **100 %** (`--cov-fail-under=100`); contributing and
  use-case docs updated.

## 1.1.0 — 2026-12-18

### Performance (optional scale work)

- Search computes FTS snippets only for the returned result window instead of all 200 ranked
  candidates; candidate count stays capped at 200 for recency/meta-sort correctness.
- Added a bounded thread-safe SQLite read-connection pool (reused across HTTP threads/stdio sessions,
  invalidated on reindex, max 8 idle connections).
- Added opt-in buffered query logging: `--query-log-buffer` or `KB_QUERY_LOG_BUFFER=1`; records flush
  at 100 entries or after 1 second, plus explicit `flush_queries()` and CLI/server shutdown. Default
  remains synchronous append for durability.
- 10k-doc local benchmark: reindex 1.19 s; search (8 hits, common term) 19.45 ms; targeted term 0.08 ms;
  list 17.6 ms; stats 11.5 ms.

## 1.0.1 — 2026-12-18

### Fixed

- Cross-process index locking now has a Windows `msvcrt` fallback alongside POSIX `flock`.
- `reindex_interval` is configurable from the CLI (`--reindex-interval`) and `KB_REINDEX_INTERVAL`
  environment variable, allowing a long-running service to check external edits immediately (0) rather
  than waiting for the 30-second lazy interval.

### Documentation

- Production guide covers platform lock behavior, freshness configuration, and remediation options for
  multi-user, multi-writer and larger-corpus deployments.

## 1.0.0 — 2026-12-18

### Production readiness

- Declared the 1.x compatibility contract (`docs/versioning.md`) and added production operations/security/
  contributing checklists (`docs/production.md`, `SECURITY.md`, `CONTRIBUTING.md`).
- CI matrix includes Python 3.14; the build job smoke-tests installing the wheel and running `kb-scout --version`.
- Added a time bucket to the `gaps` cache key so aging query gaps cannot stay cached indefinitely.
- Frontend dashboard JavaScript syntax checked; harness/helper/docs and performance reports kept current.
- All 0.1–0.8 usability, security, protocol and performance work is included in 1.0.0.

## 0.8.0 — 2026-12-18

### Performance

- Incremental index updates: `docstat` tracks each document's path/id/mtime/size, and
  `reindex(force=False)` updates only changed/new/deleted documents transactionally. `put` and `delete`
  use the incremental path when an index exists; missing/old/corrupt indexes and duplicate-id cases
  fall back to the full rebuild. Index schema version is now 3.
- `doctor` cache keys off the usable index signature (`meta.sig`) instead of statting every file,
  falling back to file signatures without an index.

### Documentation

- README, architecture/use-case docs and performance note updated (151 tests, 98% statements / 97%
  branch). Search top-k, SQLite read-connection pooling and buffered query logging remain optional
  scale follow-ups.

## 0.7.0 — 2026-12-18

### Performance

- Index-backed read APIs: `list`, `count`, `stats` and frontmatter-id `show` use SQLite `docmeta`
  after a reindex instead of reading every document. The index schema now stores tags/hosts JSON and
  per-file sizes and is versioned (`INDEX_VERSION`) so older indexes rebuild safely.
- `doctor`, `gaps` and `pruned` results are cached and invalidate on source/log state changes.
- HTTP/1.1 keep-alive, gzip for large responses and static ETag/304/Cache-Control on the dashboard
  and `/tools`; new `GET /overview` returns the dashboard snapshot in one request.
- Rebuild temp database uses `journal_mode=OFF`/`synchronous=OFF`/`temp_store=MEMORY` (disposable
  temp index replaced atomically).

### Documentation

- README, architecture/use-case docs and the API performance research note updated with measured
  before/after results. Incremental reindex, search top-k tuning and connection pooling remain future work.

## 0.6.0 — 2026-12-18

### Added

- `outputSchema` for every MCP tool, with structured success/error payloads and existing text blocks.
- `kb_put` `dry_run` validation (target, created/update, etag) without touching the vault.
- MCP resources: `resources/list`, `resources/templates/list` with `kb://doc/{id}`, and `resources/read`
  for both modern and legacy transports; server capabilities advertise resources.
- `kb-scout harness dsh|pi|opencode|generic` helper that prints copy-paste setup configuration/commands.
- A guidance consistency test linking server instructions, `SKILL.md`, search relaxation, continuation,
  gaps and write/etag guidance.

### Documentation

- README, MCP reference, use cases and changelog updated for resources, schemas, dry-run and the harness helper.

## 0.5.0 — 2026-12-18

### Added

- MCP harness guidance: the same concise instructions now ship in legacy `initialize` and modern
  `server/discover` responses.
- Real MCP error semantics: missing documents, refused writes and invalid tool arguments set
  `isError: true` with structured error payloads; all tool results include `structuredContent` and
  tools carry titles/annotations.
- `kb_search` now exposes `relax`, reports `relaxed`, supports `offset`/`next_offset`, a `host`
  filter and a bounded limit; results include `returned`, `limit` and `offset`.
- `kb_show` supports character `offset` continuation with `next_offset`, `total_chars` and
  `truncated`; `kb_list` returns `{docs,total,count,offset,next_offset}` with a bounded default;
  `kb_gaps` accepts `limit`.
- `kb_put` accepts an optional safe relative `path` for new documents, reports `created`, and
  `kb_stats` reports `writes_enabled`.

### Documentation

- Updated README, SKILL, MCP tool table, use cases and changelog for the harness-facing contract.

## 0.4.0 — 2026-12-18

### Changed

- Renamed the project, distribution and import package from `kb-mcp` / `kb_mcp` to **`kb-scout` / `kb_scout`**
  to avoid the existing unrelated PyPI project named `kb-mcp`. The CLI is now `kb-scout`; existing
  `kb-mcp` installations are not upgraded in place.
- README adds a short positioning comparison against Basic Memory, markdown-vault-mcp and heavier
  RAG/second-brain products.

All 0.3.0 security, request-validation, ETag/atomic-write, indexing and MCP 2026-07-28 changes are included.

## 0.3.0 — 2026-12-18

### Added

- Dual-era MCP support: modern `2026-07-28` stateless requests (`server/discover`, `resultType`, per-request
  `_meta`, `MCP-Protocol-Version` validation) alongside legacy `initialize` clients through `2025-06-18`.
- SHA-256 document ETags in `kb_show`, `POST /put` (`etag` / `If-Match`) and `kb_put`; stale conditional writes
  return 409. Writes are atomic UTF-8 (`temp + fsync + os.replace`).
- Cross-process index rebuild lock and unique temp indexes; frontmatter `keywords` are searchable with tags.

### Fixed

- Read-side symlinks pointing outside `KB_ROOT` are skipped; they can no longer be indexed or shown through an id.
- Malformed JSON-RPC params, non-object REST bodies, invalid `Content-Length` and malformed chunk framing return
  structured errors instead of crashing handlers or killing stdio sessions.
- `GET /show?max_chars=` now truncates documents like the MCP tool.
- `POST /put` now returns 403/400/409/500 statuses instead of always 200.
- `gaps()` / `pruned()` ignore valid non-object JSON records; logged queries are bounded to 2,000 characters.
- Documentation: test counts, dashboard description, `/pruned` lookup, protocol matrix, write statuses and
  use-case coverage updated.

## 0.2.3 — 2026-12-18

### Changed

- Documentation cleanup: replaced internal host/service examples and paths with generic wording; removed the
  internal harness example and generated onboarding delivery metadata from the repository.

### Fixed

- **Multi-term search missed documents that covered most of the query.** FTS5 reads space-joined terms as AND, so
  `alpha beta gamma` returned nothing when no single document held all three terms — even with a document covering
  two of them. `KB.search` now retries with OR when AND matches nothing outside the meta docs; bm25 still ranks
  documents matching more terms higher. Pass `relax=False` (or `GET /search?relax=0`) when measuring coverage,
  where a single-term overlap must not count as an answer.
- **The reported total contradicted the hits on the relaxed path.** The exact count was computed with the AND
  expression, so a relaxed result set could report `n: 0` alongside ten hits. It is now counted with the
  expression that actually produced the rows.
- **Gap-list and digest documents led the results for the very topic they list as undocumented**, because they
  quote queries verbatim. Documents whose id starts with `kb-open-gaps` or `kb-digest-` now sort below real
  content, and do not count as coverage when deciding whether to relax.

## 0.2.1 — 2026-12-13

Review pass: correctness, protocol completeness, coverage, install and docs.

### Fixed

- **MCP `initialize` reported `serverInfo.version` 0.1.1** regardless of the package version; it now reports the real
  version (`__version__`).
- **Protocol-version negotiation**: the client's requested version is echoed when supported (`2025-06-18`,
  `2025-03-26`, `2024-11-05`), otherwise the server answers its latest.
- **Resource/prompt listings** (`resources/list`, `resources/templates/list`, `prompts/list`) now answer with empty
  lists instead of `-32601`, so strict MCP clients (and DSH) can mount the server without probe errors.
- **Tag/domain search filters were applied after the 200-row scan cap**, so a rare tag could be silently missed;
  filters now run in SQL and the exact `n` is computed with the same filters.
- **`kb-scout reindex` always rebuilt**; it is now incremental by default with `--force` to rebuild.
- **Malformed chunked request bodies returned 202**; they are now `400`, and bodies over 2 MB are refused with `413`
  for `/mcp`, `/put` and `/delete`.
- REST write endpoints honour the documented model: `POST /put` / `POST /delete` require the token header, while
  `serve --token` only supplies the MCP `kb_put` fallback (the CLI help said otherwise).
- CLI `put` reads files as UTF-8 explicitly, and `kb-scout show` now prints id/updated/path/tags alongside the body.

### Added

- `kb_show {max_chars}` (and `GET /show?max_chars=`) to truncate huge documents for small context windows.
- HTTP SSE response when `POST /mcp` is called with `Accept: text/event-stream`.
- Shared protocol helpers (`src/kb_scout/protocol.py`).
- `install.sh` (uv → pipx → pip, optional `--systemd` unit), `deploy/kb-scout.service`, `Makefile`, this review's
  `USE-CASES.md` and `docs/{architecture,mcp,deployment,operations}.md`.
- CI: ruff, coverage gate, `bash -n install.sh`, and a build step on Python 3.10–3.13.

### Coverage

- **82 tests, 100 % statement coverage** (was 51 tests / 80 %), including every CLI subcommand, both MCP transports,
  all REST routes, protocol edge cases and the failure modes (corrupt index, unreadable files, bad chunking).

## 0.2.0 — 2026-12-12


Deletions and a dashboard.

### Added

- **`KB.delete()` / `POST /delete` / `kb-scout delete <id>`** — remove one document, token-gated like `put`, with
  proper status codes (403 bad token, 404 missing). Every deletion is audited to `<root>/_meta/pruned.jsonl`
  (id, path, reason, timestamp); `GET /pruned` and `KB.pruned()` read the log back. The index rebuilds after a
  delete, so search never returns a ghost. The MCP tool surface intentionally has **no** delete tool: removing
  documents stays an operator action.
- **Dashboard at `GET /` and `/ui`** — one self-contained HTML page (no build step, no CDN): document browser with
  domain/tag filters and a view dialog, BM25 search with snippets, stat cards (docs, bytes, domains, tags, queries,
  pruned, index build time), gaps, doctor problems and the recent-deletions log. Read-only until a write token is
  entered (sessionStorage → `X-KB-Token`); delete requires a reason and writes to the audit log.
- `GET /doctor` and extended `GET /stats` (`bytes`, `queries`, `pruned`).
- `/health` and the MCP `initialize` response now report the version.

### Tests

51 tests: delete (auth, 404, audit, reindex), the delete/doctor/pruned/dashboard endpoints, CLI delete roundtrip,
extended stats.

## 0.1.1 — 2026-12-11

Code review pass: correctness, safety and protocol fixes; 43 tests.

### Fixed

- **Path traversal in writes.** `kb_put` accepted an arbitrary frontmatter `id:` (`../../x`), which could write outside
  the KB root. Ids are now validated (`[A-Za-z0-9][A-Za-z0-9._-]{0,127}`) and the resolved path is checked against the
  root. `doctor` reports unsafe ids.
- **Lookup by frontmatter id.** `show`/`put` only matched filenames, so a document whose `id:` differed from its file
  name was unreachable by the id that `search` returns. Both now resolve frontmatter ids (and update the same file).
- **CRLF frontmatter** was not parsed (Windows/git checkout); the parser normalises line endings first.
- **Lost connections on error paths** in `search`, `_signature_matches` and `stats` — every SQLite connection is now
  closed in `finally`; readers open with `PRAGMA query_only=1` so a read-only mount cannot create WAL files.
- **Chunked request bodies.** Clients that send `Transfer-Encoding: chunked` (httpx, some MCP clients) got a 400; the
  HTTP transport now reads chunked bodies.
- **JSON-RPC notifications** were answered with a response instead of HTTP 202 / no stdio output; batches are supported.
- **Unknown tools** returned a normal result; they now raise, which the transports map to `isError: true`.
- **`POST /put` ignored the server token fallback** inconsistently: it now requires the request token only (the server
  default token is used for MCP tool calls, where a header is not possible over stdio).
- **Exact hit counts** when a query matches more than the 200-row scan cap.
- **Diacritics**: tokenizer now uses `remove_diacritics 2` (`café` matches `cafe`).
- CLI: `put` exits non-zero on failure, `--version`, `serve --token/--quiet`, readable errors when the index cannot be
  written.
- `kb_list` is capped (500) instead of returning an unbounded list.

### Added

- `assets/logo.svg`, `logo-dark.svg`, `favicon.svg` (+ PNG renders and a 1280×640 social preview).
- 24 regression tests (43 total) covering every fix above, plus concurrency during reindex.
