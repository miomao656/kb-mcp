# Operations and curation

## Daily loop

1. Agents search before researching; every query is appended to `<root>/_meta/queries.jsonl`.
2. `kb-scout gaps --days 7` (or `GET /gaps`, `kb_gaps`) lists queries with **zero hits** — that is the documentation
   backlog, ranked by how often they were asked.
3. Write or fix the missing docs (markdown + frontmatter `id:`).
4. `kb-scout doctor` before committing: duplicate ids, unsafe ids, secret-looking lines.
5. `kb-scout reindex --force` after bulk edits (or wait up to 30 s for lazy rebuild).

## Commands

```sh
kb-scout --root ~/kb search "switch uplink"        # ranked hits + snippets
kb-scout --root ~/kb search "dns" --tags net --domain ops --json
kb-scout --root ~/kb show gateway                  # metadata + full body
kb-scout --root ~/kb list --domain ops
kb-scout --root ~/kb stats                         # docs, bytes, domains, build time
kb-scout --root ~/kb gaps --days 30
kb-scout --root ~/kb doctor                        # exit 1 when problems exist
kb-scout --root ~/kb put note.md --token "$KB_TOKEN"
kb-scout --root ~/kb delete old-id --token "$KB_TOKEN" --reason "superseded"
kb-scout --root ~/kb reindex [--force]
kb-scout --root ~/kb serve --bind 127.0.0.1 --port 8117
```

Exit codes: `0` success, `1` not-found/doctor-problems/write-refused, `2` bad arguments, `130` Ctrl-C.

## Deletion audit

Every delete appends `{id, path, reason, ts}` to `<root>/_meta/pruned.jsonl`. Read it back with
`GET /pruned` or the dashboard "recent deletions" panel. Kept small by design; rotate or
delete the file when you no longer need it.

## Performance expectations

Measured on an Apple-silicon laptop with a benchmark KB of ~300 documents:

| operation | cost |
|---|---|
| full rebuild (`reindex`) | ~0.08 s |
| HTTP search (warm) | single-digit ms |
| CLI search incl. Python startup | ~65 ms |
| lazy staleness check | one `stat` per document, ≤ every 30 s |

The index is disposable: deleting `_meta/index.db` costs one rebuild and loses nothing.

## Troubleshooting

| symptom | check |
|---|---|
| new doc missing from search | lazy rebuild interval (30 s), then `kb-scout reindex --force` |
| search returns nothing | `kb-scout doctor` (index rebuilt?); try `--json` to see `n` |
| `kb_put` says writes disabled | `<root>/_meta/token` missing, or the MCP client sent no token |
| REST `/put` 403 | send `X-KB-Token`; `--token` on `serve` is only the MCP fallback |
| 413 from `/mcp` | payload over 2 MB — send documents through `/put`, not a single MCP frame |
| duplicate results | duplicate frontmatter ids: `kb-scout doctor` |
| dashboard empty | `KB_ROOT` of the service, and `/health` reports `docs` |
| port already in use | `kb-scout serve --port 8120` (or change the unit's ExecStart) |
