"""MCP over stdio (JSON-RPC 2.0, one message per line) — what agent harnesses spawn."""
from __future__ import annotations

import json
import sys

from . import __version__
from .core import KB
from .protocol import empty_listing, negotiate
from .tools import TOOLS, dispatch

SERVER = {"name": "kb-mcp", "version": __version__}


class Writer:
    """One JSON-RPC message per line, flushed immediately."""

    def __init__(self, stream=None) -> None:
        self.stream = stream or sys.stdout

    def __call__(self, payload: dict) -> None:
        self.stream.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.stream.flush()


def handle(kb: KB, msg: dict, token: str | None) -> dict | None:
    """Process one JSON-RPC message; returns None for notifications."""
    mid, method = msg.get("id"), msg.get("method")
    params = msg.get("params") or {}
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": negotiate(params.get("protocolVersion")),
            "serverInfo": SERVER, "capabilities": {"tools": {}}}}
    if isinstance(method, str) and method in ("resources/list", "resources/templates/list",
                                              "prompts/list"):
        return {"jsonrpc": "2.0", "id": mid, "result": empty_listing(method)}
    if isinstance(method, str) and method.startswith("notifications/"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name") or ""
        try:
            text = dispatch(kb, name, params.get("arguments") or {}, token=token)
            return {"jsonrpc": "2.0", "id": mid,
                    "result": {"content": [{"type": "text", "text": text}], "isError": False}}
        except Exception as exc:  # keep the session alive on tool errors
            return {"jsonrpc": "2.0", "id": mid,
                    "result": {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True}}
    if mid is not None:
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": f"method not found: {method}"}}
    return None


def serve(kb: KB, token: str | None = None, stdin=None, stdout=None) -> None:
    write = Writer(stdout)
    for line in stdin or sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(msg, list):  # JSON-RPC batch
            replies = [r for r in (handle(kb, m, token) for m in msg if isinstance(m, dict)) if r]
            if replies:
                write(replies)
            continue
        if not isinstance(msg, dict):
            continue
        reply = handle(kb, msg, token)
        if reply is not None:
            write(reply)
