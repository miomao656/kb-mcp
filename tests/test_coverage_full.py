"""Targeted edge coverage for defensive branches and optional platform/features."""
import argparse
import pathlib
import sqlite3
import time

from kb_scout import KB, cli, core
from kb_scout import stdio as stdio_mod
from kb_scout.frontmatter import parse
from kb_scout.protocol import discover_result


def _doc(ident, title="Doc", body="body"):
    return f"---\nid: {ident}\ntitle: {title}\ntags: [net]\n---\n\n{body}\n"


def _kb(tmp_path):
    root = tmp_path / "kb"
    root.mkdir(parents=True, exist_ok=True)
    (root / "a.md").write_text(_doc("a"))
    (root / "b.md").write_text(_doc("b"))
    kb = KB(root)
    kb.reindex()
    kb._check_at = time.time()
    return kb


def test_cli_explicit_query_log_buffer_flag(tmp_path, monkeypatch):
    monkeypatch.delenv("KB_QUERY_LOG_BUFFER", raising=False)
    args = argparse.Namespace(root=str(tmp_path), index=None, token_file=None,
                              reindex_interval=None, query_log_buffer=True)
    assert cli.build_kb(args).query_log_buffer is True


def test_frontmatter_line_without_colon_is_ignored():
    data, body = parse("---\nfoo: bar\nplain line\n---\nbody")
    assert data == {"foo": "bar"} and body == "body"


def test_discover_without_instructions():
    result = discover_result({"name": "kb-scout"})
    assert "instructions" not in result


def test_stdio_tool_result_without_structured_content(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    monkeypatch.setattr(stdio_mod, "execute", lambda *a, **k: ("plain", None, False))
    response = stdio_mod.handle(
        kb, {"id": 1, "method": "tools/call",
             "params": {"name": "kb_stats", "arguments": {}}}, None)
    assert response["result"] == {"content": [{"type": "text", "text": "plain"}],
                                  "isError": False}


def test_pooled_connection_context_getattr_and_double_close(tmp_path):
    kb = _kb(tmp_path)
    with kb._connect(kb.index_path) as db:
        assert db.execute("SELECT 1").fetchone()[0] == 1
        assert db.total_changes >= 0
        db.close()
        db.close()
    raw = kb._connect(kb.index_path, readonly=False)
    try:
        assert raw.execute("SELECT 1").fetchone()[0] == 1
    finally:
        raw.close()


def test_pool_nonmatching_key_and_eviction(tmp_path):
    kb = _kb(tmp_path)
    first = kb._connect(kb.index_path)
    first.close()
    kb._read_generation += 1  # make the idle entry non-matching
    second = kb._connect(kb.index_path)
    second.close()
    kb._bump_read_generation()
    entries = [kb._connect(kb.index_path) for _ in range(9)]
    for entry in entries:
        entry.close()
    assert len(kb._db_pool) == 8
    kb._bump_read_generation()


def test_snippets_without_ids_and_corrupt_index_list_count(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    assert kb._snippets([], "x") == {}
    kb.index_path.write_bytes(b"not sqlite")
    kb._bump_read_generation()
    monkeypatch.setattr(kb, "_maybe_reindex", lambda: None)
    assert kb.list()
    assert kb.count() == 2


def test_log_query_serialization_error_is_swallowed(tmp_path):
    kb = _kb(tmp_path)
    kb._log_query("q", {"n": object(), "hits": []})


def test_full_rebuild_stat_failure_is_tolerated(tmp_path, monkeypatch):
    kb = KB(tmp_path / "kb")
    fake = {"id": "ghost", "title": "Ghost", "updated": "", "tags": [], "keywords": [],
            "hosts": [], "domain": "", "path": "ghost.md", "size": 1, "body": "ghost"}
    monkeypatch.setattr(kb, "load", lambda: [fake])
    assert kb.reindex(force=True) is True


def test_incremental_stat_error_is_removed(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    original = pathlib.Path.stat

    def flaky(self, *a, **k):
        if self.name == "b.md":
            raise OSError("vanished")
        return original(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "stat", flaky)
    assert isinstance(kb._try_incremental("x"), str)


def test_incremental_connect_and_docstat_errors(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    monkeypatch.setattr(kb, "_index_usable", lambda: True)
    original = sqlite3.connect
    monkeypatch.setattr(core.sqlite3, "connect", lambda *a, **k: (_ for _ in ()).throw(
        sqlite3.Error("no db")))
    assert kb._try_incremental("x") is None
    monkeypatch.setattr(core.sqlite3, "connect", original)

    class BadDB:
        def execute(self, *a, **k):
            raise sqlite3.Error("bad query")

        def close(self):
            pass

    monkeypatch.setattr(core.sqlite3, "connect", lambda *a, **k: BadDB())
    assert kb._try_incremental("x") is None


def test_incremental_duplicate_old_ids_and_changed_duplicate_ids(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    db = sqlite3.connect(kb.index_path)
    try:
        db.execute("UPDATE docstat SET id='same'")
        db.commit()
    finally:
        db.close()
    assert kb._try_incremental("x") is None
    kb2 = _kb(tmp_path / "second")
    (kb2.root / "b.md").write_text(_doc("a", body="now duplicate id and longer body"))
    assert kb2._try_incremental("x") is None


def test_incremental_read_error_returns_none(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    (kb.root / "c.md").write_text(_doc("c"))
    original = pathlib.Path.read_text

    def flaky(self, *a, **k):
        if self.name == "c.md":
            raise OSError("unreadable")
        return original(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", flaky)
    assert kb._try_incremental("x") is None


def test_incremental_transaction_rollback_on_commit_error(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    (kb.root / "c.md").write_text(_doc("c", body="new document"))
    real = sqlite3.connect(kb.index_path)

    class CommitFail:
        def execute(self, *a, **k):
            return real.execute(*a, **k)

        def commit(self):
            raise sqlite3.Error("commit failed")

        def rollback(self):
            return real.rollback()

        def close(self):
            return real.close()

    monkeypatch.setattr(kb, "_index_usable", lambda: True)
    monkeypatch.setattr(core.sqlite3, "connect", lambda *a, **k: CommitFail())
    assert kb._try_incremental("x") is None


def test_doctor_key_corrupt_missing_sig_and_query_error(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    kb.index_path.write_bytes(b"junk")
    monkeypatch.setattr(kb, "_maybe_reindex", lambda: None)
    assert kb._doctor_key()[0] == "files"
    kb2 = _kb(tmp_path / "second")
    db = sqlite3.connect(kb2.index_path)
    try:
        db.execute("DELETE FROM meta WHERE k='sig'")
        db.commit()
    finally:
        db.close()
    monkeypatch.setattr(kb2, "_maybe_reindex", lambda: None)
    assert kb2._doctor_key()[0] == "files"
    kb3 = _kb(tmp_path / "third")
    monkeypatch.setattr(kb3, "_maybe_reindex", lambda: None)
    monkeypatch.setattr(kb3, "_index_usable", lambda: True)

    class BadDB:
        def execute(self, *a, **k):
            raise sqlite3.Error("bad")

        def close(self):
            pass

    monkeypatch.setattr(kb3, "_connect", lambda *a, **k: BadDB())
    assert kb3._doctor_key()[0] == "files"
