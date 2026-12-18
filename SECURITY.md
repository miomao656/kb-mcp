# Security policy

kb-scout is a **local, single-owner knowledge base**: Markdown files under `KB_ROOT` are the source of truth,
SQLite is a disposable index, and write access is opt-in through a token file. It is not a sandbox, a multi-tenant
service or an authorization system.

## Reporting a vulnerability

Please use GitHub's **Security → Report a vulnerability** (Security Advisories) on
https://github.com/miomao656/kb-scout. Include a minimal reproduction, affected version, platform and impact. Do not
include real secrets or private KB content. Please allow time for a fix and coordinated disclosure.

Supported releases: only the latest **1.x** line receives security fixes.

## Threat model and guarantees

- **Reads are open by design.** The CLI, stdio MCP bridge, HTTP REST/MCP endpoints and dashboard read the configured
  tree without authentication; `/health`, `/stats`, `/overview` and `/doctor` expose metadata and diagnostics. Bind
  HTTP to `127.0.0.1` (the default) or put it behind authenticated TLS/reverse proxy on a private network. Do not
  expose it to the internet as-is.
- **Writes require a token.** `put`/`delete` and `kb_put` require the token from `<root>/_meta/token` (or a provided
  matching token). Create the file with mode `0600`; do not commit it to the Markdown tree or expose it in logs.
  Token comparison is constant-time. `--token`/`KB_TOKEN` are server-side fallbacks for MCP `kb_put`; REST `/put`
  and `/delete` use the request header.
- **No MCP delete tool.** Deletion is an operator CLI/REST action and is appended to `_meta/pruned.jsonl` (reason and
  path included). Treat the query log and prune log as possibly sensitive operational telemetry.
- **Path rules.** IDs and new-document paths are validated; writes use atomic temp+fsync+replace; symlink-resolved
  targets must stay inside `KB_ROOT`. Read-side symlinked Markdown files resolving outside the root are skipped.
  `KB_ROOT` itself is resolved on startup.
- **Secrets in documents are not automatically redacted.** `doctor` and the secret-like-line heuristic are best-effort
  diagnostics, not a guarantee; never store secrets in KB documents. Reference a secret-manager path instead.
- **SQLite is a local derived cache.** The index is rebuilt/incrementally updated with a file lock (POSIX `flock`,
  Windows `msvcrt` byte-range lock). Writes to Markdown from external processes are not coordinated; designate a
  single writer. Keep backups of Markdown, not merely the index.

## Known limitations

- No user accounts, per-document ACLs, rate limiting, CSRF tokens for the read-only dashboard, or audit trail for
  writes other than deletions. Use a reverse proxy/network controls for shared deployment.
- Reads and the dashboard are open; `/doctor` can return prefixes of lines that look like secrets. Restrict access
  before exposing beyond localhost.
- A malicious local process with write access to `KB_ROOT`/the token file can modify the corpus; protect filesystem
  permissions.
- Python code and dependencies are minimal (stdlib only), but this is not a formal security certification.
