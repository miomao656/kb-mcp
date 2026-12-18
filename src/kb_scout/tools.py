"""The MCP tool surface — one definition shared by both transports."""
from __future__ import annotations

import json
from typing import Any

from .core import KB

LIST_CAP = 500

TOOLS: list[dict[str, Any]] = [
    {
        "name": "kb_search",
        "description": "Search the markdown knowledge base (BM25: title 10x, tags 5x, hosts 3x, body 1x, "
                       "recency-boosted). Use this BEFORE re-deriving or researching anything about the "
                       "project/system the KB documents. Returns ids; fetch one with kb_show.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "space-separated terms (AND-ed)"},
                "limit": {"type": "integer", "default": 8},
                "tags": {"type": "array", "items": {"type": "string"}},
                "domain": {"type": "string"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "kb_show",
        "description": "Read one knowledge-base document in full by id (from kb_search).",
        "inputSchema": {"type": "object", "properties": {
            "id": {"type": "string"},
            "max_chars": {"type": "integer", "default": 0,
                          "description": "truncate the body (0 = full document)"}},
            "required": ["id"]},
    },
    {
        "name": "kb_list",
        "description": "List documents (id, title, tags, domain) — useful to see what the KB covers.",
        "inputSchema": {"type": "object", "properties": {
            "tag": {"type": "string"}, "domain": {"type": "string"},
            "limit": {"type": "integer", "default": LIST_CAP}}},
    },
    {
        "name": "kb_gaps",
        "description": "Show queries that matched nothing and frequent queries — the documentation gaps to fill.",
        "inputSchema": {"type": "object", "properties": {"days": {"type": "integer", "default": 7}}},
    },
    {
        "name": "kb_stats",
        "description": "KB health: document count, domains, tags, index path and build time.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "kb_put",
        "description": "Install or update a markdown document (frontmatter needs an `id:`). Disabled unless the "
                       "server has a write token.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "full markdown incl. frontmatter"},
                "etag": {"type": "string",
                         "description": "optional sha256 etag from show; rejects stale updates with 409"},
            },
            "required": ["text"],
        },
    },
]


def dispatch(kb: KB, name: str, args: dict, token: str | None = None) -> str:
    """Run one tool call; every result is a text block (JSON for structured tools)."""
    args = args or {}
    if name == "kb_search":
        limit = args.get("limit", 8)
        return json.dumps(kb.search(args.get("query", ""), limit=_int(limit, 8),
                                    tags=args.get("tags"), domain=args.get("domain")),
                          ensure_ascii=False)
    if name == "kb_show":
        doc = kb.show(str(args.get("id", "")))
        if not doc:
            return f"not found: {args.get('id')}"
        meta = {k: doc[k] for k in ("id", "title", "updated", "tags", "hosts", "path", "etag")}
        limit = max(0, _int(args.get("max_chars", 0), 0))
        body = truncate_body(doc["body"], limit)
        return f"# {doc['title']}\n\n{json.dumps(meta, ensure_ascii=False)}\n\n{body}"
    if name == "kb_list":
        limit = max(1, _int(args.get("limit", LIST_CAP), LIST_CAP))
        docs = kb.list(tag=args.get("tag"), domain=args.get("domain"))
        return json.dumps(docs[:limit], ensure_ascii=False)
    if name == "kb_gaps":
        return json.dumps(kb.gaps(days=_int(args.get("days", 7), 7)), ensure_ascii=False)
    if name == "kb_stats":
        return json.dumps(kb.stats(), ensure_ascii=False)
    if name == "kb_put":
        return json.dumps(kb.put(args.get("text", ""), token=token, etag=args.get("etag")),
                          ensure_ascii=False)
    raise ValueError(f"unknown tool: {name}")


def _int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def truncate_body(body: str, limit: int) -> str:
    """Truncate a document body for a bounded MCP/REST response, preserving the marker."""
    if limit and len(body) > limit:
        return body[:limit] + f"\n\n… [truncated at {limit} chars; doc is {len(body)}]"
    return body
