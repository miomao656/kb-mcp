from kb_scout.frontmatter import as_list, parse


def test_scalars_and_inline_lists():
    fm, body = parse("---\nid: a\ntitle: Hello\ntags: [x, y]\n---\n\ntext")
    assert fm == {"id": "a", "title": "Hello", "tags": ["x", "y"]}
    assert body == "\ntext"


def test_block_lists():
    fm, _ = parse("---\nid: b\ntags:\n  - one\n  - two\n---\nbody")
    assert fm["tags"] == ["one", "two"]


def test_no_frontmatter():
    assert parse("# plain") == ({}, "# plain")


def test_as_list():
    assert as_list(None) == [] and as_list("") == []
    assert as_list("x") == ["x"] and as_list(["a", "b"]) == ["a", "b"]
