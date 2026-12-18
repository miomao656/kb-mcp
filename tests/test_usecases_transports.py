"""Use-case coverage for the MCP transports (stdio + HTTP), tool dispatch and the CLI.

These tests speak the real wire protocols over real sockets/streams: the point is that a
harness calling kb_search/kb_show gets the same behaviour no matter which transport it used.
"""
import io
import json
import pathlib
import socket
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import kb_scout.cli as cli
import kb_scout.http as http_mod
import kb_scout.stdio as stdio_mod
from kb_scout import KB
from kb_scout.tools import TOOLS, dispatch

DOC = "---\nid: %s\ntitle: %s\nupdated: 2026-01-01\ntags: [%s]\nhosts: [lab]\n---\n\n%s"


def make_vault_root(root: pathlib.Path) -> pathlib.Path:
    make_vault(root)
    return root


def make_vault(root: pathlib.Path) -> KB:
    kb = KB(root)
    (root / "ops").mkdir(parents=True, exist_ok=True)
    (root / "ops" / "gateway.md").write_text(DOC % ("gateway", "Gateway", "net", "dns resolver on port 53"))
    (root / "ops" / "backup.md").write_text(DOC % ("backup", "Backup", "ops", "nightly vzdump to nas"))
    return kb


# --------------------------------------------------------------- stdio transport
def test_uc_stdio_initialize_tools_and_negotiation(vault):
    init = stdio_mod.handle(vault, {"id": 1, "method": "initialize",
                                    "params": {"protocolVersion": "2024-11-05"}}, None)
    assert init["result"]["protocolVersion"] == "2024-11-05"
    assert init["result"]["serverInfo"]["version"] != "0.1.1"      # version drift regression
    assert stdio_mod.handle(vault, {"id": 2, "method": "tools/list"}, None)["result"]["tools"]
    assert stdio_mod.handle(vault, {"id": 3, "method": "ping"}, None)["result"] == {}
    resources = stdio_mod.handle(vault, {"id": 4, "method": "resources/list"}, None)["result"]
    assert resources["resources"] and all(r["uri"].startswith("kb://doc/") for r in resources["resources"])
    templates = stdio_mod.handle(vault, {"id": 4, "method": "resources/templates/list"}, None)["result"]
    assert templates["resourceTemplates"][0]["uriTemplate"] == "kb://doc/{id}"
    assert stdio_mod.handle(vault, {"id": 4, "method": "prompts/list"}, None)["result"] == {"prompts": []}


def test_uc_stdio_tool_call_and_errors(vault):
    ok = stdio_mod.handle(vault, {"id": 1, "method": "tools/call",
                                  "params": {"name": "kb_stats", "arguments": {}}}, None)
    assert ok["result"]["isError"] is False
    bad = stdio_mod.handle(vault, {"id": 2, "method": "tools/call",
                                   "params": {"name": "nope", "arguments": {}}}, None)
    assert bad["result"]["isError"] is True and "unknown tool" in bad["result"]["content"][0]["text"]
    assert stdio_mod.handle(vault, {"id": 3, "method": "nope"}, None)["error"]["code"] == -32601
    assert stdio_mod.handle(vault, {"method": "notifications/initialized"}, None) is None


def test_uc_stdio_serve_loop(vault):
    lines = [
        "",
        "not json",
        json.dumps({"id": 1, "method": "ping"}),
        json.dumps([{"id": 2, "method": "ping"}, "ignored", {"method": "notifications/initialized"}]),
        json.dumps("bare string"),
        json.dumps([{"method": "notifications/initialized"}]),
        json.dumps({"method": "notifications/initialized"}),
    ]
    out = io.StringIO()
    stdio_mod.serve(vault, stdin=io.StringIO("\n".join(lines)), stdout=out)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    flatten = [r for item in replies for r in (item if isinstance(item, list) else [item])]
    assert [r["id"] for r in flatten] == [1, 2]


# --------------------------------------------------------------- tool layer
def test_uc_tools_cover_every_tool(vault):
    assert json.loads(dispatch(vault, "kb_search", {"query": "gateway", "limit": "bad"}))["n"] >= 1
    assert json.loads(dispatch(vault, "kb_search", {"query": "port", "tags": ["net"]}))["hits"]
    assert json.loads(dispatch(vault, "kb_search", {"query": "vzdump", "domain": "ops"}))["hits"]
    shown = dispatch(vault, "kb_show", {"id": "gateway"})
    assert "Gateway" in shown and "port 53" in shown
    assert "not found" in dispatch(vault, "kb_show", {"id": "ghost"})
    truncated = dispatch(vault, "kb_show", {"id": "gateway", "max_chars": 5})
    assert "truncated at 5" in truncated
    listed = json.loads(dispatch(vault, "kb_list", {"limit": 1}))
    assert listed["count"] == 1 and listed["total"] == 3
    assert [d["id"] for d in json.loads(dispatch(vault, "kb_list", {"domain": "ops"}))["docs"]] == ["backup", "gateway"]
    assert "misses" in json.loads(dispatch(vault, "kb_gaps", {"days": "bad"}))
    assert "docs" in json.loads(dispatch(vault, "kb_stats", {}))
    assert json.loads(dispatch(vault, "kb_put", {"text": DOC % ("new", "New", "ops", "x")}))["ok"] is False
    with pytest.raises(ValueError):
        dispatch(vault, "missing_tool", {})
    assert [t["name"] for t in TOOLS][:3] == ["kb_search", "kb_show", "kb_list"]


# --------------------------------------------------------------- HTTP transport
def serve(kb, token=None):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), http_mod.make_handler(kb, token))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def get(base, path):
    with urllib.request.urlopen(base + path, timeout=5) as r:
        return r.status, json.loads(r.read() or b"{}")


def post(base, path, payload, headers=None, raw=False):
    body = payload if raw else json.dumps(payload).encode()
    req = urllib.request.Request(base + path, data=body, method="POST",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, json.loads(r.read() or b"{}")


def test_uc_http_read_routes(vault):
    httpd, base = serve(vault)
    try:
        assert urllib.request.urlopen(base + "/", timeout=5).status == 200
        assert urllib.request.urlopen(base + "/ui", timeout=5).status == 200
        status, health = get(base, "/health")
        assert status == 200 and health["docs"] == 3 and health["version"]
        assert get(base, "/search?q=gateway")[1]["hits"][0]["id"] == "gateway"
        assert get(base, "/search?q=port&tags=net&limit=bad")[1]["hits"]
        assert get(base, "/search?q=vzdump&domain=ops")[1]["hits"]
        assert get(base, "/show?id=backup")[0] == 200
        try:
            get(base, "/show?id=ghost")
            assert False, "expected 404"
        except urllib.error.HTTPError as e:
            assert e.code == 404
        assert len(get(base, "/list")[1]) == 3
        assert get(base, "/list?tag=ops")[1]
        assert get(base, "/list?domain=ops")[1]
        assert "misses" in get(base, "/gaps?days=bad")[1]
        assert get(base, "/stats")[1]["docs"] == 3
        assert get(base, "/pruned?limit=bad")[1] == []
        assert get(base, "/doctor")[1]["problems"] == []
        assert [t["name"] for t in get(base, "/tools")[1]][0] == "kb_search"
        try:
            urllib.request.urlopen(base + "/mcp", timeout=5)
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 405
        try:
            get(base, "/nope")
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        httpd.shutdown()


def test_uc_http_mcp_rpc(vault):
    httpd, base = serve(vault)
    try:
        status, res = post(base, "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                          "params": {"protocolVersion": "2025-03-26"}})
        assert status == 200 and res["result"]["protocolVersion"] == "2025-03-26"
        listed = post(base, "/mcp", {"jsonrpc": "2.0", "id": 2, "method": "resources/list"})[1]
        assert len(listed["result"]["resources"]) == 3
        assert post(base, "/mcp", {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})[1]["result"]["tools"]
        assert post(base, "/mcp", {"jsonrpc": "2.0", "id": 4, "method": "ping"})[1]["result"] == {}
        assert post(base, "/mcp", {"jsonrpc": "2.0", "id": 5, "method": "unknown"})[1]["error"]["code"] == -32601
        ok = post(base, "/mcp", {"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                                 "params": {"name": "kb_stats", "arguments": {}}})[1]
        assert ok["result"]["isError"] is False
        bad = post(base, "/mcp", {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                  "params": {"name": "nope"}})[1]
        assert bad["result"]["isError"] is True
        # batch + notifications
        status, batch = post(base, "/mcp", [{"jsonrpc": "2.0", "id": 8, "method": "ping"},
                                            {"jsonrpc": "2.0", "method": "notifications/initialized"}])
        assert status == 200 and batch[0]["id"] == 8
        status, empty = post(base, "/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert status == 202 and empty == {}
    finally:
        httpd.shutdown()


def test_uc_http_invalid_and_oversized_requests(vault, monkeypatch):
    httpd, base = serve(vault)
    try:
        try:
            post(base, "/mcp", b"{not json", raw=True)
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 400
        try:
            post(base, "/put", b"{not json", raw=True)
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 400
        try:
            post(base, "/delete", b"{not json", raw=True)
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 400
        try:
            get(base, "/post-unknown")
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 404
        monkeypatch.setattr(http_mod, "MAX_BODY", 10)
        try:
            post(base, "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 413
        try:
            post(base, "/put", {"text": "x" * 100})
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 413
        try:
            post(base, "/delete", {"id": "x"})
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 413
        try:
            post(base, "/unknown", {"a": 1})
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        httpd.shutdown()


def test_uc_http_sse_response(vault):
    httpd, base = serve(vault)
    try:
        req = urllib.request.Request(
            base + "/mcp", data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode(),
            method="POST", headers={"Content-Type": "application/json",
                                    "Accept": "text/event-stream"})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.headers["Content-Type"].startswith("text/event-stream")
            text = r.read().decode()
        assert text.startswith("event: message\ndata: ") and '"id": 1' in text
    finally:
        httpd.shutdown()


def test_uc_http_chunked_body(vault):
    httpd, base = serve(vault)
    port = httpd.server_address[1]
    try:
        payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode()
        chunks = b"5\r\n" + payload[:5] + b"\r\n" + hex(len(payload) - 5)[2:].encode() + b"\r\n" \
                 + payload[5:] + b"\r\n0\r\n\r\n"
        raw = (b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nTransfer-Encoding: chunked\r\n"
               b"Content-Type: application/json\r\nConnection: close\r\n\r\n") + chunks
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.sendall(raw)
            data = sock.recv(65536)
        assert b"200" in data.split(b"\r\n")[0] and b"\x00" not in data
    finally:
        httpd.shutdown()


def test_uc_http_write_endpoints_are_token_gated(vault):
    httpd, base = serve(vault)
    try:
        try:
            post(base, "/put", {"text": DOC % ("new", "New", "ops", "body")})
            assert False, "expected 403 without a token"
        except urllib.error.HTTPError as e:
            assert e.code == 403
        try:
            post(base, "/delete", {"id": "backup"})
            assert False, "expected 403 without a token"
        except urllib.error.HTTPError as e:
            assert e.code == 403
        (vault.root / "_meta").mkdir(exist_ok=True)
        vault.token_file.write_text("secret")
        status, res = post(base, "/put", {"text": DOC % ("new", "New", "ops", "body")},
                           {"X-KB-Token": "secret"})
        assert res["ok"] is True
        status, res = post(base, "/delete", {"id": "new", "reason": "x"},
                           {"X-KB-Token": "secret"})
        assert res["ok"] is True
    finally:
        httpd.shutdown()


def test_uc_http_mcp_write_uses_server_token(vault):
    (vault.root / "_meta").mkdir(exist_ok=True)
    vault.token_file.write_text("server-token")
    httpd, base = serve(vault, token="server-token")       # --token fallback for MCP writes
    try:
        res = post(base, "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": "kb_put",
                                             "arguments": {"text": DOC % ("t", "T", "ops", "b")}}})[1]
        assert json.loads(res["result"]["content"][0]["text"])["ok"] is True
    finally:
        httpd.shutdown()


def test_uc_http_serve_handles_keyboard_interrupt(vault, monkeypatch):
    class FakeServer:
        server_address = ("127.0.0.1", 0)

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            pass

    monkeypatch.setattr(http_mod, "ThreadingHTTPServer", lambda *a, **k: FakeServer())
    http_mod.serve(vault, port=0, quiet=True)


# --------------------------------------------------------------- CLI
def cli_main(root, *argv):
    return cli.main(["--root", str(root)] + list(argv))


def test_uc_cli_read_commands(tmp_path, capsys):
    vault_path = make_vault_root(tmp_path)
    assert cli_main(vault_path, "search", "gateway") == 0
    assert "gateway" in capsys.readouterr().out
    assert cli_main(vault_path, "search", "gateway", "--json") == 0
    assert capsys.readouterr().out.strip().startswith("{")
    assert cli_main(vault_path, "search", "vzdump", "--tags", "ops", "--domain", "ops") == 0
    assert cli_main(vault_path, "show", "gateway") == 0
    assert "path: ops/gateway.md" in capsys.readouterr().out
    assert cli_main(vault_path, "show", "ghost") == 1
    assert "not found" in capsys.readouterr().err
    assert cli_main(vault_path, "list") == 0 and "gateway" in capsys.readouterr().out
    assert cli_main(vault_path, "list", "--json") == 0
    assert capsys.readouterr().out.strip().startswith("[")
    assert cli_main(vault_path, "gaps") == 0
    assert cli_main(vault_path, "stats") == 0 and "docs" in capsys.readouterr().out
    assert cli_main(vault_path, "doctor") == 0 and capsys.readouterr().out.strip() == "ok"


def test_uc_cli_write_commands_and_audit(capsys, tmp_path):
    vault_path = make_vault_root(tmp_path)
    (vault_path / "_meta").mkdir(exist_ok=True)
    (vault_path / "_meta" / "token").write_text("tok")
    doc = tmp_path / "new.md"
    doc.write_text(DOC % ("new", "New", "ops", "body"))
    assert cli_main(vault_path, "put", str(doc), "--token", "tok") == 0
    assert '"ok": true' in capsys.readouterr().out
    monkeypatch_stdin = io.StringIO(DOC % ("stdin", "Stdin", "ops", "b"))
    import sys as _sys
    old_stdin, _sys.stdin = _sys.stdin, monkeypatch_stdin
    try:
        assert cli_main(vault_path, "put", "-", "--token", "tok") == 0      # stdin path
    finally:
        _sys.stdin = old_stdin
    capsys.readouterr()
    assert cli_main(vault_path, "delete", "new", "--token", "tok", "--reason", "test") == 0
    capsys.readouterr()
    assert cli_main(vault_path, "delete", "new", "--token", "tok") == 1     # already gone
    capsys.readouterr()
    assert cli_main(vault_path, "reindex") == 0
    assert cli_main(vault_path, "reindex") == 0            # second run: up to date
    assert "up to date" in capsys.readouterr().out
    assert cli_main(vault_path, "reindex", "--force") == 0
    assert "rebuilt" in capsys.readouterr().out


def test_uc_cli_put_without_token_fails(capsys, tmp_path):
    vault_path = make_vault_root(tmp_path)
    doc = tmp_path / "x.md"
    doc.write_text(DOC % ("x", "X", "ops", "y"))
    assert cli_main(vault_path, "put", str(doc)) == 1
    capsys.readouterr()


def test_uc_cli_doctor_problems_exit_one(capsys, tmp_path):
    vault_path = make_vault_root(tmp_path)
    (vault_path / "dupe.md").write_text(DOC % ("gateway", "Dupe", "ops", "body"))
    assert cli_main(vault_path, "doctor") == 1
    assert "duplicate id" in capsys.readouterr().out


def test_uc_cli_serve_and_mcp_dispatch(tmp_path, monkeypatch):
    vault_path = make_vault_root(tmp_path)
    calls = {}
    monkeypatch.setattr(http_mod, "serve", lambda kb, **kw: calls.setdefault("http", kw))
    monkeypatch.setattr(stdio_mod, "serve", lambda kb, **kw: calls.setdefault("stdio", kw))
    assert cli_main(vault_path, "serve", "--port", "0", "--quiet") == 0
    assert calls["http"]["port"] == 0
    assert cli_main(vault_path, "mcp") == 0
    assert "stdio" in calls


def test_uc_cli_keyboard_interrupt_and_oserror(tmp_path, monkeypatch):
    vault_path = make_vault_root(tmp_path)
    monkeypatch.setattr(cli, "_run", lambda kb, args: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert cli_main(vault_path, "stats") == 130
    monkeypatch.setattr(cli, "_run", lambda kb, args: (_ for _ in ()).throw(OSError("disk")))
    assert cli_main(vault_path, "stats") == 1


def test_uc_cli_reindex_failure_exit_one(tmp_path, monkeypatch, capsys):
    vault_path = make_vault_root(tmp_path)
    def boom(*a, **k):
        raise OSError("read-only index")

    monkeypatch.setattr(KB, "reindex", boom)
    assert cli_main(vault_path, "reindex") == 1
    assert "cannot write the index" in capsys.readouterr().err


def test_uc_cli_version_and_env_root(monkeypatch, capsys, tmp_path):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0 and "kb-scout" in capsys.readouterr().out
    monkeypatch.setenv("KB_ROOT", str(tmp_path))
    args = type("A", (), {"root": None, "index": None, "token_file": None})()
    assert cli.build_kb(args).root == tmp_path.resolve()
