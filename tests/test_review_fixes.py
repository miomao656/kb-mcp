"""Regression tests for the 2026-12-18 hardening review."""
import io
import json
import pathlib
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from kb_scout import KB
from kb_scout import http as http_mod
from kb_scout import stdio as stdio_mod
from kb_scout.protocol import LEGACY_PROTOCOL, PROTOCOL, SUPPORTED

DOC = "---\nid: %s\ntitle: %s\nupdated: 2026-01-01\ntags: [%s]\nkeywords: [%s]\n---\n\n%s"
MODERN_META = {
    "io.modelcontextprotocol/protocolVersion": PROTOCOL,
    "io.modelcontextprotocol/clientCapabilities": {},
}


def _kb(tmp_path):
    root = tmp_path / "kb"
    (root / "ops").mkdir(parents=True)
    (root / "ops" / "gateway.md").write_text(
        DOC % ("gateway", "Gateway", "net", "keywordonly", "The gateway runs DNS on port 53."))
    (root / "_meta").mkdir()
    (root / "_meta" / "token").write_text("secret")
    return KB(root)


def _serve(kb):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), http_mod.make_handler(kb))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    return httpd, base


def _post(base, path, payload, headers=None, method="POST"):
    req = urllib.request.Request(
        base + path, data=json.dumps(payload).encode(), method=method,
        headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def test_symlink_reads_stay_inside_root(tmp_path):
    kb = _kb(tmp_path)
    outside = tmp_path / "outside.md"
    outside.write_text("---\nid: leaked\ntitle: Leak\n---\n\nOUTSIDE_SECRET_TEXT")
    (kb.root / "leak.md").symlink_to(outside)
    assert [d["id"] for d in kb.load()] == ["gateway"]
    assert kb.show("leak") is None
    assert kb.search("OUTSIDE_SECRET_TEXT", log=False)["n"] == 0
    kb.reindex()
    assert kb.search("OUTSIDE_SECRET_TEXT", log=False)["n"] == 0


def test_keywords_are_searchable(tmp_path):
    kb = _kb(tmp_path)
    assert kb.search("keywordonly", log=False)["hits"][0]["id"] == "gateway"


def test_gaps_and_pruned_ignore_non_object_json(tmp_path):
    kb = _kb(tmp_path)
    (kb.meta / "queries.jsonl").write_text(
        "[]\n" + json.dumps({"q": "missing", "n": 0,
                             "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")}) + "\n")
    assert kb.gaps(7)["misses"] == [(1, "missing")]
    (kb.meta / "pruned.jsonl").write_text("[]\n" + json.dumps({"id": "gone"}) + "\n")
    assert kb.pruned() == [{"id": "gone"}]


def test_put_etag_conflict_and_utf8(tmp_path):
    kb = _kb(tmp_path)
    first = kb.put(DOC % ("gateway", "Gateway", "net", "k", "đ ž"), token="secret")
    assert first["ok"] and first["etag"] == kb.show("gateway")["etag"]
    conflict = kb.put(DOC % ("gateway", "Gateway", "net", "k", "new"), token="secret",
                      etag="stale")
    assert conflict["ok"] is False and conflict["code"] == 409
    updated = kb.put(DOC % ("gateway", "Gateway", "net", "k", "new"), token="secret",
                     etag=first["etag"])
    assert updated["ok"] and "new" in kb.show("gateway")["body"]
    assert kb.show("gateway")["etag"] != first["etag"]


def test_query_log_is_bounded(tmp_path):
    kb = _kb(tmp_path)
    kb.search("x" * 5000, log=True)
    line = (kb.meta / "queries.jsonl").read_text().splitlines()[-1]
    assert len(json.loads(line)["q"]) == 2000


def test_put_io_errors_are_returned(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    assert kb.put(DOC % ("x", "X", "n", "k", "body"), token="secret")["ok"]
    original_read_text = pathlib.Path.read_text

    def broken_read(self, *a, **k):
        if self.name == "x.md":
            raise OSError("read failed")
        return original_read_text(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", broken_read)
    res = kb.put(DOC % ("x", "X", "n", "k", "again"), token="secret")
    assert res["code"] == 500 and "read failed" in res["error"]
    monkeypatch.undo()

    def broken_write(path, text):
        raise OSError("write failed")

    monkeypatch.setattr(KB, "_atomic_write", staticmethod(broken_write))
    res = kb.put(DOC % ("x", "X", "n", "k", "again"), token="secret")
    assert res["code"] == 500 and "write failed" in res["error"]


def test_iter_paths_skips_unresolvable_entries(tmp_path, monkeypatch):
    kb = _kb(tmp_path)

    def broken_resolve(self):
        raise OSError("cannot resolve")

    monkeypatch.setattr(pathlib.Path, "resolve", broken_resolve)
    assert kb.load() == []


def test_http_show_max_chars_and_write_statuses(tmp_path):
    kb = _kb(tmp_path)
    httpd, base = _serve(kb)
    try:
        with urllib.request.urlopen(base + "/show?id=gateway&max_chars=5", timeout=5) as r:
            doc = json.loads(r.read())
        assert doc["body"].lstrip().startswith("The")
        assert "truncated at 5 chars" in doc["body"]
        code, body = _post(base, "/put", {"text": DOC % ("x", "X", "n", "k", "body")})
        assert code == 403 and body["ok"] is False
        code, body = _post(base, "/put", [1, 2])
        assert code == 400 and body["ok"] is False
        code, body = _post(base, "/delete", [1, 2])
        assert code == 400 and body["error"]
        code, body = _post(base, "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                          "params": "bad"})
        assert code == 400 and body["error"]["code"] == -32602
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_http_put_etag_and_invalid_fields(tmp_path):
    kb = _kb(tmp_path)
    httpd, base = _serve(kb)
    try:
        code, body = _post(base, "/put", {"text": DOC % ("x", "X", "n", "k", "body"),
                                          "etag": 3}, {"X-KB-Token": "secret"})
        assert code == 400 and body["ok"] is False
        code, body = _post(base, "/put", {"text": DOC % ("x", "X", "n", "k", "body"),
                                          "dry_run": "yes"}, {"X-KB-Token": "secret"})
        assert code == 400 and body["ok"] is False
        code, body = _post(base, "/put", {"text": DOC % ("x", "X", "n", "k", "body"),
                                          "path": 3}, {"X-KB-Token": "secret"})
        assert code == 400 and body["ok"] is False
        code, body = _post(base, "/put", {"text": 3}, {"X-KB-Token": "secret"})
        assert code == 400 and body["ok"] is False
        code, body = _post(base, "/put", {"text": DOC % ("x", "X", "n", "k", "body")},
                           {"X-KB-Token": "secret"})
        assert code == 200 and body["ok"]
        etag = body["etag"]
        code, body = _post(base, "/put", {"text": DOC % ("x", "X", "n", "k", "other"),
                                          "etag": "bad"}, {"X-KB-Token": "secret"})
        assert code == 409 and body["code"] == 409
        code, body = _post(base, "/put", {"text": DOC % ("x", "X", "n", "k", "other")},
                           {"X-KB-Token": "secret", "If-Match": etag})
        assert code == 200 and body["ok"]
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_http_negative_content_length_and_chunk_errors(tmp_path):
    kb = _kb(tmp_path)
    httpd, base = _serve(kb)
    port = httpd.server_address[1]
    try:
        req = (b"POST /mcp HTTP/1.1\r\nHost: localhost\r\nContent-Length: -1\r\n"
               b"Connection: close\r\n\r\n")
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.sendall(req)
            data = sock.recv(4096)
        assert b"400" in data.split(b"\r\n")[0]
        bad = (b"POST /mcp HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n"
               b"Connection: close\r\nConnection: close\r\n\r\n"
               b"1\r\n{\r\n0\r\n\r\n")
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.sendall(bad)
            data = sock.recv(4096)
        assert b"400" in data.split(b"\r\n")[0]
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_http_malformed_rpc_and_chunk_framing(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    httpd, base = _serve(kb)
    port = httpd.server_address[1]
    try:
        code, body = _post(base, "/mcp", "not an object")
        assert code == 400 and body["error"]["code"] == -32600
        for raw_chunks in (
            b"\r\n0\r\n\r\n",                       # blank size line
            b"-1\r\nx\r\n0\r\n\r\n",              # negative size
            b"1\r\n{x\r\n0\r\n\r\n",               # missing CRLF after chunk data
        ):
            raw = (b"POST /mcp HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n"
                   b"Connection: close\r\n\r\n") + raw_chunks
            with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                sock.sendall(raw)
                data = sock.recv(4096)
            assert b"400" in data.split(b"\r\n")[0], raw_chunks
        # A zero chunk may be followed by trailer headers; the server consumes them.
        trailers = (b"POST /mcp HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n"
                    b"Connection: close\r\n\r\n0\r\nX-Trailer: yes\r\n\r\n")
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.sendall(trailers)
            data = sock.recv(4096)
        assert b"202" in data.split(b"\r\n")[0]
        bad_length = (b"POST /mcp HTTP/1.1\r\nHost: localhost\r\nContent-Length: abc\r\n"
                      b"Connection: close\r\n\r\n")
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.sendall(bad_length)
            data = sock.recv(4096)
        assert b"400" in data.split(b"\r\n")[0]
    finally:
        httpd.shutdown()
        httpd.server_close()

    def boom(*a, **k):
        raise RuntimeError("handler exploded")

    monkeypatch.setattr(http_mod, "handle_rpc", boom)
    httpd, base = _serve(kb)
    try:
        code, body = _post(base, "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
        assert code == 500 and body["error"]["code"] == -32603
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_stdio_bad_params_keeps_the_session_alive(tmp_path):
    kb = _kb(tmp_path)
    lines = [
        json.dumps({"id": 1, "method": "initialize", "params": "bad"}),
        json.dumps({"id": 2, "method": "ping"}),
        json.dumps({"id": 3, "method": "initialize", "params": {}}),
    ]
    out = io.StringIO()
    stdio_mod.serve(kb, stdin=io.StringIO("\n".join(lines)), stdout=out)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert replies[0]["error"]["code"] == -32602
    assert replies[1]["result"] == {}
    assert replies[2]["result"]["protocolVersion"] == LEGACY_PROTOCOL


def test_modern_protocol_discovery_and_stateless_tools(tmp_path):
    kb = _kb(tmp_path)
    discover = stdio_mod.handle(kb, {"id": 1, "method": "server/discover",
                                    "params": {"_meta": MODERN_META}}, None)
    result = discover["result"]
    assert result["resultType"] == "complete"
    assert set(result["supportedVersions"]) == set(SUPPORTED)
    assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "kb-scout"
    listed = stdio_mod.handle(kb, {"id": 2, "method": "tools/list",
                                  "params": {"_meta": MODERN_META}}, None)["result"]
    assert listed["resultType"] == "complete" and listed["tools"]
    called = stdio_mod.handle(kb, {"id": 3, "method": "tools/call",
                                  "params": {"name": "kb_stats", "arguments": {},
                                             "_meta": MODERN_META}}, None)["result"]
    assert called["resultType"] == "complete" and not called["isError"]
    assert stdio_mod.handle(kb, {"id": 4, "method": "initialize",
                                "params": {"_meta": MODERN_META}}, None)["error"]["code"] == -32601
    unsupported = dict(MODERN_META)
    unsupported["io.modelcontextprotocol/protocolVersion"] = "1999-01-01"
    err = stdio_mod.handle(kb, {"id": 5, "method": "tools/list",
                               "params": {"_meta": unsupported}}, None)["error"]
    assert err["code"] == -32022 and "1999-01-01" in err["data"]["requested"]
    missing = {"io.modelcontextprotocol/protocolVersion": PROTOCOL}
    assert stdio_mod.handle(kb, {"id": 6, "method": "tools/list",
                                "params": {"_meta": missing}}, None)["error"]["code"] == -32602
    assert stdio_mod.handle(kb, {"id": 7, "method": "resources/list",
                                "params": {"_meta": MODERN_META}}, None)["result"]["resources"]
    assert stdio_mod.handle(kb, {"id": 8, "method": "unknown",
                                "params": {"_meta": MODERN_META}}, None)["error"]["code"] == -32601
    assert stdio_mod.handle(kb, {"method": "unknown",
                                "params": {"_meta": MODERN_META}}, None) is None


def test_modern_cacheable_results_include_ttl_and_scope(tmp_path):
    kb = _kb(tmp_path)
    for method, key in (("tools/list", "tools"), ("resources/list", "resources"),
                        ("resources/templates/list", "resourceTemplates"),
                        ("prompts/list", "prompts")):
        result = stdio_mod.handle(kb, {"id": 1, "method": method,
                                       "params": {"_meta": MODERN_META}}, None)["result"]
        assert result[key] is not None
        assert result["ttlMs"] == 0 and result["cacheScope"] == "private"
    read = stdio_mod.handle(kb, {
        "id": 2, "method": "resources/read",
        "params": {"uri": "kb://doc/gateway", "_meta": MODERN_META}}, None)["result"]
    assert read["contents"] and read["ttlMs"] == 0 and read["cacheScope"] == "private"
    call = stdio_mod.handle(kb, {
        "id": 3, "method": "tools/call",
        "params": {"name": "kb_stats", "arguments": {}, "_meta": MODERN_META}},
        None)["result"]
    assert "ttlMs" not in call and "cacheScope" not in call


def test_protocol_validation_branches_and_stdio_exception(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    from kb_scout.protocol import modern_version, validate_modern
    assert modern_version({"params": {}}) is None
    assert modern_version({"params": {"_meta": {}}}) is None
    assert validate_modern({"method": "tools/list", "params": "bad"})["code"] == -32602
    assert validate_modern({"method": "tools/list", "params": {}})["code"] == -32602
    assert stdio_mod.handle(kb, "bad", None)["error"]["code"] == -32600
    assert stdio_mod.handle(kb, {"method": "tools/list", "params": "bad"}, None) is None

    def boom(*a, **k):
        raise RuntimeError("stdio exploded")

    monkeypatch.setattr(stdio_mod, "handle", boom)
    out = io.StringIO()
    stdio_mod.serve(kb, stdin=io.StringIO('{"id": 1, "method": "ping"}\n'), stdout=out)
    assert json.loads(out.getvalue())["error"]["code"] == -32603


def test_http_modern_protocol_header_and_result_type(tmp_path):
    kb = _kb(tmp_path)
    httpd, base = _serve(kb)
    try:
        def modern(method, params=None):
            p = dict(params or {})
            p["_meta"] = MODERN_META
            return {"jsonrpc": "2.0", "id": 1, "method": method, "params": p}
        payload = modern("server/discover")
        code, body = _post(base, "/mcp", payload,
                           {"MCP-Protocol-Version": PROTOCOL})
        assert code == 200 and body["result"]["resultType"] == "complete"
        code, body = _post(base, "/mcp", payload)
        assert code == 400 and body["error"]["code"] == -32020
        code, body = _post(base, "/mcp", payload, {"MCP-Protocol-Version": "1999-01-01"})
        assert code == 400 and body["error"]["code"] == -32020
        code, body = _post(base, "/mcp", modern("tools/list"),
                           {"MCP-Protocol-Version": PROTOCOL})
        assert code == 200 and body["result"]["resultType"] == "complete"
    finally:
        httpd.shutdown()
        httpd.server_close()
