import json

from kb_scout import KB


def test_search_ranks_title_above_body(vault):
    out = vault.search("gateway")
    assert out["n"] >= 1
    assert out["hits"][0]["id"] == "gateway"


def test_search_title_weight_beats_body_mentions(vault):
    # "dns" is in the gateway title? no — but gateway has the tag; switch mentions DNS in body only
    out = vault.search("dns")
    ids = [h["id"] for h in out["hits"]]
    assert "gateway" in ids and "switch" in ids
    assert ids.index("gateway") < ids.index("switch")


def test_search_relaxes_to_or_when_and_matches_nothing(vault):
    # "resolver upstream nas": no single doc holds all three terms, so the AND query is
    # empty. The OR retry must still surface the docs covering most of them, ranked by
    # how many terms they do cover.
    out = vault.search("resolver upstream nas")
    ids = [h["id"] for h in out["hits"]]
    assert {"gateway", "backup"} <= set(ids)          # AND alone returns nothing here
    assert ids.index("gateway") < ids.index("switch")  # covers 2 terms, not 1


def test_search_keeps_and_precision_when_and_matches(vault):
    # "dns resolver" is satisfied by gateway alone, so the relaxed retry must not fire
    # and no doc that merely mentions one of the terms may appear.
    ids = [h["id"] for h in vault.search("dns resolver")["hits"]]
    assert ids[0] == "gateway"
    assert "backup" not in ids


def test_relax_false_reports_and_result_only(vault):
    # Coverage measurement passes relax=False: a partial match is not an answer.
    assert vault.search("resolver upstream nas", relax=False)["hits"] == []
    assert vault.search("resolver upstream nas", relax=True)["hits"]


def test_relaxed_total_does_not_contradict_hits(tmp_path):
    root = tmp_path / "kb"
    (root / "ops").mkdir(parents=True)
    for i in range(250):                       # >200 so the exact-count branch runs
        word = "alpha" if i % 2 == 0 else "beta"
        (root / "ops" / f"d{i}.md").write_text(
            f"---\nid: d{i}\ntitle: Doc {i}\nowner: lab\nupdated: 2026-12-01\n"
            f"tags: [t]\nhosts: [h]\nkeywords: [{word}]\n---\n\n# Doc {i}\n\n{word} filler.\n")
    out = KB(root).search("alpha beta gamma")   # AND matches nothing, OR matches 250
    assert out["hits"]
    assert out["n"] >= len(out["hits"])


def test_meta_docs_sort_below_real_content(tmp_path):
    root = tmp_path / "kb"
    (root / "ops").mkdir(parents=True)
    for doc_id, title, body in [
        ("kb-open-gaps", "Open gaps", "rustolve rustolve rustolve"),
        ("real-doc", "Real doc", "rustolve once."),
    ]:
        (root / "ops" / f"{doc_id}.md").write_text(
            f"---\nid: {doc_id}\ntitle: {title}\nowner: lab\nupdated: 2026-12-01\n"
            f"tags: [p]\nhosts: [h]\nkeywords: [rustolve]\n---\n\n# {title}\n\n{body}\n")
    ids = [h["id"] for h in KB(root).search("rustolve")["hits"]]
    assert ids.index("real-doc") < ids.index("kb-open-gaps")


def test_tag_filter(vault):
    out = vault.search("dns", tags=["net"], limit=5)
    assert {h["id"] for h in out["hits"]} == {"gateway", "switch"}
    out = vault.search("dns", tags=["dns"], limit=5)
    assert {h["id"] for h in out["hits"]} == {"gateway"}


def test_show_and_list(vault):
    doc = vault.show("backup")
    assert "Nightly vzdump" in doc["body"]
    assert {d["id"] for d in vault.list()} == {"gateway", "backup", "switch"}
    assert [d["id"] for d in vault.list(tag="ops")] == ["backup"]


def test_put_requires_token(vault):
    text = "---\nid: new\ntitle: New doc\n---\n\nhello"
    assert vault.put(text)["ok"] is False
    (vault.root / "_meta").mkdir(exist_ok=True)
    vault.token_file.write_text("secret")
    assert vault.put(text, token="wrong")["ok"] is False
    res = vault.put(text, token="secret")
    assert res["ok"] and (vault.root / "new.md").exists()
    assert vault.show("new")["title"] == "New doc"


def test_delete_requires_token(vault):
    assert vault.delete("backup")["ok"] is False
    (vault.root / "_meta").mkdir(exist_ok=True)
    vault.token_file.write_text("secret")
    assert vault.delete("backup", token="wrong")["code"] == 403
    assert (vault.root / "ops" / "backup.md").exists()
    res = vault.delete("backup", token="secret", reason="superseded")
    assert res["ok"] and res["path"] == "ops/backup.md"
    assert not (vault.root / "ops" / "backup.md").exists()
    assert vault.show("backup") is None


def test_delete_not_found(vault):
    (vault.root / "_meta").mkdir(exist_ok=True)
    vault.token_file.write_text("secret")
    res = vault.delete("ghost", token="secret")
    assert res["ok"] is False and res["code"] == 404


def test_delete_audits_and_reindexes(vault):
    vault.reindex()
    assert vault.search("vzdump")["hits"]
    (vault.root / "_meta").mkdir(exist_ok=True)
    vault.token_file.write_text("secret")
    vault.delete("backup", token="secret", reason="cleanup")
    log = vault.meta / "pruned.jsonl"
    assert log.exists()
    rec = json.loads(log.read_text().strip().splitlines()[-1])
    assert rec["id"] == "backup" and rec["reason"] == "cleanup" and rec["path"] == "ops/backup.md"
    assert vault.pruned()[0]["id"] == "backup"
    assert not vault.search("vzdump")["hits"]


def test_gaps_logs_misses(vault):
    vault.search("nonexistenttopic")
    gaps = vault.gaps(days=1)
    assert any("nonexistenttopic" in q for _, q in gaps["misses"])


def test_doctor_flags_secret(vault):
    (vault.root / "leak.md").write_text(
        "---\nid: leak\ntitle: Leak\n---\n\napi_key: abcdefghijklmnopqrstuvwxyz\n")
    problems = vault.doctor()
    assert any("leak.md" in p for p in problems)


def test_reindex_detects_change(vault):
    vault.reindex()
    assert vault.reindex(force=False) is False
    (vault.root / "net" / "switch.md").write_text(
        "---\nid: switch\ntitle: Switch uplink\nowner: lab\nupdated: 2026-10-05\ntags: [net]\n---\n\nnew body")
    assert vault.reindex(force=False) is True


def test_stats(vault):
    st = vault.stats()
    assert st["docs"] == 3 and st["index_exists"] is False or st["docs"] == 3
    assert "net" in st["domains"]


def test_stats_extended(vault):
    vault.search("gateway")
    st = vault.stats()
    assert st["bytes"] > 0
    assert st["queries"] == 1
    assert st["pruned"] == 0


def test_search_json_shape(vault):
    out = vault.search("gateway", limit=1)
    assert set(out) == {"query", "hits", "n", "returned", "offset", "next_offset",
                        "relaxed"} and len(out["hits"]) == 1
    json.dumps(out)
