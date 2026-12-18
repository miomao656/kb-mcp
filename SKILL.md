---
name: knowledge-base-search
description: Search the shared markdown knowledge base before re-deriving facts, and record new knowledge with kb_put. Use when a question touches a system, service, host, configuration, runbook, decision or past incident that the KB may already document; when asked "how do we do X" / "what is the config for Y"; or before researching anything external.
---

# Use the knowledge base first

The `kb` MCP tools search a folder of maintained markdown documents (hosts, services, runbooks, decisions, history).
It is faster and more accurate than re-deriving facts, and it is the place new knowledge goes.

## When to search

- Any question about a system, host, service, port, model, configuration, runbook or past incident.
- **Before** web research or reading large docs: search for the topic first.
- After a task: search for what you were told, so you can spot contradictions and update the doc.

## How to search

1. `kb_search` with 2-4 distinctive terms (`"deployment rollback steps"`, `"database migration notes"`, `"release checklist"`).
2. Open the best hit with `kb_show <id>`; documents are short and self-contained.
3. If the result is empty, run `kb_gaps` — your query may already be a known documentation gap.

## When to write

- A change to a system, a new decision, a new runbook step, a corrected fact.
- Use `kb_put` with full markdown and frontmatter: `id`, `title`, `updated` (YYYY-MM-DD), `tags`, `hosts`.
- Never put secrets in a document. Reference the secret manager path instead (e.g. `secret-manager://path/KEY`).

## Rules of thumb

- Prefer one precise query over many vague ones; terms are AND-ed.
- `kb_search(..., tags=["net"])` narrows by facet when the topic is ambiguous.
- If two documents disagree, fix the stale one rather than adding a third.
- Report what you found (ids) so the human can follow up.
