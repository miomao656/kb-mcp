"""HTTP transport: REST endpoints for humans/scripts + streamable MCP at POST /mcp."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__
from .core import KB
from .dashboard import DASHBOARD_HTML
from .protocol import empty_listing, negotiate
from .tools import TOOLS, dispatch

MAX_BODY = 2_000_000


class PayloadTooLarge(Exception):
    """Request body over MAX_BODY: refuse instead of buffering it."""


def _int(value: str | None, default: int) -> int:
    try:
        return int(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def make_handler(kb: KB, token: str | None = None):
    default_token = token

    class Handler(BaseHTTPRequestHandler):
        server_version = f"kb-mcp/{__version__}"

        def log_message(self, *args):  # quiet by default
            pass

        # -- plumbing -------------------------------------------------------
        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode())

        def _auth(self) -> str | None:
            got = self.headers.get("X-KB-Token") or ""
            if not got:
                auth = self.headers.get("Authorization") or ""
                got = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            return got or None

        def _read_body(self) -> bytes:
            """Content-Length or chunked transfer encoding (httpx and some MCP clients send chunked)."""
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                chunks, total = [], 0
                while True:
                    line = self.rfile.readline(65536).strip()
                    if not line:
                        break
                    try:
                        size = int(line.split(b";")[0], 16)
                    except ValueError as exc:
                        raise ValueError("malformed chunked body") from exc
                    if size == 0:
                        self.rfile.readline(65536)  # trailing CRLF
                        break
                    total += size
                    if total > MAX_BODY:
                        raise PayloadTooLarge(f"request body over {MAX_BODY} bytes")
                    chunks.append(self.rfile.read(size))
                    self.rfile.read(2)  # CRLF after each chunk
                return b"".join(chunks)
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise PayloadTooLarge(f"request body over {MAX_BODY} bytes")
            return self.rfile.read(length)

        def _body(self) -> dict | None:
            try:
                return json.loads(self._read_body() or b"{}")
            except (ValueError, OSError):
                return None

        def _too_large(self) -> None:
            self._json(413, {"error": f"request body over {MAX_BODY} bytes"})

        # -- routes ---------------------------------------------------------
        def do_GET(self) -> None:
            u = urlparse(self.path)
            q = parse_qs(u.query)
            one = lambda k, d=None: (q.get(k) or [d])[0]  # noqa: E731
            if u.path in ("/", "/ui"):
                return self._send(200, DASHBOARD_HTML.encode(), "text/html; charset=utf-8")
            if u.path == "/health":
                return self._json(200, {"ok": True, "docs": len(kb.list()),
                                        "tools": len(TOOLS), "version": __version__})
            if u.path == "/search":
                tags = [t for v in q.get("tags", []) for t in v.split(",") if t]
                return self._json(200, kb.search(one("q", ""), limit=_int(one("limit"), 10),
                                                 tags=tags or None, domain=one("domain"),
                                                 relax=one("relax") != "0"))
            if u.path == "/show":
                doc = kb.show(one("id", ""))
                return self._json(200, doc) if doc else self._json(404, {"error": "not found"})
            if u.path == "/list":
                return self._json(200, kb.list(tag=one("tag"), domain=one("domain")))
            if u.path == "/gaps":
                return self._json(200, kb.gaps(days=_int(one("days"), 7)))
            if u.path == "/stats":
                return self._json(200, kb.stats())
            if u.path == "/pruned":
                return self._json(200, kb.pruned(limit=_int(one("limit"), 50)))
            if u.path == "/doctor":
                return self._json(200, {"problems": kb.doctor()})
            if u.path == "/tools":
                return self._json(200, TOOLS)
            if u.path == "/mcp":
                return self._send(405, b"use POST /mcp", "text/plain")
            return self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path.startswith("/mcp"):
                try:
                    msg = self._body()
                except PayloadTooLarge:
                    return self._too_large()
                if msg is None:
                    return self._json(400, {"error": "invalid json"})
                reply = self._rpc(msg)
                if reply is None:  # notification(s) only
                    return self._send(202, b"", "text/plain")
                if "text/event-stream" in (self.headers.get("Accept") or "").lower():
                    data = json.dumps(reply, ensure_ascii=False)
                    return self._send(200, ("event: message\ndata: " + data + "\n\n").encode(),
                                      "text/event-stream; charset=utf-8")
                return self._json(200, reply)
            if self.path == "/put":
                try:
                    payload = self._body()
                except PayloadTooLarge:
                    return self._too_large()
                if payload is None:
                    return self._json(400, {"error": "invalid json"})
                return self._json(200, kb.put(payload.get("text", ""), token=self._auth()))
            if self.path == "/delete":
                try:
                    payload = self._body()
                except PayloadTooLarge:
                    return self._too_large()
                if payload is None:
                    return self._json(400, {"error": "invalid json"})
                res = kb.delete(str(payload.get("id") or ""), token=self._auth(),
                                reason=str(payload.get("reason") or ""))
                return self._json(int(res.get("code") or (200 if res.get("ok") else 400)), res)
            return self._json(404, {"error": "not found"})

        def _rpc(self, msg) -> dict | list | None:
            if isinstance(msg, list):
                replies = [r for r in (self._one(m) for m in msg if isinstance(m, dict)) if r]
                return replies or None
            return self._one(msg)

        def _one(self, msg: dict) -> dict | None:
            mid, method = msg.get("id"), msg.get("method")
            params = msg.get("params") or {}
            if method == "initialize":
                return {"jsonrpc": "2.0", "id": mid, "result": {
                    "protocolVersion": negotiate(params.get("protocolVersion")),
                    "serverInfo": {"name": "kb-mcp", "version": __version__},
                    "capabilities": {"tools": {}}}}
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
                try:
                    text = dispatch(kb, params.get("name") or "",
                                    params.get("arguments") or {},
                                    token=self._auth() or default_token)
                    return {"jsonrpc": "2.0", "id": mid,
                            "result": {"content": [{"type": "text", "text": text}], "isError": False}}
                except Exception as exc:
                    return {"jsonrpc": "2.0", "id": mid,
                            "result": {"content": [{"type": "text", "text": f"error: {exc}"}],
                                       "isError": True}}
            if mid is None:
                return None
            return {"jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32601, "message": f"method not found: {method}"}}

    return Handler


def serve(kb: KB, bind: str = "127.0.0.1", port: int = 8117, token: str | None = None,
          quiet: bool = False) -> None:
    httpd = ThreadingHTTPServer((bind, port), make_handler(kb, token))
    if not quiet:
        print(f"kb-mcp listening on http://{bind}:{port}  (root: {kb.root})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
