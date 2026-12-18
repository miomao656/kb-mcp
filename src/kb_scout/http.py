"""HTTP transport: REST endpoints for humans/scripts + streamable MCP at POST /mcp."""
from __future__ import annotations

import gzip
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__
from .core import KB
from .dashboard import DASHBOARD_HTML
from .protocol import is_modern, modern_version, rpc_error
from .stdio import handle as handle_rpc
from .tools import TOOLS, truncate_body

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
        protocol_version = "HTTP/1.1"
        server_version = f"kb-scout/{__version__}"

        def log_message(self, *args):  # quiet by default
            pass

        # -- plumbing -------------------------------------------------------
        def _send(self, code: int, body: bytes, ctype: str = "application/json",
                  cache_control: str | None = None) -> None:
            extra = []
            if cache_control and code == 200:
                etag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'
                if self.headers.get("If-None-Match") == etag:
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", cache_control)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                extra += [("ETag", etag), ("Cache-Control", cache_control)]
            accept = (self.headers.get("Accept-Encoding") or "").lower()
            if len(body) > 1024 and "gzip" in accept and code not in (204, 304):
                body = gzip.compress(body)
                extra += [("Content-Encoding", "gzip"), ("Vary", "Accept-Encoding")]
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for key, value in extra:
                self.send_header(key, value)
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
                        raise ValueError("malformed chunked body")
                    try:
                        size = int(line.split(b";")[0], 16)
                    except ValueError as exc:
                        raise ValueError("malformed chunked body") from exc
                    if size < 0:
                        raise ValueError("malformed chunked body")
                    if size == 0:
                        while self.rfile.readline(65536) not in (b"\r\n", b"\n", b""):
                            pass
                        break
                    total += size
                    if total > MAX_BODY:
                        raise PayloadTooLarge(f"request body over {MAX_BODY} bytes")
                    chunk = self.rfile.read(size)
                    if len(chunk) != size or self.rfile.read(2) != b"\r\n":
                        raise ValueError("malformed chunked body")
                    chunks.append(chunk)
                return b"".join(chunks)
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except (TypeError, ValueError) as exc:
                raise ValueError("invalid Content-Length") from exc
            if length < 0:
                raise ValueError("invalid Content-Length")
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
                return self._send(200, DASHBOARD_HTML.encode(), "text/html; charset=utf-8",
                                  cache_control="no-cache")
            if u.path == "/overview":
                stats = kb.stats()
                return self._json(200, {
                    "stats": stats,
                    "health": {"ok": True, "docs": stats["docs"], "tools": len(TOOLS),
                               "version": __version__},
                    "docs": kb.list(), "gaps": kb.gaps(), "doctor": {"problems": kb.doctor()},
                    "pruned": kb.pruned(limit=50),
                })
            if u.path == "/health":
                return self._json(200, {"ok": True, "docs": kb.count(),
                                        "tools": len(TOOLS), "version": __version__})
            if u.path == "/search":
                tags = [t for v in q.get("tags", []) for t in v.split(",") if t]
                return self._json(200, kb.search(one("q", ""), limit=_int(one("limit"), 10),
                                                 tags=tags or None, domain=one("domain"),
                                                 relax=one("relax") != "0",
                                                 host=one("host"), offset=_int(one("offset"), 0)))
            if u.path == "/show":
                doc = kb.show(one("id", ""))
                if not doc:
                    return self._json(404, {"error": "not found"})
                limit = max(0, _int(one("max_chars"), 0))
                if limit:
                    doc = dict(doc)
                    doc["body"] = truncate_body(doc["body"], limit)
                return self._json(200, doc)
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
                return self._send(200, json.dumps(TOOLS, ensure_ascii=False).encode(),
                                  cache_control="max-age=60")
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
                header_error = self._check_modern_header(msg)
                if header_error:
                    return self._json(400, header_error)
                try:
                    reply = self._rpc(msg)
                except Exception as exc:
                    return self._json(500, {"jsonrpc": "2.0", "id": None,
                                            "error": {"code": -32603, "message": str(exc)}})
                if reply is None:  # notification(s) only
                    return self._send(202, b"", "text/plain")
                if "text/event-stream" in (self.headers.get("Accept") or "").lower():
                    data = json.dumps(reply, ensure_ascii=False)
                    return self._send(200, ("event: message\ndata: " + data + "\n\n").encode(),
                                      "text/event-stream; charset=utf-8")
                status = 400 if self._reply_error(reply) else 200
                return self._json(status, reply)
            if self.path == "/put":
                try:
                    payload = self._body()
                except PayloadTooLarge:
                    return self._too_large()
                if payload is None:
                    return self._json(400, {"error": "invalid json"})
                if not isinstance(payload, dict):
                    return self._json(400, {"ok": False, "code": 400,
                                            "error": "json body must be an object"})
                text = payload.get("text", "")
                if not isinstance(text, str):
                    return self._json(400, {"ok": False, "code": 400,
                                            "error": "text must be a string"})
                etag = payload.get("etag") or self.headers.get("If-Match")
                if etag is not None and not isinstance(etag, str):
                    return self._json(400, {"ok": False, "code": 400,
                                            "error": "etag must be a string"})
                dry_run = payload.get("dry_run", False)
                if not isinstance(dry_run, bool):
                    return self._json(400, {"ok": False, "code": 400,
                                            "error": "dry_run must be a boolean"})
                path = payload.get("path")
                if path is not None and not isinstance(path, str):
                    return self._json(400, {"ok": False, "code": 400,
                                            "error": "path must be a string"})
                res = kb.put(text, token=self._auth(), etag=etag, path=path, dry_run=dry_run)
                return self._json(int(res.get("code") or (200 if res.get("ok") else 400)), res)
            if self.path == "/delete":
                try:
                    payload = self._body()
                except PayloadTooLarge:
                    return self._too_large()
                if payload is None:
                    return self._json(400, {"error": "invalid json"})
                if not isinstance(payload, dict):
                    return self._json(400, {"error": "json body must be an object"})
                res = kb.delete(str(payload.get("id") or ""), token=self._auth(),
                                reason=str(payload.get("reason") or ""))
                return self._json(int(res.get("code") or (200 if res.get("ok") else 400)), res)
            return self._json(404, {"error": "not found"})

        def _rpc(self, msg) -> dict | list | None:
            if isinstance(msg, list):
                replies = [r for r in (self._one(m) for m in msg if isinstance(m, dict)) if r]
                return replies or None
            if not isinstance(msg, dict):
                return {"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32600, "message": "invalid request"}}
            return self._one(msg)

        def _one(self, msg: dict) -> dict | None:
            return handle_rpc(kb, msg, self._auth() or default_token)

        def _reply_error(self, reply) -> bool:
            items = reply if isinstance(reply, list) else [reply]
            codes = {-32020, -32021, -32022, -32600, -32602}
            return any(isinstance(x, dict) and (x.get("error") or {}).get("code") in codes
                       for x in items)

        def _check_modern_header(self, msg) -> dict | None:
            items = msg if isinstance(msg, list) else [msg]
            modern = [x for x in items if isinstance(x, dict) and is_modern(x)]
            if not modern:
                return None
            header = self.headers.get("MCP-Protocol-Version")
            if not header or any(modern_version(x) != header for x in modern):
                return rpc_error(None, -32020, "MCP-Protocol-Version header mismatch",
                                 {"header": header, "requested": sorted({modern_version(x) for x in modern})})
            return None

    return Handler


def serve(kb: KB, bind: str = "127.0.0.1", port: int = 8117, token: str | None = None,
          quiet: bool = False) -> None:
    httpd = ThreadingHTTPServer((bind, port), make_handler(kb, token))
    if not quiet:
        print(f"kb-scout listening on http://{bind}:{port}  (root: {kb.root})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        kb.flush_queries()
