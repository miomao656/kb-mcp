"""Incremental index updates avoid full document loads on edits, puts and deletes."""
from kb_scout import KB


def _doc(ident, title="Doc", body="body"):
    return f"---\nid: {ident}\ntitle: {title}\ntags: [net]\n---\n\n{body}\n"


def _root(tmp_path):
    root = tmp_path / "kb"
    (root / "ops").mkdir(parents=True)
    (root / "ops" / "a.md").write_text(_doc("a", body="original alpha"))
    (root / "ops" / "b.md").write_text(_doc("b", body="original beta"))
    kb = KB(root)
    kb.reindex()
    return kb


def test_incremental_edit_add_put_delete_without_load(tmp_path, monkeypatch):
    kb = _root(tmp_path)

    def no_load():
        raise AssertionError("incremental reindex must not load every document")

    monkeypatch.setattr(kb, "load", no_load)
    (kb.root / "ops" / "a.md").write_text(_doc("a", title="Changed", body="updated alpha marker"))
    assert kb.reindex(force=False) is True
    assert [h["id"] for h in kb.search("marker", log=False)["hits"]] == ["a"]
    assert [d["title"] for d in kb.list() if d["id"] == "a"] == ["Changed"]

    (kb.root / "_meta").mkdir(exist_ok=True)
    (kb.meta / "token").write_text("tok")
    made = kb.put(_doc("c", body="created gamma"), token="tok", path="ops/c.md")
    assert made["ok"] and made["created"]
    assert [h["id"] for h in kb.search("gamma", log=False)["hits"]] == ["c"]
    deleted = kb.delete("b", token="tok")
    assert deleted["ok"] and kb.show("b") is None
    assert [d["id"] for d in kb.list()] == ["a", "c"]

    (kb.root / "ops" / "a.md").unlink()
    assert kb.reindex(force=False) is True
    assert kb.show("a") is None
    assert [d["id"] for d in kb.list()] == ["c"]


def test_reindex_full_still_works_and_updates_docstat(tmp_path):
    kb = _root(tmp_path)
    (kb.root / "ops" / "new.md").write_text(_doc("new", body="new body"))
    assert kb.reindex(force=False) is True
    assert kb.reindex(force=False) is False
    assert kb.show("new")["id"] == "new"
    # force=True remains an explicit full rebuild.
    assert kb.reindex(force=True) is True
    assert kb.search("new", log=False)["hits"]
