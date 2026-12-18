# Design notes

## Goal

Let every agent harness read the same set of facts with **one tool call** and **zero infrastructure**. The KB must be
cheap enough to run next to an agent (no server to manage, no vector DB) and cheap enough to maintain (plain text in git).

## Decisions

### Markdown files are the source of truth

Documents are `*.md` with a small frontmatter block (`id`, `title`, `updated`, `tags`, `hosts`, `keywords`). Editors,
git, backups, code review and humans all already work with this. A database would add a migration problem, a backup
problem, and a "where is the truth" problem.

### SQLite FTS5, not embeddings

| option | why not |
|---|---|
| vector/embedding search | needs a model, ~100 MB+ of runtime, cold-start cost, and a second failure mode (embedding server down). For a curated, named-entity KB (hosts, services, ports, runbooks) exact terms win. |
| Elasticsearch/Meilisearch | a daemon + JVM/Go binary to keep alive for a few hundred documents. |
| grep/ripgrep | no ranking, no snippets, no gaps signal; and agents handle it worse than a tool call. |
| FTS5 | built into Python's `sqlite3`, BM25 ranking, snippets, sub-millisecond queries, one file. |

Weighted BM25 with `title ×10, tags ×5, hosts ×3, body ×1` reflects how a curated KB is written: the title names the
subject, tags/hosts are facets, the body is prose. A `0.10 · e^(−age/90)` recency multiplier breaks ties toward
documents that were touched recently without letting staleness dominate relevance.

### The index is derived and disposable

Rebuilding is a full re-read of the tree into a new SQLite file and an `os.replace` (atomic). A SHA-1 over
`path:mtime_ns:size` decides staleness; the check runs at most every 30 seconds and only when a query arrives. There is
no watcher and no timer: if the directory is restored from ``git``/backup, one query fixes the index.

### Two transports, one dispatch table

`tools.py` defines the schemas and a single `dispatch(kb, name, args)`. Both `stdio.py` and `http.py` call it, so the
tool surface cannot drift between transports. stdio is what harnesses spawn; HTTP (`POST /mcp`) serves clients that
only speak streamable HTTP plus plain REST for scripts.

### Query log → gaps

Every search appends `{ts, q, n, top}` to `_meta/queries.jsonl`. `kb_gaps` aggregates zero-result queries (documentation
to write) and frequent queries (candidates for promotion to a dedicated doc). This turns agent curiosity into a
maintenance backlog without any extra instrumentation.

### Writes are opt-in

`kb_put` is refused unless a token file exists and the request carries a matching token. A knowledge base is treated as
authoritative by agents — an unauthenticated write is a prompt-injection vector, not just a data risk. The default
posture is read-only.

## Deliberate non-goals

- **No chunking/embeddings, no reranking, no LLM in the read path.** Retrieval must be deterministic and instant.
- **No editor UI.** The dashboard is a small read-only/operator view (browse, search, gaps, doctor,
  token-gated delete); it is not a collaborative editor or a replacement for Obsidian.
- **No built-in curation.** Listing gaps is cheap and generic; deciding what to write is a human (or a separate
  curation job with your own model) rather than a hidden feature in the server.

## Performance budget

- Search: single-digit milliseconds for < 1k docs; the observed lab case (170 documents) is ~30 ms including HTTP.
- Rebuild: linear in corpus size; 170 docs in ~0.2 s.
- Cold start: Python + one `import sqlite3`; the CLI answers `--help` in well under 100 ms.
