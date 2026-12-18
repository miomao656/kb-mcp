"""Failure-mode coverage: I/O errors, corrupt indexes, malformed protocol input.

These are the "what does it do when the disk lies / the client misbehaves" cases; the
behavioural contract is that the server degrades (empty result, 400/413, None reply)
instead of crashing the transport.
"""
import pathlib
import socket
import threading
from http.server import ThreadingHTTPServer

import kb_scout.cli as cli
import kb_scout.http as http_mod
import kb_scout.stdio as stdio_mod
from kb_scout import KB

DOC = "---\nid: %s\ntitle: %s\nupdated: %s\n---\n\n%s"


def vault(tmp_path: pathlib.Path) -> KB:
    kb = KB(tmp_path)
    (tmp_path / "a.md").write_text(DOC % ("official", "Official", "2026-01-01", "needle body"))
    (tmp_path / "b.md").write_text("---\nid: renamed\ntitle: R\n---\n\nother body")
    return kb


def test_uc_show_scans_past_unreadable_files(tmp_path, monkeypatch):
    kb = vault(tmp_path)
    original = pathlib.Path.read_text

    def flaky(self, *a, **k):
        if self.name == "a.md":
            raise OSError("unreadable")
        return original(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", flaky)
    assert kb.show("renamed")["id"] == "renamed"


def test_uc_pruned_and_gaps_report_unreadable_logs(tmp_path, monkeypatch):
    kb = KB(tmp_path)
    kb.meta.mkdir(parents=True, exist_ok=True)
    (kb.meta / "pruned.jsonl").write_text('{"id":"x"}')
    (kb.meta / "queries.jsonl").write_text('{"q":"x","n":0}')
    original = pathlib.Path.read_text

    def flaky(self, *a, **k):
        if self.name in ("pruned.jsonl", "queries.jsonl"):
            raise OSError("gone")
        return original(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", flaky)
    assert kb.pruned() == []
    assert kb.gaps()["misses"] == []


def test_uc_search_degrades_on_corrupt_index(tmp_path, monkeypatch):
    kb = KB(tmp_path)
    (tmp_path / "a.md").write_text(DOC % ("a", "A", "2026-01-01", "needle"))
    kb.meta.mkdir(parents=True, exist_ok=True)
    kb.index_path.write_bytes(b"not sqlite")
    monkeypatch.setattr(kb, "_maybe_reindex", lambda: None)
    assert kb.search("needle")["hits"] == []


def test_uc_search_ignores_unparseable_updated_date(tmp_path):
    kb = KB(tmp_path)
    (tmp_path / "a.md").write_text(DOC % ("a", "A", "someday", "needle"))
    hits = kb.search("needle")["hits"]
    assert hits and hits[0]["id"] == "a"


def serve(kb):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), http_mod.make_handler(kb, None))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


def _raw_chunked(port, chunks: bytes) -> bytes:
    head = (b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nTransfer-Encoding: chunked\r\n"
            b"Content-Type: application/json\r\nConnection: close\r\n\r\n")
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall(head + chunks)
        return sock.recv(65536)


def test_uc_http_chunked_garbage_is_a_bad_request(tmp_path):
    kb = vault(tmp_path)
    httpd, port = serve(kb)
    try:
        data = _raw_chunked(port, b"zz\r\n")
        assert b"400" in data.split(b"\r\n")[0]
    finally:
        httpd.shutdown()


def test_uc_http_chunked_oversized_is_413(tmp_path, monkeypatch):
    monkeypatch.setattr(http_mod, "MAX_BODY", 5)
    kb = vault(tmp_path)
    httpd, port = serve(kb)
    try:
        data = _raw_chunked(port, b"10\r\n0123456789\r\n0\r\n\r\n")
        assert b"413" in data.split(b"\r\n")[0]
    finally:
        httpd.shutdown()


def test_uc_http_empty_message_is_accepted(tmp_path):
    kb = vault(tmp_path)
    httpd, port = serve(kb)
    try:
        req = (b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
               b"Content-Length: 2\r\nConnection: close\r\n\r\n{}")
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.sendall(req)
            data = sock.recv(65536)
        assert b"202" in data.split(b"\r\n")[0]
    finally:
        httpd.shutdown()


def test_uc_http_serve_prints_banner(tmp_path, capsys, monkeypatch):
    class FakeServer:
        server_address = ("127.0.0.1", 0)

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            pass

    monkeypatch.setattr(http_mod, "ThreadingHTTPServer", lambda *a, **k: FakeServer())
    http_mod.serve(KB(tmp_path), port=0)
    assert "kb-scout listening" in capsys.readouterr().out


def test_uc_stdio_ignores_messages_without_method(vault):
    assert stdio_mod.handle(vault, {}, None) is None


def test_uc_cli_run_unknown_command_returns_2(vault):
    args = type("A", (), {"cmd": "bogus"})()
    assert cli._run(vault, args) == 2


def test_uc_http_chunked_empty_body_is_ignored(tmp_path):
    kb = vault(tmp_path)
    httpd, port = serve(kb)
    try:
        data = _raw_chunked(port, b"0\r\n\r\n")
        assert b"202" in data.split(b"\r\n")[0]   # empty message: accepted, no reply
    finally:
        httpd.shutdown()
