"""Index-backed read paths, caches, overview endpoint and HTTP delivery improvements."""
import gzip
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from kb_scout import KB
from kb_scout.core import INDEX_VERSION
from kb_scout.http import make_handler


def _serve(kb):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(kb))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _doc(ident, title="Doc", tags="[net]", hosts="[lab]", body="body"):
    return f"---\nid: {ident}\ntitle: {title}\ntags: {tags}\nhosts: {hosts}\n---\n\n{body}\n"


def test_index_serves_list_stats_count_and_show_without_loading(tmp_path, monkeypatch):
    root = tmp_path / "kb"
    (root / "ops").mkdir(parents=True)
    (root / "ops" / "renamed-file.md").write_text(_doc("semantic-id", "Semantic", "[ops, net]"))
    (root / "other.md").write_text(_doc("other", "Other", "[ops]"))
    kb = KB(root)
    kb.reindex()

    def no_load():
        raise AssertionError("index-backed path must not call load()")

    monkeypatch.setattr(kb, "load", no_load)
    assert [d["id"] for d in kb.list()] == ["semantic-id", "other"]
    assert [d["id"] for d in kb.list(tag="ops")] == ["semantic-id", "other"]
    assert [d["id"] for d in kb.list(domain="ops")] == ["semantic-id"]
    assert kb.count() == 2
    stats = kb.stats()
    assert stats["docs"] == 2 and stats["bytes"] > 0
    assert "ops" in stats["domains"] and "net" in stats["tags"]
    with monkeypatch.context() as m:
        def no_iter():
            raise AssertionError("indexed id lookup must not walk the tree")
        m.setattr(kb, "_iter_paths", no_iter)
        assert kb.show("semantic-id")["path"] == "ops/renamed-file.md"


def test_doctor_cache_invalidates_on_document_change(tmp_path, monkeypatch):
    root = tmp_path / "kb"
    root.mkdir()
    p = root / "a.md"
    p.write_text(_doc("a", body="api_key: 'abcdefghijklmnopqrstuvwx'"))
    kb = KB(root)
    original = kb.load
    calls = []

    def counting_load():
        calls.append(1)
        return original()

    monkeypatch.setattr(kb, "load", counting_load)
    first = kb.doctor()
    assert first and len(calls) == 1
    assert kb.doctor() == first and len(calls) == 1
    p.write_text(_doc("a", body="clean"))
    assert kb.doctor() == [] and len(calls) == 2


def test_gaps_and_pruned_caches_refresh_when_logs_change(tmp_path):
    root = tmp_path / "kb"
    root.mkdir()
    kb = KB(root)
    assert kb.gaps()["misses"] == [] and kb.pruned() == []
    kb.meta.mkdir(exist_ok=True)
    (kb.meta / "queries.jsonl").write_text(json.dumps(
        {"q": "missing", "n": 0, "ts": "2099-01-01T00:00:00+0000"}) + "\n")
    assert kb.gaps()["misses"] == [(1, "missing")]
    assert kb.gaps()["misses"] == [(1, "missing")]
    (kb.meta / "pruned.jsonl").write_text(json.dumps({"id": "a"}) + "\n")
    assert kb.pruned() == [{"id": "a"}]
    assert kb.pruned() == [{"id": "a"}]
    (kb.meta / "pruned.jsonl").write_text(
        (kb.meta / "pruned.jsonl").read_text() + json.dumps({"id": "b"}) + "\n")
    assert [r["id"] for r in kb.pruned()] == ["b", "a"]


def test_overview_endpoint_gzip_and_static_etag(vault):
    httpd, base = _serve(vault)
    try:
        with urllib.request.urlopen(base + "/overview", timeout=5) as r:
            body = json.loads(r.read())
        assert set(body) == {"stats", "health", "docs", "gaps", "doctor", "pruned"}
        assert body["health"]["docs"] == body["stats"]["docs"] == 3
        assert body["health"]["version"] and len(body["docs"]) == 3

        req = urllib.request.Request(base + "/", headers={"Accept-Encoding": "gzip"})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.headers.get("Content-Encoding") == "gzip"
            compressed = r.read()
        assert b"kb-scout" in gzip.decompress(compressed)

        with urllib.request.urlopen(base + "/", timeout=5) as r:
            etag = r.headers["ETag"]
            assert r.headers["Cache-Control"] == "no-cache"
            r.read()
        req = urllib.request.Request(base + "/", headers={"If-None-Match": etag})
        try:
            urllib.request.urlopen(req, timeout=5)
            raise AssertionError("expected 304")
        except urllib.error.HTTPError as exc:
            assert exc.code == 304
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_health_uses_count(vault, monkeypatch):
    httpd, base = _serve(vault)
    try:
        def no_list(*a, **k):
            raise AssertionError("health must not list documents")
        monkeypatch.setattr(vault, "list", no_list)
        with urllib.request.urlopen(base + "/health", timeout=5) as r:
            assert json.loads(r.read())["docs"] == 3
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_index_recovery_branches_and_bad_metadata(tmp_path, monkeypatch):
    import sqlite3
    import time

    root = tmp_path / "kb"
    root.mkdir()
    (root / "a.md").write_text(_doc("semantic-id"))
    kb = KB(root)
    assert kb._index_usable() is False
    kb.reindex()
    kb._check_at = time.time()

    class BrokenDB:
        def execute(self, sql, params=()):
            if "k='schema'" in sql:
                class Row:
                    def __init__(self, value):
                        self.value = value
                    def __getitem__(self, index):
                        return self.value

                class Result:
                    def __init__(self):
                        self.value = INDEX_VERSION
                    def fetchone(self):
                        return Row(self.value)

                return Result()
            raise sqlite3.Error("simulated failure")
        def close(self):
            pass

    monkeypatch.setattr(kb, "_connect", lambda path, readonly=True: BrokenDB())
    kb._built = ""
    assert kb.list()[0]["id"] == "semantic-id"
    assert kb.count() == 1
    assert kb.stats()["docs"] == 1
    assert kb.show("semantic-id")["id"] == "semantic-id"

    monkeypatch.undo()
    def broken_connect(*a, **k):
        raise sqlite3.Error("no db")
    monkeypatch.setattr(kb, "_connect", broken_connect)
    assert kb._index_usable() is False
    monkeypatch.undo()
    db = sqlite3.connect(kb.index_path)
    try:
        db.execute("UPDATE docmeta SET tags_json='not-json'")
        db.commit()
    finally:
        db.close()
    assert kb.list()[0]["tags"] == []
    assert kb.stats()["docs"] == 1
    db = sqlite3.connect(kb.index_path)
    try:
        db.execute("DELETE FROM meta WHERE k='schema'")
        db.commit()
    finally:
        db.close()
    kb._built = ""
    assert kb.stats()["built"]


def test_indexed_path_missing_file_falls_back(tmp_path):
    root = tmp_path / "kb"
    root.mkdir()
    p = root / "a.md"
    p.write_text(_doc("semantic-id"))
    kb = KB(root)
    kb.reindex()
    p.unlink()
    assert kb.show("semantic-id") is None
