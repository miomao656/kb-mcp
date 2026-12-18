"""Optional performance work: read pool, deferred snippets and buffered query logging."""
import json

from kb_scout import KB, core


def _doc(ident, body="common text"):
    return f"---\nid: {ident}\ntitle: {ident}\n---\n\n{body}\n"


def test_read_connections_are_reused_and_invalidated_on_reindex(tmp_path):
    root = tmp_path / "kb"
    root.mkdir()
    (root / "a.md").write_text(_doc("a"))
    kb = KB(root)
    kb.reindex()
    first = kb._connect(kb.index_path)
    raw = first._conn
    first.close()
    second = kb._connect(kb.index_path)
    assert second._conn is raw
    second.close()
    kb.reindex(force=True)
    third = kb._connect(kb.index_path)
    try:
        assert third._conn is not raw
    finally:
        third.close()


def test_search_computes_snippets_only_for_returned_window(tmp_path, monkeypatch):
    root = tmp_path / "kb"
    root.mkdir()
    for i in range(5):
        (root / f"d{i}.md").write_text(_doc(f"d{i}", "common searchable body text"))
    kb = KB(root)
    kb.reindex()
    calls = []
    original = kb._snippets

    def recording(ids, match_expr):
        calls.append((list(ids), match_expr))
        return original(ids, match_expr)

    monkeypatch.setattr(kb, "_snippets", recording)
    out = kb.search("common", limit=2, log=False)
    assert len(out["hits"]) == 2
    assert len(calls) == 1 and len(calls[0][0]) == 2
    assert all(hit["snippet"] for hit in out["hits"])
    zero = kb.search("common", limit=0, log=False)
    assert zero["returned"] == 0 and len(calls) == 1


def test_buffered_query_log_flushes_batch_and_timer(tmp_path, monkeypatch):
    root = tmp_path / "kb"
    root.mkdir()
    timers = []

    class FakeTimer:
        def __init__(self, interval, callback):
            self.interval = interval
            self.callback = callback
            self.daemon = False
            self.cancelled = False
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

    monkeypatch.setattr(core.threading, "Timer", FakeTimer)
    kb = KB(root, query_log_buffer=True)
    kb.search("one", log=True)
    kb.search("two", log=True)
    assert len(timers) == 1 and len(kb._pending_queries) == 2
    log = kb.meta / "queries.jsonl"
    assert not log.exists()
    timers[0].callback()
    records = [json.loads(line) for line in log.read_text().splitlines()]
    assert [r["q"] for r in records] == ["one", "two"]
    assert kb._pending_queries == []
    # A later flush with no pending records is harmless.
    kb.flush_queries()


def test_buffered_query_log_auto_flush_at_batch_limit(tmp_path, monkeypatch):
    root = tmp_path / "kb"
    root.mkdir()
    timers = []

    class FakeTimer:
        def __init__(self, interval, callback):
            self.daemon = False
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            pass

    monkeypatch.setattr(core.threading, "Timer", FakeTimer)
    kb = KB(root, query_log_buffer=True)
    for _ in range(100):
        kb.search("batch", log=True)
    log = kb.meta / "queries.jsonl"
    assert len(log.read_text().splitlines()) == 100
    assert kb._pending_queries == []
