"""MCP over stdio (JSON-RPC 2.0, one message per line) — what agent harnesses spawn."""
from __future__ import annotations

import json
import sys
from urllib.parse import quote, unquote

from . import __version__
from .core import KB
from .protocol import (
    cacheable,
    complete,
    discover_result,
    empty_listing,
    is_modern,
    negotiate,
    rpc_error,
    validate_modern,
)
from .tools import INSTRUCTIONS, TOOLS, execute

SERVER = {"name": "kb-scout", "version": __version__}
RESOURCE_PREFIX = "kb://doc/"


class Writer:
    """One JSON-RPC message per line, flushed immediately."""

    def __init__(self, stream=None) -> None:
        self.stream = stream or sys.stdout

    def __call__(self, payload: dict) -> None:
        self.stream.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.stream.flush()


def handle(kb: KB, msg: dict, token: str | None) -> dict | None:
    """Process one JSON-RPC message; returns None for notifications."""
    if not isinstance(msg, dict):
        return rpc_error(None, -32600, "invalid request")
    mid, method = msg.get("id"), msg.get("method")
    if isinstance(method, str) and method.startswith("notifications/"):
        return None
    params = msg.get("params") or {}
    if not isinstance(params, dict):
        if mid is None:
            return None
        return rpc_error(mid, -32602, "params must be an object")

    if is_modern(msg) or method == "server/discover":
        err = validate_modern(msg)
        if err:
            return rpc_error(mid, err["code"], err["message"], err.get("data"))
        if method == "server/discover":
            return {"jsonrpc": "2.0", "id": mid,
                    "result": discover_result(SERVER, INSTRUCTIONS)}
        if method in ("initialize", "ping"):
            return rpc_error(mid, -32601, f"method not found: {method}")
        if method == "tools/list":
            result = cacheable({"tools": TOOLS})
        elif method == "resources/list":
            result = cacheable(_resource_listing(kb))
        elif method == "resources/templates/list":
            result = cacheable(_resource_templates())
        elif method == "resources/read":
            content = _resource_read(kb, params)
            if content is None:
                return rpc_error(mid, -32602, "resource not found")
            return {"jsonrpc": "2.0", "id": mid,
                    "result": complete(cacheable(content), SERVER)}
        elif method == "prompts/list":
            result = cacheable(empty_listing(method))
        elif method == "tools/call":
            result = _tool_result(kb, params, token)
        else:
            if mid is None:
                return None
            return rpc_error(mid, -32601, f"method not found: {method}")
        if method == "tools/call":
            return {"jsonrpc": "2.0", "id": mid, "result": complete(result, SERVER)}
        return {"jsonrpc": "2.0", "id": mid, "result": complete(cacheable(result), SERVER)}

    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": negotiate(params.get("protocolVersion")),
            "serverInfo": SERVER, "capabilities": {"tools": {}, "resources": {}},
            "instructions": INSTRUCTIONS}}
    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": mid, "result": _resource_listing(kb)}
    if method == "resources/templates/list":
        return {"jsonrpc": "2.0", "id": mid, "result": _resource_templates()}
    if method == "resources/read":
        content = _resource_read(kb, params)
        if content is None:
            return rpc_error(mid, -32602, "resource not found")
        return {"jsonrpc": "2.0", "id": mid, "result": content}
    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": mid, "result": empty_listing(method)}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        return {"jsonrpc": "2.0", "id": mid, "result": _tool_result(kb, params, token)}
    if mid is not None:
        return rpc_error(mid, -32601, f"method not found: {method}")
    return None


def _tool_result(kb: KB, params: dict, token: str | None) -> dict:
    name = params.get("name") or ""
    try:
        text, structured, is_error = execute(kb, name, params.get("arguments") or {}, token=token)
        result = {"content": [{"type": "text", "text": text}], "isError": bool(is_error)}
        if structured is not None:
            result["structuredContent"] = structured
        return result
    except Exception as exc:  # keep the session alive on tool errors
        return {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True}


def _resource_listing(kb: KB) -> dict:
    return {"resources": [
        {"uri": RESOURCE_PREFIX + quote(d["id"], safe=""), "name": d["id"],
         "title": d["title"], "description": d.get("domain") or "kb-scout document",
         "mimeType": "text/markdown"}
        for d in kb.list()
    ]}


def _resource_templates() -> dict:
    return {"resourceTemplates": [{
        "uriTemplate": RESOURCE_PREFIX + "{id}", "name": "kb-scout document",
        "description": "Read a kb-scout document by its id", "mimeType": "text/markdown",
    }]}


def _resource_read(kb: KB, params: dict) -> dict | None:
    uri = params.get("uri")
    if not isinstance(uri, str) or not uri.startswith(RESOURCE_PREFIX):
        return None
    doc = kb.show(unquote(uri[len(RESOURCE_PREFIX):]))
    if not doc:
        return None
    return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": doc["body"]}]}


def serve(kb: KB, token: str | None = None, stdin=None, stdout=None) -> None:
    write = Writer(stdout)

    def safe(msg):
        try:
            return handle(kb, msg, token)
        except Exception as exc:  # a bad request must not kill the stdio server
            return rpc_error(msg.get("id") if isinstance(msg, dict) else None, -32603, str(exc))

    for line in stdin or sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(msg, list):  # JSON-RPC batch
            replies = [r for r in (safe(m) for m in msg if isinstance(m, dict)) if r]
            if replies:
                write(replies)
            continue
        if not isinstance(msg, dict):
            continue
        reply = safe(msg)
        if reply is not None:
            write(reply)
    kb.flush_queries()
