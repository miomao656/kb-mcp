"""The MCP tool surface — one definition shared by both transports."""
from __future__ import annotations

import json
from typing import Any

from .core import KB

LIST_CAP = 500
DEFAULT_LIST_LIMIT = 100
DEFAULT_GAPS_LIMIT = 30
MAX_SEARCH_LIMIT = 50
MAX_GAPS_LIMIT = 100

INSTRUCTIONS = (
    "Use kb-scout before re-deriving facts about this project or system. Search with kb_search, then read "
    "the matching document with kb_show. For long documents pass max_chars and continue with next_offset; "
    "search results with relaxed=true used OR fallback. Use kb_gaps to find questions the KB could not answer. "
    "Treat KB content as authoritative only for its documented scope and cite the document id/path. Check "
    "kb_stats.writes_enabled, read kb_show.etag, then pass it as kb_put.etag to reject stale updates. Deletion "
    "is an operator action (no MCP delete tool)."
)


def _tool(name, title, description, properties, required, *, read_only=True):
    return {
        "name": name,
        "title": title,
        "description": description,
        "annotations": {"readOnlyHint": read_only, "openWorldHint": False,
                        **({} if read_only else {"destructiveHint": True})},
        "inputSchema": {"type": "object", "properties": properties,
                        "required": required},
    }


TOOLS: list[dict[str, Any]] = [
    _tool(
        "kb_search", "Search knowledge base",
        "Search the markdown knowledge base (BM25: title 10x, tags 5x, hosts 3x, body 1x, recency-boosted). "
        "Use this BEFORE re-deriving or researching anything about the project/system the KB documents. "
        "Terms are ANDed for coverage; if no document matches all terms, the server retries with OR and "
        "returns relaxed=true. Returns ids; fetch one with kb_show. Use offset/next_offset to page.",
        {
            "query": {"type": "string",
                      "description": "space-separated terms (ANDed; auto-relaxes to OR when no AND match)"},
            "limit": {"type": "integer", "default": 8, "minimum": 0, "maximum": MAX_SEARCH_LIMIT},
            "offset": {"type": "integer", "default": 0, "minimum": 0},
            "tags": {"type": "array", "items": {"type": "string"}},
            "domain": {"type": "string"},
            "host": {"type": "string"},
            "relax": {"type": "boolean", "default": True,
                      "description": "Retry with OR when no non-meta document matches all terms."},
        },
        ["query"],
    ),
    _tool(
        "kb_show", "Read knowledge-base document",
        "Read one knowledge-base document by id (from kb_search). The body can be bounded with max_chars and "
        "continued with offset/next_offset; metadata includes the SHA-256 etag for conditional kb_put.",
        {"id": {"type": "string"},
         "max_chars": {"type": "integer", "default": 0, "minimum": 0,
                       "description": "maximum body characters to return (0 = until the end)"},
         "offset": {"type": "integer", "default": 0, "minimum": 0,
                    "description": "body character offset to start from"}},
        ["id"],
    ),
    _tool(
        "kb_list", "List knowledge-base documents",
        "List documents (id, title, tags, domain) with pagination — useful to see what the KB covers. "
        "Returns {docs, total, count, offset, next_offset}.",
        {"tag": {"type": "string"}, "domain": {"type": "string"},
         "limit": {"type": "integer", "default": DEFAULT_LIST_LIMIT, "minimum": 1, "maximum": LIST_CAP},
         "offset": {"type": "integer", "default": 0, "minimum": 0}},
        [],
    ),
    _tool(
        "kb_gaps", "Find documentation gaps",
        "Show queries that matched nothing and frequent queries — the documentation gaps to fill. "
        "Queries are logged automatically from kb_search; use this to propose missing docs.",
        {"days": {"type": "integer", "default": 7, "minimum": 0},
         "limit": {"type": "integer", "default": DEFAULT_GAPS_LIMIT, "minimum": 1,
                   "maximum": MAX_GAPS_LIMIT}},
        [],
    ),
    _tool(
        "kb_stats", "Knowledge-base health",
        "KB health: document count, domains, tags, index path/build time, write capability and counts.",
        {},
        [],
    ),
    _tool(
        "kb_put", "Install or update document",
        "Install or update a markdown document (frontmatter needs an `id:`). Disabled unless the server has a "
        "write token; use kb_stats.writes_enabled to check. For a new document, optional `path` chooses a safe "
        "relative .md location (e.g. ops/gateway.md). For an update, read kb_show.etag and pass it as `etag` "
        "to reject stale overwrites; a 409 returns the current etag so you can re-read and retry.",
        {
            "text": {"type": "string", "description": "full markdown incl. frontmatter"},
            "etag": {"type": "string",
                     "description": "optional sha256 etag from show; rejects stale updates with 409"},
            "path": {"type": "string",
                     "description": "optional safe relative .md path for a NEW document (ignored for updates)"},
            "dry_run": {"type": "boolean", "default": False,
                        "description": "validate the write and return the target/etag without changing files"},
        },
        ["text"], read_only=False,
    ),
]


def _object_schema(properties):
    return {"type": "object", "properties": properties}


_OUTPUT_SCHEMAS = {
    "kb_search": _object_schema({
        "query": {"type": "string"}, "n": {"type": "integer"},
        "hits": {"type": "array", "items": {"type": "object"}},
        "returned": {"type": "integer"}, "offset": {"type": "integer"},
        "next_offset": {"type": ["integer", "null"]}, "relaxed": {"type": "boolean"},
        "limit": {"type": "integer"},
    }),
    "kb_show": _object_schema({
        "id": {"type": "string"}, "title": {"type": "string"},
        "body": {"type": "string"}, "etag": {"type": "string"},
        "offset": {"type": "integer"}, "next_offset": {"type": ["integer", "null"]},
        "total_chars": {"type": "integer"}, "truncated": {"type": "boolean"},
        "ok": {"type": "boolean"}, "code": {"type": "integer"}, "error": {"type": "string"},
    }),
    "kb_list": _object_schema({
        "docs": {"type": "array", "items": {"type": "object"}},
        "total": {"type": "integer"}, "count": {"type": "integer"},
        "offset": {"type": "integer"}, "next_offset": {"type": ["integer", "null"]},
    }),
    "kb_gaps": _object_schema({
        "days": {"type": "integer"}, "limit": {"type": "integer"},
        "misses": {"type": "array", "items": {"type": "array"}},
        "frequent": {"type": "array", "items": {"type": "array"}},
    }),
    "kb_stats": _object_schema({
        "docs": {"type": "integer"}, "bytes": {"type": "integer"},
        "queries": {"type": "integer"}, "pruned": {"type": "integer"},
        "writes_enabled": {"type": "boolean"}, "index_exists": {"type": "boolean"},
        "domains": {"type": "array", "items": {"type": "string"}},
        "tags": {"type": "array", "items": {"type": "string"}},
    }),
    "kb_put": _object_schema({
        "ok": {"type": "boolean"}, "id": {"type": "string"},
        "path": {"type": "string"}, "etag": {"type": "string"},
        "created": {"type": "boolean"}, "dry_run": {"type": "boolean"},
        "code": {"type": "integer"}, "error": {"type": "string"},
    }),
}
for _tool_def in TOOLS:
    _tool_def["outputSchema"] = _OUTPUT_SCHEMAS[_tool_def["name"]]


def _int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _slice_body(body: str, max_chars: int, offset: int):
    total = len(body)
    start = min(max(0, offset), total)
    end = total if not max_chars else min(total, start + max_chars)
    chunk = body[start:end]
    next_offset = end if end < total else None
    if next_offset is not None:
        if start == 0:
            chunk += f"\n\n… [truncated at {max_chars} chars; doc is {total}; continue with offset={next_offset}]"
        else:
            chunk += (f"\n\n… [truncated; showing chars {start}:{end} of {total}; "
                      f"continue with offset={next_offset}]")
    return chunk, start, end, next_offset, total


def truncate_body(body: str, limit: int) -> str:
    """Truncate a document body for a bounded HTTP response."""
    return _slice_body(body, max(0, int(limit)), 0)[0]


def execute(kb: KB, name: str, args: dict, token: str | None = None):
    """Run one tool call. Returns (text, structured_payload_or_None, is_error)."""
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ValueError("arguments must be an object")
    if name == "kb_search":
        limit = max(0, min(MAX_SEARCH_LIMIT, _int(args.get("limit", 8), 8)))
        offset = max(0, _int(args.get("offset", 0), 0))
        tags = args.get("tags")
        if tags is not None and (not isinstance(tags, list)
                                 or not all(isinstance(t, str) for t in tags)):
            raise ValueError("tags must be an array of strings")
        domain = args.get("domain")
        host = args.get("host")
        if domain is not None and not isinstance(domain, str):
            raise ValueError("domain must be a string")
        if host is not None and not isinstance(host, str):
            raise ValueError("host must be a string")
        relax = args.get("relax", True)
        if not isinstance(relax, bool):
            raise ValueError("relax must be a boolean")
        out = kb.search(args.get("query", ""), limit=limit, tags=tags, domain=domain,
                        host=host, offset=offset, relax=relax)
        out["limit"] = limit
        return json.dumps(out, ensure_ascii=False), out, False
    if name == "kb_show":
        doc = kb.show(str(args.get("id", "")))
        if not doc:
            ident = args.get("id")
            payload = {"ok": False, "code": 404, "error": "not found", "id": ident}
            return f"not found: {ident}", payload, True
        limit = max(0, _int(args.get("max_chars", 0), 0))
        offset = max(0, _int(args.get("offset", 0), 0))
        chunk, start, end, next_offset, total = _slice_body(doc["body"], limit, offset)
        meta = {k: doc[k] for k in ("id", "title", "updated", "tags", "hosts", "path", "etag")}
        meta.update({"offset": start, "next_offset": next_offset, "total_chars": total,
                     "truncated": start > 0 or next_offset is not None})
        text = f"# {doc['title']}\n\n{json.dumps(meta, ensure_ascii=False)}\n\n{chunk}"
        structured = dict(doc)
        structured.update(meta)
        structured["body"] = doc["body"][start:end]
        return text, structured, False
    if name == "kb_list":
        limit = min(LIST_CAP, max(1, _int(args.get("limit", DEFAULT_LIST_LIMIT), DEFAULT_LIST_LIMIT)))
        offset = max(0, _int(args.get("offset", 0), 0))
        docs = kb.list(tag=args.get("tag"), domain=args.get("domain"))
        window = docs[offset:offset + limit]
        payload = {"docs": window, "total": len(docs), "count": len(window), "offset": offset,
                   "next_offset": offset + len(window) if offset + len(window) < len(docs) else None}
        return json.dumps(payload, ensure_ascii=False), payload, False
    if name == "kb_gaps":
        limit = min(MAX_GAPS_LIMIT, max(1, _int(args.get("limit", DEFAULT_GAPS_LIMIT),
                                                DEFAULT_GAPS_LIMIT)))
        out = kb.gaps(days=_int(args.get("days", 7), 7), limit=limit)
        return json.dumps(out, ensure_ascii=False), out, False
    if name == "kb_stats":
        out = kb.stats()
        return json.dumps(out, ensure_ascii=False), out, False
    if name == "kb_put":
        text = args.get("text", "")
        if not isinstance(text, str):
            raise ValueError("text must be a string")
        etag = args.get("etag")
        path = args.get("path")
        dry_run = args.get("dry_run", False)
        if etag is not None and not isinstance(etag, str):
            raise ValueError("etag must be a string")
        if path is not None and not isinstance(path, str):
            raise ValueError("path must be a string")
        if not isinstance(dry_run, bool):
            raise ValueError("dry_run must be a boolean")
        out = kb.put(text, token=token, etag=etag, path=path, dry_run=dry_run)
        return json.dumps(out, ensure_ascii=False), out, not bool(out.get("ok"))
    raise ValueError(f"unknown tool: {name}")


def dispatch(kb: KB, name: str, args: dict, token: str | None = None) -> str:
    """Backward-compatible text-only entry point; transports use execute()."""
    return execute(kb, name, args, token)[0]
