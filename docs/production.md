# Production operations checklist

kb-scout is a small local service, not a multi-tenant platform. This checklist is for running it reliably on a
machine that owns a curated Markdown corpus (on-prem, homelab, developer workstation or an air-gapped box).

## Supported environment

- Python **3.10–3.14**, standard library only (SQLite must be built with FTS5; `kb-scout doctor` checks the basics).
- Linux and macOS are the primary targets; Windows uses an `msvcrt` byte-range lock alongside the POSIX `flock`
  path. The index lock coordinates kb-scout processes; external Markdown writers are not coordinated.
- One authoritative Markdown tree per `KB_ROOT`. Git/file backups are the source-of-truth backup; `_meta/` is derived
  operational state (index, query log, prune log, token).

## Deployment checklist

1. **Permissions**
   - Run as an unprivileged user that can read `KB_ROOT` and write only the intended `_meta/` + Markdown tree.
   - If writes are needed, `chmod 600 <root>/_meta/token`; never commit the token or put it in Markdown. Use
     `KB_TOKEN_FILE` or `--token-file` if the token lives elsewhere. Prefer MCP stdio/env tokens for local harnesses.
   - Set a restrictive umask; keep backups of the Markdown tree and token separately.
2. **Bind/auth**
   - Keep the default `--bind 127.0.0.1`; use stdio for local harnesses. Reads/dashboard are intentionally open.
   - For LAN/remote use, put HTTPS + authentication/authorization in front of the service, limit source networks, and
     set firewall rules. Never expose the raw HTTP service to the public internet. See `SECURITY.md`.
   - Do not expose `--token` in shell history/process lists; prefer env/token file.
3. **Service management**
   - Use `./install.sh --systemd` or `deploy/kb-scout.service`; set `Restart=on-failure`, a dedicated user and
     explicit `KB_ROOT`; `RestartSec` avoids tight crash loops. Keep logs on stderr/journald.
   - `GET /health` is lightweight (uses the index count when present); monitor it and `/overview` for docs, errors and
     doctor problems. `/overview` is a snapshot and may scan on first use if the index is not built.
   - Run `kb-scout doctor` before releases/backup restores; it flags duplicate/unsafe ids and secret-like lines.
4. **Index and updates**
   - Build the index with `kb-scout --root ... reindex` after bulk imports. Normal searches/list/stats rebuild lazily
     and update changed documents incrementally (schema versioned; old/corrupt indexes fall back to full rebuild).
   - Search/list/stats reflect the index snapshot: external edits can take up to the 30s lazy interval to appear;
     writes through `kb-scout put`/`delete` update the index immediately. For a service that must notice external
     edits immediately, set `KB_REINDEX_INTERVAL=0` or pass `--reindex-interval 0` (each request checks the tree
     signature, trading CPU for freshness). Call `reindex` after large external changes.
   - Do not copy `_meta/index.db` between hosts as truth; copy Markdown and rebuild. Writes are atomic on POSIX and
     ETag-conditional; use `kb_show.etag` → `kb_put.etag` for agent edits. Multiple filesystem writers are not
     coordinated — designate one writer host (read-only replicas are fine).
   - Index/lock files and `-journal`/`-wal` side files are disposable; a corrupt index is rebuilt on the next index
     operation. Keep `_meta/index.db.lock` on a local writable filesystem; `flock` may be unreliable on some NFS
     mounts.
5. **Backups and restore**
   - Back up the Markdown tree (git is ideal), token and any operational logs you need. Excluding `_meta/index.db` is
     safe; excluding `queries.jsonl`/`pruned.jsonl` loses gap/audit history, not documents.
   - Restore documents/token, run `kb-scout reindex --force` (or simply query) and `kb-scout doctor`; the disposable
     index never needs a backup. Test a restore into a temporary root before relying on it.
   - Deletions are operator actions via CLI/REST (no MCP delete tool) and are audited in `_meta/pruned.jsonl`;
     `purge-backups` is CLI-only and deliberately explicit.
6. **Upgrades**
   - Back up Markdown/token; install the new wheel/release; restart the service. Follow `CHANGELOG.md` and
     `docs/versioning.md`; index schema changes rebuild automatically.
   - Run a post-upgrade smoke: `kb-scout --version`, `kb-scout doctor`, one search/show, `/health` and `/overview`,
     and (if used) a real MCP client `tools/list` + `kb_search` + `kb_show`.
7. **Capacity/limits**
   - Zero runtime dependencies; FTS5 search is fast at thousands of docs. Known synchronous/lazy trade-offs: 30s
     external-change interval, full rebuild fallback after corrupt/schema changes, list/stats served from index when
     present. Large write bursts still do signature scans; incremental updates are transactional.
   - The HTTP service is threaded; add a reverse proxy/rate limits if exposed beyond a small trusted group. Request
     bodies are capped at 2 MB; MCP responses have explicit pagination (`limit`/`offset`/`max_chars`).
   - Query/prune logs and the index are local state; rotate/back up as needed. `gaps` caching refreshes by its log
     state and a one-minute time bucket (so old queries age out).
   - Do not run multiple writers or multiple independent indexes against one tree unless you accept eventual/last
     writer wins; no user accounts/per-doc ACLs exist.

## Remedies for shared or high-scale deployments

- **Immediate external-edit visibility:** set `KB_REINDEX_INTERVAL=0` / `--reindex-interval 0` for the service, or
  call `kb-scout reindex` after bulk changes. The default is a 30-second lazy signature check.
- **Multiple users / per-document access control:** keep one `KB_ROOT` per user or team, front each service with an
  authenticated TLS reverse proxy (OIDC, SSO, mTLS), and route to the appropriate root/service. kb-scout
  intentionally has no accounts or per-document ACLs; add them at the gateway, not in the core.
- **Multiple writers:** designate one writer host and expose read-only replicas to other consumers; use ETag-
  conditional `kb_put`/`POST /put` (`If-Match`) for agent edits, and Git/backups for human changes. External editors
  and raw file writes cannot participate in the index lock.
- **Larger corpora:** 1.1.0 includes deferred snippet computation for the returned window, a bounded
  thread-safe SQLite read-connection pool and opt-in buffered query logging (`--query-log-buffer` /
  `KB_QUERY_LOG_BUFFER=1`; records flush at 100 entries, after 1 second, or on explicit `flush_queries()`).
  Default query logging remains synchronous for durability. Benchmark 10k–100k docs and concurrent agents
  before increasing limits; search candidates remain capped at 200 for ranking/meta correctness.

## Timely verification

```bash
kb-scout --root ~/kb doctor
kb-scout --root ~/kb stats
kb-scout --root ~/kb search "dns resolver" --json
curl -s localhost:8117/health
curl -s localhost:8117/overview | python3 -m json.tool >/dev/null
# A harness: initialize/tools/list, then kb_search + kb_show + kb_gaps
```

For failure playbooks, see `docs/operations.md`, `docs/deployment.md`, `SECURITY.md` and `CHANGELOG.md`.
