# Contributing to kb-scout

Thanks for helping. kb-scout is deliberately small: Markdown is the source of truth, SQLite FTS5 is a disposable
index, and the runtime has **no third-party dependencies** on Python 3.10+.

## Development setup

```bash
git clone https://github.com/miomao656/kb-scout
cd kb-scout
python3 -m pip install -e ".[dev]"
python3 -m pytest -q --cov=kb_scout --cov-branch --cov-report=term-missing
python3 -m ruff check src tests
bash -n install.sh
```

The CI gate is 100% branch-aware coverage; keep new behavior covered and update the use-case table in `USE-CASES.md`
when adding a documented contract. For integration work, test both the legacy `initialize` MCP path and the modern
`2026-07-28` stateless path, plus stdio and HTTP transports.

## Design rules

- Prefer the standard library and small, inspectable code; avoid adding runtime dependencies.
- Keep Markdown files as the source of truth; index data must be rebuildable (`_meta/` is not a backup).
- Preserve legacy MCP behavior and text/JSON result fields when adding fields. Do not rename tools or break output
  shapes without a versioned/deprecation plan.
- Security: validate paths/ids, keep writes inside `KB_ROOT`, never log tokens, and preserve token-gated writes,
  symlink-skip behavior and audit logging. Update `SECURITY.md` for any change to the threat model.
- Measure performance changes on 100/1k/10k-document corpora; keep correctness tests for freshness, cache
  invalidation, corrupt-index fallback and incremental/full reindex parity.
- Update README/docs, CHANGELOG, and the affected tests in the same change.

## Issues and pull requests

- Open an issue for behavior changes or security-sensitive findings (use GitHub Security Advisories for
  vulnerabilities; see `SECURITY.md`).
- Keep pull requests focused; include what changed, why, test commands and results, and any compatibility impact.
- Do not include secrets, private KB content, or homelab credentials in examples, tests, logs or commit messages.

## Release checklist (maintainers)

1. Bump `pyproject.toml` version and `src/kb_scout/__init__.py`; update `CHANGELOG.md`, README release links and tests.
2. Run the full dispatch/CI suite and ruff; verify `python -m build`.
3. Commit, tag, publish the GitHub release with wheel/sdist.
4. PyPI publishing is manual (`publish.yml` is `workflow_dispatch` only) and requires trusted-publisher setup on
   PyPI and the `pypi` GitHub environment; do not publish without explicit release approval.
