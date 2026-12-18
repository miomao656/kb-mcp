"""Use-case coverage for the KB core + format + protocol helpers.

Every test here names the use case it proves (see USE-CASES.md). The suite is
deliberately behavioural: real markdown trees, real SQLite indexes, no mocks
except where the failure itself is the thing under test (I/O errors, corruption).
"""
import json
import pathlib
import sqlite3
import time

from kb_scout import KB
from kb_scout.frontmatter import as_list, parse
from kb_scout.protocol import LEGACY_PROTOCOL, PROTOCOL, SUPPORTED, empty_listing, negotiate


# --------------------------------------------------------------- fixtures
def write(root: pathlib.Path, rel: str, id: str, body: str = "hello", **fm) -> pathlib.Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = {"id": id, "title": fm.pop("title", id), "updated": fm.pop("updated", "2026-01-01")}
    fields.update(fm)
    lines = ["---"] + [f"{k}: {v}" for k, v in fields.items()] + ["---", "", body]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# --------------------------------------------------------------- documents
def test_uc_index_ignores_meta_index_and_hidden_sources(tmp_path):
    kb = KB(tmp_path)
    write(tmp_path, "ops/real.md", "real")
    write(tmp_path, "INDEX.md", "index")                # generated index, never a doc
    write(tmp_path, "_meta/notes.md", "hidden")         # index/logs live here
    write(tmp_path, "_sources/staged.md", "staged")     # staging area
    write(tmp_path, ".git/junk.md", "junk")
    assert [d["id"] for d in kb.load()] == ["real"]


def test_uc_unreadable_document_is_skipped(tmp_path, monkeypatch):
    kb = KB(tmp_path)
    write(tmp_path, "a.md", "a")
    write(tmp_path, "b.md", "b")
    original = pathlib.Path.read_text

    def flaky(self, *args, **kwargs):
        if self.name == "b.md":
            raise OSError("permission denied")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", flaky)
    assert [d["id"] for d in kb.load()] == ["a"]
    assert kb.show("b") is None


def test_uc_show_resolves_frontmatter_id_path_and_stem(tmp_path):
    kb = KB(tmp_path)
    write(tmp_path, "ops/renamed-file.md", "semantic-id")
    assert kb.show("semantic-id")["path"] == "ops/renamed-file.md"
    assert kb.show("renamed-file")["id"] == "semantic-id"
    assert kb.show("ops/renamed-file.md")["id"] == "semantic-id"
    assert kb.show("") is None
    assert kb.show("missing") is None
    assert kb.show("../outside.md") is None


def test_uc_show_handles_io_error_after_resolution(tmp_path, monkeypatch):
    kb = KB(tmp_path)
    write(tmp_path, "a.md", "a")
    original = pathlib.Path.read_text

    def flaky(self, *args, **kwargs):
        if self.name == "a.md" and not kwargs.get("_ok"):
            raise OSError("gone")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", flaky)
    assert kb.show("a") is None


def test_uc_put_validates_id_authority_and_paths(tmp_path):
    kb = KB(tmp_path)
    assert kb.put("---\nid: x\n---\n")["ok"] is False          # no token file
    (tmp_path / "_meta").mkdir(exist_ok=True)
    kb.token_file.write_text("tok")
    assert kb.put("no frontmatter", token="tok")["ok"] is False
    assert kb.put("---\nid: bad/id\n---\n", token="tok")["ok"] is False
    assert kb.put("---\nid: ok\n---\nbody", token="wrong")["ok"] is False
    res = kb.put("---\nid: ok\n---\nbody", token="tok")
    assert res["ok"] and res["path"] == "ok.md"
    # a second put updates the existing document in place
    kb.put("---\nid: ok\n---\nchanged", token="tok")
    assert (tmp_path / "ok.md").read_text().endswith("changed")


def test_uc_put_refuses_symlink_that_escapes_root(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("---\nid: escape\n---\nsecret")
    kb = KB(tmp_path / "kb")
    (tmp_path / "kb").mkdir()
    (tmp_path / "kb" / "_meta").mkdir()
    kb.token_file.write_text("tok")
    (tmp_path / "kb" / "escape.md").symlink_to(outside)
    assert kb.put("---\nid: escape\n---\nnew", token="tok")["ok"] is False


def test_uc_delete_audits_and_surfaces_errors(tmp_path, monkeypatch):
    kb = KB(tmp_path)
    (tmp_path / "_meta").mkdir(exist_ok=True)
    kb.token_file.write_text("tok")
    assert kb.delete("missing", token="tok")["code"] == 404
    assert kb.delete("a", token="")["code"] == 403
    write(tmp_path, "a.md", "a")
    assert kb.delete("a", token="tok", reason="curation")["ok"] is True
    assert not (tmp_path / "a.md").exists()
    audit = (tmp_path / "_meta" / "pruned.jsonl").read_text().strip().splitlines()
    assert json.loads(audit[-1])["reason"] == "curation"

    write(tmp_path, "b.md", "b")
    original = pathlib.Path.unlink

    def broken(self, *a, **k):
        raise OSError("read-only fs")

    monkeypatch.setattr(pathlib.Path, "unlink", broken)
    assert kb.delete("b", token="tok")["code"] == 500
    monkeypatch.setattr(pathlib.Path, "unlink", original)


def test_uc_pruned_handles_missing_and_corrupt_log(tmp_path):
    kb = KB(tmp_path)
    assert kb.pruned() == []
    kb.meta.mkdir(parents=True, exist_ok=True)
    (kb.meta / "pruned.jsonl").write_text(
        '{"id":"a","path":"a.md","reason":"x","ts":"t"}\nnot json\n{"id":"b"}\n')
    out = kb.pruned(limit=3)
    assert [r["id"] for r in out] == ["b", "a"]


def test_uc_audit_failure_does_not_break_delete(tmp_path, monkeypatch):
    kb = KB(tmp_path)
    kb.meta.mkdir(parents=True, exist_ok=True)
    kb.token_file.write_text("tok")
    write(tmp_path, "a.md", "a")

    def broken_open(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr("builtins.open", broken_open, raising=False)
    res = kb.delete("a", token="tok")
    assert res["ok"] is True


# --------------------------------------------------------------- index
def test_uc_index_signature_skips_unstattable_files(tmp_path, monkeypatch):
    kb = KB(tmp_path)
    write(tmp_path, "a.md", "a")
    write(tmp_path, "b.md", "b")
    original = pathlib.Path.stat

    def flaky(self, *a, **k):
        if self.name == "b.md":
            raise OSError("vanished")
        return original(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "stat", flaky)
    sig = kb._signature()
    assert isinstance(sig, str) and sig


def test_uc_corrupt_index_is_rebuilt_not_fatal(tmp_path):
    kb = KB(tmp_path)
    write(tmp_path, "a.md", "a")
    kb.meta.mkdir(parents=True, exist_ok=True)
    kb.index_path.write_bytes(b"this is not sqlite")
    assert kb._signature_matches("x") is False
    res = kb.search("hello")
    assert res["hits"][0]["id"] == "a"


def test_uc_reindex_failure_is_tolerated_by_search(tmp_path, monkeypatch):
    kb = KB(tmp_path)
    write(tmp_path, "a.md", "a")
    kb._check_at = 0.0

    def boom(*a, **k):
        raise sqlite3.Error("locked")

    monkeypatch.setattr(kb, "reindex", boom)
    assert kb.search("hello")["hits"] == []


def test_uc_list_filters_by_tag_and_domain(tmp_path):
    kb = KB(tmp_path)
    write(tmp_path, "ops/a.md", "a", tags="[ops]")
    write(tmp_path, "net/b.md", "b", tags="[net]")
    assert [d["id"] for d in kb.list(tag="ops")] == ["a"]
    assert [d["id"] for d in kb.list(domain="net")] == ["b"]
    assert len(kb.list()) == 2


# --------------------------------------------------------------- search
def test_uc_search_filters_apply_before_the_result_limit(tmp_path):
    kb = KB(tmp_path)
    for i in range(210):
        write(tmp_path, f"noise/{i}.md", f"noise{i}", body="shared term")
    write(tmp_path, "ops/needle.md", "needle", tags="[rare]", body="shared term")
    res = kb.search("shared", tags=["rare"])
    assert [h["id"] for h in res["hits"]] == ["needle"]
    res = kb.search("shared", domain="ops")
    assert [h["id"] for h in res["hits"]] == ["needle"]


def test_uc_search_reports_exact_count_past_the_scan_limit(tmp_path):
    kb = KB(tmp_path)
    for i in range(205):
        write(tmp_path, f"d/{i}.md", f"doc{i}", body="commonword")
    assert kb.search("commonword", limit=3)["n"] == 205


def test_uc_search_empty_query_and_zero_limit(tmp_path):
    kb = KB(tmp_path)
    write(tmp_path, "a.md", "a", body="word")
    assert kb.search("   ") == {"query": "   ", "hits": [], "n": 0, "returned": 0,
                                "offset": 0, "next_offset": None, "relaxed": False}
    assert kb.search("word", limit=0)["hits"] == []


def test_uc_search_logs_and_gaps_report(tmp_path, monkeypatch):
    kb = KB(tmp_path)
    write(tmp_path, "a.md", "a", body="alpha")
    kb.search("alpha")
    kb.search("nothingmatches")
    gaps = kb.gaps(days=30)
    assert ("nothingmatches" in [q for _, q in gaps["misses"]])
    assert any(q == "alpha" for _, q in gaps["frequent"])


def test_uc_gaps_tolerates_corrupt_and_old_records(tmp_path, monkeypatch):
    kb = KB(tmp_path)
    kb.meta.mkdir(parents=True, exist_ok=True)
    old = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() - 400 * 86400))
    (kb.meta / "queries.jsonl").write_text(
        "not json\n"
        + json.dumps({"ts": old, "q": "too old", "n": 0}) + "\n"
        + json.dumps({"ts": "garbage", "q": "  ", "n": 0}) + "\n"
        + json.dumps({"ts": "garbage", "q": "bad ts", "n": 0}) + "\n")
    gaps = kb.gaps(days=7)
    assert "too old" not in [q for _, q in gaps["frequent"]]
    assert "bad ts" in [q for _, q in gaps["misses"]]


def test_uc_query_log_rotates_and_survives_io_errors(tmp_path, monkeypatch):
    kb = KB(tmp_path)
    kb.meta.mkdir(parents=True, exist_ok=True)
    log = kb.meta / "queries.jsonl"
    log.write_text("x" * 64)
    kb._rotate(log, limit=10)
    assert (kb.meta / "queries.jsonl.1").exists()

    def broken_open(*a, **k):
        raise OSError("read-only")

    monkeypatch.setattr("builtins.open", broken_open, raising=False)
    kb._log_query("q", {"n": 0, "hits": []})       # must not raise


def test_uc_stats_reads_build_time_from_index(tmp_path):
    kb = KB(tmp_path)
    write(tmp_path, "a.md", "a")
    kb.reindex()
    fresh = KB(tmp_path)                          # _built empty, index exists
    stats = fresh.stats()
    assert stats["docs"] == 1 and stats["index_exists"] and stats["built"]
    assert stats["domains"] == [] and stats["bytes"] > 0


def test_uc_stats_tolerates_corrupt_index(tmp_path):
    kb = KB(tmp_path)
    write(tmp_path, "a.md", "a")
    kb.meta.mkdir(parents=True, exist_ok=True)
    kb.index_path.write_bytes(b"junk")
    assert kb.stats()["docs"] == 1


# --------------------------------------------------------------- doctor
def test_uc_doctor_reports_unsafe_ids_duplicates_and_secrets(tmp_path):
    kb = KB(tmp_path)
    write(tmp_path, "a.md", "dup")
    write(tmp_path, "b.md", "dup")
    write(tmp_path, "c.md", "bad/id")
    write(tmp_path, "d.md", "leak", body="api_key: 'abcdefghijklmnopqrstuvwx'")
    problems = kb.doctor()
    text = "\n".join(problems)
    assert "duplicate id" in text and "unsafe id" in text and "possible secret" in text


def test_uc_doctor_clean_vault_is_silent(tmp_path):
    kb = KB(tmp_path)
    write(tmp_path, "a.md", "a", body="nothing sensitive")
    assert kb.doctor() == []


# --------------------------------------------------------------- frontmatter
def test_uc_frontmatter_subset_parsing():
    assert parse("no frontmatter here") == ({}, "no frontmatter here")
    crlf = "---\r\nid: x\r\ntags:\r\n- one\r\n- two\r\n---\r\nbody"
    fm, body = parse(crlf)
    assert fm["id"] == "x" and fm["tags"] == ["one", "two"] and body == "body"
    fm, _ = parse('---\nid: y\ntags: [a, "b", c]\n---\n')
    assert fm["tags"] == ["a", "b", "c"]
    assert as_list(None) == [] and as_list("") == [] and as_list("s") == ["s"]
    assert as_list(["a", " ", "b"]) == ["a", "b"]


def test_uc_empty_frontmatter_lines_are_ignored():
    fm, body = parse("---\n\nid: z\n\n---\nrest")
    assert fm["id"] == "z" and body == "rest"


# --------------------------------------------------------------- protocol
def test_uc_protocol_negotiation_and_empty_listings():
    assert negotiate("2024-11-05") == "2024-11-05"
    assert negotiate("1999-01-01") == LEGACY_PROTOCOL
    assert negotiate(None) == LEGACY_PROTOCOL
    assert set(SUPPORTED) and PROTOCOL in SUPPORTED
    for method, key in (("resources/list", "resources"),
                        ("resources/templates/list", "resourceTemplates"),
                        ("prompts/list", "prompts")):
        assert empty_listing(method) == {key: []}
