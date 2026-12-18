# Versioning and compatibility

kb-scout follows Semantic Versioning (`MAJOR.MINOR.PATCH`) and is at the **1.x** line.

## Stable in 1.x

A backwards-incompatible change requires a new major version:

- CLI command names, documented flags, exit-code contract and JSON/plain output shapes.
- HTTP routes, query parameter names, documented JSON fields and authentication behavior.
- MCP tool names, documented argument names and result fields for both legacy `initialize` and modern
  `2026-07-28` stateless paths (including `resultType`/`structuredContent`).
- `resources/list`, `resources/templates/list` and `resources/read` behavior for `kb://doc/{id}`.
- Markdown frontmatter subset (`id`, `title`, `updated`, `tags`, `keywords`, `hosts`) and the `KB_ROOT` layout for
  documents. `_meta/` (index, logs, token) is derived/disposable unless documented otherwise.
- Python `>=3.10` runtime support and a zero third-party runtime dependency policy.

### Additive changes (minor releases)

New optional arguments, result fields, JSON properties, tool annotations/output schemas, new commands/endpoints and
new index metadata are expected in minor releases. Consumers should ignore unknown JSON fields. Existing fields and
tool names stay stable. Documentation, guidance and wording clarifications that do not change accepted data are
patch-level changes.

### Patch releases

Fixes, performance improvements that preserve observable semantics, documentation corrections and index-schema
rebuilds that require no user action. The SQLite index is never part of the compatibility promise; a new
`INDEX_VERSION` causes a safe full rebuild from Markdown.

## Deprecation

A deprecated stable interface gets a `Deprecation` note in `CHANGELOG.md` and docs for at least one minor release
before removal in the next major release. Security fixes may require an immediate behavior change; that is
documented in `SECURITY.md` / release notes.

## Distribution and releases

GitHub releases are the canonical artifacts: `kb_scout-X.Y.Z-py3-none-any.whl` and sdist, with the source tag.
PyPI publication is a manual, separately approved action (`publish.yml` is `workflow_dispatch` only) and requires
trusted-publisher setup. Installing from the GitHub release or a git checkout remains supported.
