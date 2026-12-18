"""Regressions and edge cases found in the code review (path safety, CRLF, protocol, auth)."""
import io
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from kb_scout import KB
from kb_scout.frontmatter import parse
from kb_scout.http import make_handler
from kb_scout.stdio import serve
from kb_scout.tools import LIST_CAP, dispatch

GOOD = "---\nid: ok\ntitle: Ok\ntags: [a]\n---\n\nbody"


def _vault(tmp_path):
    root = tmp_path / "kb"
    (root / "ops").mkdir(parents=True)
    (root / "ops" / "one.md").write_text("---\nid: one\ntitle: One\ntags: [net]\n---\n\nbody one")
    return KB(root)


# ---------------------------------------------------------------- path safety
def test_put_rejects_path_traversal(tmp_path):
    kb = _vault(tmp_path)
    kb.meta.mkdir(exist_ok=True)
    kb.token_file.write_text("t")
    res = kb.put("---\nid: ../../escape\ntitle: x\n---\n\nbody", token="t")
    assert res["ok"] is False and "id must match" in res["error"]
    assert not (tmp_path / "escape.md").exists()


def test_put_rejects_slash_in_id(tmp_path):
    kb = _vault(tmp_path)
    kb.meta.mkdir(exist_ok=True)
    kb.token_file.write_text("t")
    assert kb.put("---\nid: a/b\ntitle: x\n---\n\nb", token="t")["ok"] is False


# ---------------------------------------------------------------- frontmatter
def test_crlf_frontmatter(tmp_path):
    fm, body = parse("---\r\nid: crlf\r\ntitle: CRLF\r\n---\r\n\r\nbody")
    assert fm["id"] == "crlf" and fm["title"] == "CRLF"


# ---------------------------------------------------------------- store
def test_missing_root_is_empty(tmp_path):
    kb = KB(tmp_path / "nope")
    assert kb.load() == [] and kb.search("x")["hits"] == [] and kb.list() == []


def test_show_by_relative_path(tmp_path):
    kb = _vault(tmp_path)
    assert kb.show("ops/one.md")["id"] == "one"


def test_empty_query_returns_nothing(tmp_path):
    kb = _vault(tmp_path)
    assert kb.search("   ") == {"query": "   ", "hits": [], "n": 0, "returned": 0,
                                "offset": 0, "next_offset": None, "relaxed": False}
    assert kb.search("x", limit=0)["hits"] == []


def test_doctor_flags_duplicate_and_unsafe_ids(tmp_path):
    kb = _vault(tmp_path)
    (kb.root / "dup.md").write_text("---\nid: one\ntitle: Dup\n---\n\nb")
    (kb.root / "bad.md").write_text("---\nid: bad id\ntitle: Bad\n---\n\nb")
    problems = kb.doctor()
    assert any("duplicate id" in p for p in problems)
    assert any("unsafe id" in p for p in problems)


def test_stats_built_after_reindex(tmp_path):
    kb = _vault(tmp_path)
    assert kb.stats()["index_exists"] is False
    kb.reindex()
    st = kb.stats()
    assert st["index_exists"] is True and st["built"]


def test_gaps_frequent(tmp_path):
    kb = _vault(tmp_path)
    kb.search("one")
    kb.search("one")
    gaps = kb.gaps(days=1)
    assert (2, "one") in gaps["frequent"]


# ---------------------------------------------------------------- tools
def test_unknown_tool_raises(tmp_path):
    import pytest

    with pytest.raises(ValueError):
        dispatch(_vault(tmp_path), "nope", {})


def test_list_cap(tmp_path):
    kb = _vault(tmp_path)
    for i in range(3):
        (kb.root / f"x{i}.md").write_text(f"---\nid: x{i}\ntitle: X{i}\n---\n\nb")
    out = json.loads(dispatch(kb, "kb_list", {"limit": 2}))
    assert len(out["docs"]) == 2 and out["total"] == 4 and LIST_CAP >= 500


# ---------------------------------------------------------------- stdio
def _stdio(kb, messages):
    stdin, stdout = io.StringIO("\n".join(json.dumps(m) for m in messages) + "\n"), io.StringIO()
    serve(kb, stdin=stdin, stdout=stdout)
    return [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]


def test_stdio_notification_has_no_response(tmp_path):
    out = _stdio(_vault(tmp_path), [
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
    ])
    assert len(out) == 1 and out[0]["id"] == 1


def test_stdio_batch(tmp_path):
    out = _stdio(_vault(tmp_path), [
        [{"jsonrpc": "2.0", "id": 1, "method": "ping"},
         {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}],
    ])
    assert len(out[0]) == 2


def test_stdio_unknown_tool_is_error(tmp_path):
    out = _stdio(_vault(tmp_path), [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": "nope", "arguments": {}}},
    ])
    assert out[0]["result"]["isError"] is True


# ---------------------------------------------------------------- http
def _serve_http(kb, token=None):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(kb, token))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def test_http_notification_is_202(tmp_path):
    kb = _vault(tmp_path)
    httpd, base = _serve_http(kb)
    try:
        req = urllib.request.Request(base + "/mcp", method="POST",
                                     data=json.dumps({"jsonrpc": "2.0",
                                                      "method": "notifications/initialized"}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 202 and r.read() == b""
    finally:
        httpd.shutdown()


def test_http_put_requires_token(tmp_path):
    kb = _vault(tmp_path)
    kb.meta.mkdir(exist_ok=True)
    kb.token_file.write_text("secret")
    httpd, base = _serve_http(kb, token="secret")
    try:
        try:
            urllib.request.urlopen(
                urllib.request.Request(base + "/put", method="POST",
                                       data=json.dumps({"text": GOOD}).encode(),
                                       headers={"Content-Type": "application/json"}), timeout=5)
            raise AssertionError("expected 403 without a token")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
        res = json.load(urllib.request.urlopen(
            urllib.request.Request(base + "/put", method="POST",
                                   data=json.dumps({"text": GOOD}).encode(),
                                   headers={"Content-Type": "application/json", "X-KB-Token": "secret"}),
            timeout=5))
        assert res["ok"] is True and (kb.root / "ok.md").exists()
    finally:
        httpd.shutdown()


def test_http_get_mcp_is_405(tmp_path):
    httpd, base = _serve_http(_vault(tmp_path))
    try:
        try:
            urllib.request.urlopen(base + "/mcp", timeout=5)
            raise AssertionError("expected 405")
        except urllib.error.HTTPError as exc:
            assert exc.code == 405
    finally:
        httpd.shutdown()


def test_http_bad_query_is_400_or_ok(tmp_path):
    httpd, base = _serve_http(_vault(tmp_path))
    try:
        req = urllib.request.Request(base + "/mcp", method="POST", data=b"not json",
                                     headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=5)
            raise AssertionError("expected 400")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
    finally:
        httpd.shutdown()


def test_http_search_tags_csv(tmp_path):
    kb = _vault(tmp_path)
    httpd, base = _serve_http(kb)
    try:
        res = json.load(urllib.request.urlopen(base + "/search?q=one&tags=net,other", timeout=5))
        assert res["hits"][0]["id"] == "one"
    finally:
        httpd.shutdown()


# ---------------------------------------------------------------- cli
def test_cli_put_exit_codes(tmp_path, monkeypatch):
    from kb_scout import cli

    kb = _vault(tmp_path)
    kb.meta.mkdir(exist_ok=True)
    kb.token_file.write_text("t")
    monkeypatch.setenv("KB_ROOT", str(kb.root))
    monkeypatch.setenv("KB_TOKEN", "wrong")
    src = tmp_path / "doc.md"
    src.write_text(GOOD)
    assert cli.main(["put", str(src)]) == 1
    monkeypatch.setenv("KB_TOKEN", "t")
    assert cli.main(["put", str(src)]) == 0
    assert cli.main(["show", "nope"]) == 1


# ---------------------------------------------------------------- concurrency
def test_concurrent_search_during_reindex(tmp_path):
    kb = _vault(tmp_path)
    errors = []

    def worker():
        try:
            for _ in range(20):
                kb.search("one")
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    kb.reindex()
    for t in threads:
        t.join()
    assert not errors


# ---------------------------------------------------------------- frontmatter id != filename
def test_lookup_by_frontmatter_id(tmp_path):
    kb = _vault(tmp_path)
    (kb.root / "ops" / "weird-name.md").write_text("---\nid: gateway\ntitle: GW\n---\n\nbody gw")
    assert kb.show("gateway")["title"] == "GW"
    kb.meta.mkdir(exist_ok=True)
    kb.token_file.write_text("t")
    res = kb.put("---\nid: gateway\ntitle: GW2\n---\n\nupdated", token="t")
    assert res["ok"] and res["path"] == "ops/weird-name.md"


# ---------------------------------------------------------------- diacritics
def test_diacritics_fold(tmp_path):
    kb = _vault(tmp_path)
    (kb.root / "cafe.md").write_text("---\nid: cafe\ntitle: Caf\u00e9 notes\n---\n\nThe caf\u00e9 is open.")
    kb.reindex()
    assert kb.search("cafe")["hits"][0]["id"] == "cafe"
    assert kb.search("caf\u00e9")["hits"][0]["id"] == "cafe"


# ---------------------------------------------------------------- chunked HTTP body
def test_http_chunked_mcp_request(tmp_path):
    import socket

    kb = _vault(tmp_path)
    httpd, base = _serve_http(kb)
    host, port = "127.0.0.1", httpd.server_address[1]
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
    try:
        with socket.create_connection((host, port), timeout=5) as sock:
            req = (f"POST /mcp HTTP/1.0\r\nHost: {host}\r\nTransfer-Encoding: chunked\r\n"
                   f"Content-Type: application/json\r\n\r\n").encode()
            sock.sendall(req + f"{len(payload):x}\r\n".encode() + payload + b"\r\n0\r\n\r\n")
            raw = b""
            while True:
                part = sock.recv(65536)
                if not part:
                    break
                raw += part
        assert b'"tools"' in raw
    finally:
        httpd.shutdown()
