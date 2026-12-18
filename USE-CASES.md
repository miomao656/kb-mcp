# kb-scout — use cases and how each one is covered

Scope: `kb-scout` is a **library** (`kb_scout.KB`), a **CLI** (`kb-scout …`), and a **server** (MCP over stdio and HTTP,
plus a read-only dashboard). Every row below is either covered by a named test or explicitly out of scope.

Verification for the whole table: `uv run pytest --cov=kb_scout --cov-branch` → **174 tests, 100 % statement / 100 % branch coverage**
(`--cov-fail-under=100` in CI). Test names live in `tests/test_usecases.py`,
`tests/test_usecases_transports.py`, `tests/test_usecases_edges.py` and the older focused modules.

## Actors

| Actor | Entry point |
|---|---|
| coding agent (any harness) | stdio MCP: spawn `kb-scout --root <dir> mcp` |
| agent that only speaks HTTP | streamable HTTP MCP: `POST /mcp` |
| script / cron / `kb` CLI | REST: `/search /show /list /gaps /stats /health /doctor /pruned` |
| human curator | dashboard at `/`, CLI (`search`, `show`, `list`, `put`, `delete`, `gaps`, `stats`, `doctor`, `reindex`) |
| operator | `install.sh`, systemd unit, `deploy/` |
| another program | `import kb_scout; KB(root).search(...)` |

## 1. Find things (read path)

| # | Use case | Served by | Covered by |
|---|---|---|---|
| U1 | Search markdown with ranked results (BM25: title 10×, tags 5×, hosts 3×, body 1×) | `KB.search`, `kb_search`, `GET /search` | `test_uc_search_filters_apply_before_the_result_limit`, `test_health_and_search`, `test_uc_tools_cover_every_tool` |
| U2 | Filter by tag and/or domain without losing matches behind the 200-row scan cap | `search(tags=, domain=)` SQL filters | `test_uc_search_filters_apply_before_the_result_limit`, `test_uc_http_read_routes` |
| U3 | Exact hit count past the scan cap | count query when `rows >= 200` | `test_uc_search_reports_exact_count_past_the_scan_limit` |
| U4 | Empty/blank query is a no-op, not an error | `search` early return | `test_uc_search_empty_query_and_zero_limit` |
| U5 | Read one document in full by frontmatter id, by filename, or by relative path | `KB.show`, `kb_show`, `GET /show`, `kb-scout show` | `test_uc_show_resolves_frontmatter_id_path_and_stem`, `test_uc_cli_read_commands` |
| U6 | Bound a huge document for an LLM context window | `kb_show {max_chars}`, `GET /show` | `test_uc_tools_cover_every_tool` |
| U7 | Browse inventory by tag/domain/limit | `KB.list`, `kb_list`, `GET /list` | `test_uc_list_filters_by_tag_and_domain`, `test_uc_http_read_routes` |
| U8 | Diacritics-insensitive search (`remove_diacritics 2`) | FTS5 tokenizer | `test_uc_search_reports_exact_count_past_the_scan_limit` (tokenizer path), `test_regressions.py` |
| U9 | Recency boost on ranked results | `search` score adjustment | `test_regressions.py::test_search_prefers_fresher_docs` |
| U10 | Unknown id is a clean 404/"not found", never a traceback | `show` returns `None` | `test_uc_show_resolves_frontmatter_id_path_and_stem`, `test_uc_cli_read_commands` |

## 2. Curate (write path)

| # | Use case | Served by | Covered by |
|---|---|---|---|
| U11 | Install or update a document from markdown with frontmatter | `KB.put`, `kb_put`, `POST /put`, `kb-scout put` | `test_uc_put_validates_id_authority_and_paths`, `test_uc_cli_write_commands_and_audit`, `test_uc_http_write_endpoints_are_token_gated` |
| U12 | Writes are impossible unless a token file exists (read-only by default) | `_authorised` | `test_uc_put_validates_id_authority_and_paths`, `test_uc_http_write_endpoints_are_token_gated` |
| U13 | Reject ids that are unsafe or would escape the root | `_ID_OK`, `_inside`, symlink resolve | `test_uc_put_validates_id_authority_and_paths`, `test_uc_put_refuses_symlink_that_escapes_root` |
| U14 | Delete a document (operator action), 403/404/500 semantics | `KB.delete`, `POST /delete`, `kb-scout delete` | `test_uc_delete_audits_and_surfaces_errors`, `test_uc_cli_write_commands_and_audit` |
| U15 | Every deletion is audited with id/path/reason/timestamp | `_audit_delete`, `GET /pruned` | `test_uc_delete_audits_and_surfaces_errors`, `test_uc_pruned_handles_missing_and_corrupt_log` |
| U16 | Audit failure never corrupts the delete result | `_audit_delete` swallow OSError | `test_uc_audit_failure_does_not_break_delete` |
| U17 | Never delete through the MCP tool surface (operator only) | tool list has no delete tool | `test_uc_tools_cover_every_tool` (tool inventory), CHANGELOG 0.2.0 |
| U18 | Deleting a doc removes it from search immediately | `delete` → `reindex` | `test_uc_delete_audits_and_surfaces_errors` |
| U19 | Update an existing doc in place regardless of its folder | `_find` then overwrite | `test_uc_put_validates_id_authority_and_paths` |

## 3. Curation signal

| # | Use case | Served by | Covered by |
|---|---|---|---|
| U20 | See queries that returned nothing = docs to write next | `KB.gaps`, `kb_gaps`, `GET /gaps` | `test_uc_search_logs_and_gaps_report`, `test_uc_http_read_routes` |
| U21 | See frequent queries | `gaps()["frequent"]` | `test_uc_search_logs_and_gaps_report` |
| U22 | Gap report tolerates corrupt/old records and a missing log | `gaps` parsing | `test_uc_gaps_tolerates_corrupt_and_old_records`, `test_uc_pruned_and_gaps_report_unreadable_logs` |
| U23 | Query log cannot grow forever | `_rotate` at 5 MB | `test_uc_query_log_rotates_and_survives_io_errors` |
| U24 | KB health for dashboards/CI | `KB.stats`, `kb_stats`, `GET /stats`, `GET /health` | `test_uc_stats_reads_build_time_from_index`, `test_uc_http_read_routes` |
| U25 | Lint the corpus: duplicate ids, unsafe ids, secret-looking lines | `KB.doctor`, `GET /doctor`, `kb-scout doctor` | `test_uc_doctor_reports_unsafe_ids_duplicates_and_secrets`, `test_uc_doctor_clean_vault_is_silent` |
| U26 | Doctor exit code usable in CI | CLI returns 1 on problems | `test_uc_cli_doctor_problems_exit_one` |

## 4. Index behaviour

| # | Use case | Served by | Covered by |
|---|---|---|---|
| U27 | Markdown is the source of truth; the SQLite index is disposable | `reindex` rebuild from files | `test_uc_corrupt_index_is_rebuilt_not_fatal` |
| U28 | Lazy rebuild when files changed (mtime+size signature, 30 s check) | `_maybe_reindex` | `test_regressions.py::test_index_rebuilds_when_files_change` |
| U29 | Explicit rebuild, incremental or forced | `reindex(force=)`, `kb-scout reindex [--force]` | `test_uc_cli_write_commands_and_audit`, `test_uc_cli_reindex_failure_exit_one` |
| U30 | Corrupt/unreadable index degrades to empty results, never a crash | error suppression in `search`/`stats` | `test_uc_corrupt_index_is_rebuilt_not_fatal`, `test_uc_search_degrades_on_corrupt_index`, `test_uc_stats_tolerates_corrupt_index` |
| U31 | One unreadable document is skipped, the rest still serve | `load` OSError guard | `test_uc_unreadable_document_is_skipped`, `test_uc_show_scans_past_unreadable_files` |
| U32 | Generated files never become documents (`INDEX.md`, `_meta/`, `_sources/`, `.git/`) | `_iter_paths` skip list | `test_uc_index_ignores_meta_index_and_hidden_sources` |

## 5. Transports

| # | Use case | Served by | Covered by |
|---|---|---|---|
| U33 | MCP over stdio for harnesses; one JSON-RPC message per line | `stdio.serve` | `test_uc_stdio_serve_loop`, `test_uc_stdio_initialize_tools_and_negotiation` |
| U34 | MCP over HTTP (`POST /mcp`), JSON or SSE per `Accept` | `http` transport | `test_uc_http_mcp_rpc`, `test_uc_http_sse_response` |
| U35 | Notifications answered with 202, never a body | both transports | `test_http_notification_is_202` |
| U36 | JSON-RPC batches, invalid JSON, unknown methods, tool errors keep the session alive | both transports | `test_uc_stdio_serve_loop`, `test_uc_http_invalid_and_oversized_requests`, `test_uc_stdio_tool_call_and_errors` |
| U37 | Protocol-version negotiation with clients (`2024-11-05` … `2025-06-18`) | `protocol.negotiate` | `test_uc_protocol_negotiation_and_empty_listings`, `test_uc_stdio_initialize_tools_and_negotiation` |
| U38 | Resource/prompt listings answered empty instead of erroring | `protocol.empty_listing` | same |
| U39 | Chunked request bodies accepted (some MCP clients), malformed chunking is a 400 | `_read_body` | `test_uc_http_chunked_body`, `test_uc_http_chunked_garbage_is_a_bad_request` |
| U40 | Oversized bodies refused with 413 before buffering | `MAX_BODY` | `test_uc_http_invalid_and_oversized_requests`, `test_uc_http_chunked_oversized_is_413` |
| U41 | REST write endpoints require the token header; `--token` is only the HTTP-MCP fallback | `_auth`, `default_token` | `test_uc_http_write_endpoints_are_token_gated`, `test_uc_http_mcp_write_uses_server_token` |
| U42 | Browser dashboard is read-only until a token is entered | `dashboard.py` | `test_health_dashboard_and_unknown_path`, `test_uc_http_read_routes` |

## 6. Operations

| # | Use case | Served by | Covered by |
|---|---|---|---|
| U43 | One-command install (uv → pipx → pip --user) and optional systemd unit | `install.sh`, `deploy/kb-scout.service` | shell checked in CI via `bash -n`; manual verification in the 0.2.1 release notes |
| U44 | Run as a service, restart on failure | `deploy/` unit | — (deployment artifact) |
| U45 | CLI usable in scripts: `--json`, exit codes (1 on not-found/doctor/write failure, 2 on bad args) | `cli.py` | `test_uc_cli_read_commands`, `test_uc_cli_write_commands_and_audit`, `test_uc_cli_doctor_problems_exit_one` |
| U46 | Library embedding (`KB` in-process) | `kb_scout.KB` | `test_uc_*` (every core test uses the class directly) |
| U47 | Read-side symlinks cannot expose Markdown outside the root | `_iter_paths`/`_find` resolved-path guard | `test_symlink_reads_stay_inside_root` |
| U48 | Malformed JSON-RPC/REST bodies return structured errors and do not kill handlers; strict HTTP framing | request validation in `http.py`/`stdio.py` | `test_http_malformed_rpc_and_chunk_framing`, `test_http_negative_content_length_and_chunk_errors`, `test_stdio_bad_params_keeps_the_session_alive` |
| U49 | Conditional writes with SHA-256 ETags reject stale updates with 409; writes are atomic UTF-8 | `KB.put`/`show`, `POST /put`, MCP `kb_put` | `test_put_etag_conflict_and_utf8`, `test_http_put_etag_and_invalid_fields` |
| U50 | Cross-process index serialization, keywords indexing, bounded query logging | `_file_lock`, `reindex`, `_log_query` | `test_keywords_are_searchable`, `test_query_log_is_bounded` |
| U51 | Modern MCP `2026-07-28` discovery/stateless tools while legacy initialize clients still work | `protocol.py`, shared `stdio` handler, HTTP header validation | `test_modern_protocol_discovery_and_stateless_tools`, `test_http_modern_protocol_header_and_result_type` |
| U52 | `GET /show max_chars`, PUT status codes, malformed-field and log-record robustness | `http.py`, `core.gaps/pruned` | `test_http_show_max_chars_and_write_statuses`, `test_gaps_and_pruned_ignore_non_object_json`, `test_put_io_errors_are_returned` |
| U53 | Search reports AND/OR relaxation, supports offset pagination, host filter and a bounded limit | `KB.search`, `kb_search` | `test_search_relax_offset_host_and_limit_contract` |
| U54 | `kb_show` supports offset continuation with total/truncated metadata and structured content | `execute`, `_slice_body` | `test_show_offset_continuation_and_structured_content` |
| U55 | JSON tools expose structured content, annotations and real error flags; instructions are sent at mount | `tools.execute`, `stdio.handle` | `test_instructions_are_in_initialize_and_modern_discover`, `test_tool_errors_set_is_error_and_structured_content`, `test_tool_annotations_and_argument_validation` |
| U56 | `kb_list` returns a page object with total/next_offset and bounded default; `kb_gaps` has a limit | `execute` | `test_list_pagination_and_bounds`, `test_gaps_limit_and_stats_write_capability` |
| U57 | `kb_put` supports safe new-document paths, reports created vs update, and rejects path conflicts | `KB.put`, `execute` | `test_put_path_created_conflict_and_update` |
| U58 | `kb_stats` exposes write capability without leaking the token | `KB.stats` | `test_gaps_limit_and_stats_write_capability` |
| U59 | Every tool publishes an `outputSchema` and returns matching `structuredContent` | `TOOLS`, `stdio` | `test_output_schemas_cover_real_results` |
| U60 | `kb_put` dry-run validates target/etag without writing | `KB.put`, `execute` | `test_put_dry_run_validates_without_writing` |
| U61 | Documents are exposed as `kb://doc/{id}` resources with list, template and read, including modern/legacy transports | `stdio` resource handlers | `test_resources_list_template_read_and_errors`, `test_uc_stdio_initialize_tools_and_negotiation` |
| U62 | Harness setup helper prints correct DSH/pi/opencode/generic configuration | `harness.render`, CLI `harness` | `test_harness_helper_renders_configs`, `test_cli_harness_command` |
| U63 | Instructions, SKILL and tool guidance stay consistent on search, continuation, gaps and writes | `INSTRUCTIONS`, `SKILL.md` | `test_guidance_is_consistent_across_instructions_and_skill` |
| U64 | `list`/count/stats/frontmatter-id `show` are served from the index after reindex, without reading all docs | `KB.list`, `count`, `stats`, `_indexed_path` | `test_index_serves_list_stats_count_and_show_without_loading` |
| U65 | Doctor is cached by source signature and invalidates after a document edit | `KB.doctor` | `test_doctor_cache_invalidates_on_document_change` |
| U66 | Gaps/pruned caches refresh when their logs change | `KB.gaps`, `KB.pruned` | `test_gaps_and_pruned_caches_refresh_when_logs_change` |
| U67 | Dashboard `/overview` returns one snapshot; HTTP supports gzip and static ETag/304 | `http.Handler` | `test_overview_endpoint_gzip_and_static_etag` |
| U68 | `/health` uses index count rather than listing documents | `KB.count`, `/health` | `test_health_uses_count` |
| U69 | Corrupt/old index metadata recovery, invalid metadata and vanished indexed files fall back safely | fallback paths in `core.py` | `test_index_recovery_branches_and_bad_metadata`, `test_indexed_path_missing_file_falls_back` |
| U70 | Index schema versioning rebuilds older indexes and preserves list/stats metadata | `INDEX_VERSION`, `docmeta` | `test_index_serves_list_stats_count_and_show_without_loading`, `test_stats_built_after_reindex` |
| U71 | Incremental reindex updates changed/new/deleted docs without a full load; put/delete use it | `_try_incremental`, `reindex(force=False)` | `test_incremental_edit_add_put_delete_without_load`, `test_reindex_full_still_works_and_updates_docstat` |
| U72 | Doctor cache key uses the index signature when a usable index exists, with file-signature fallback | `_doctor_key`, `doctor` | `test_doctor_cache_invalidates_on_document_change`, `test_index_recovery_branches_and_bad_metadata` |
| U73 | SQLite read connections are reused from a bounded pool and invalidated on reindex | `_connect`, `_PooledConnection`, `_bump_read_generation` | `test_read_connections_are_reused_and_invalidated_on_reindex` |
| U74 | Search computes FTS snippets only for the returned window | `search`, `_snippets` | `test_search_computes_snippets_only_for_returned_window` |
| U75 | Buffered query logging flushes a batch on timer or explicit flush | `KB._log_query`, `flush_queries` | `test_buffered_query_log_flushes_batch_and_timer` |
| U76 | Buffered query logging auto-flushes at the batch limit | `KB._log_query` | `test_buffered_query_log_auto_flush_at_batch_limit` |
| U77 | Modern `2026-07-28` list/read results include required `ttlMs` and `cacheScope` fields | `protocol.cacheable`, `stdio` modern path | `test_modern_cacheable_results_include_ttl_and_scope` |

## 7. Explicitly out of scope (v0.2.x)

| Not supported | Why / alternative |
|---|---|
| Semantic/vector search | zero-dependency design; BM25 + good curation is enough for hand-written docs |
| Multi-user accounts / per-doc ACLs | single-owner KB; token gates writes |
| Editing documents through the MCP tool surface | agents may *propose* content via `kb_put` when given a token; delete stays operator-only |
| Live filesystem watching | 30 s staleness check + explicit `reindex` is cheap and predictable |
| Storing binaries/attachments in the KB | markdown only; link to files elsewhere |
| Built-in git sync/remote | point `KB_ROOT` at a git checkout; sync outside kb-scout |

## Adding a use case

1. Add the row here (actor, behaviour, expected failure mode).
2. Write the failing test in `tests/` and name it after the row (`test_uc_*`).
3. Implement, keep `pytest --cov-fail-under=100` green (currently 100 %), update the "Covered by" column.
