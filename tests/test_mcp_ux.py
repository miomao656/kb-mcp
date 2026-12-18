"""Agent/harness usability contract for the kb-scout MCP surface."""
import json

import pytest

from kb_scout import stdio as stdio_mod
from kb_scout.protocol import PROTOCOL
from kb_scout.tools import INSTRUCTIONS, TOOLS, execute

META = {"io.modelcontextprotocol/protocolVersion": PROTOCOL,
        "io.modelcontextprotocol/clientCapabilities": {}}


def _tool(kb, name, args, token=None):
    return stdio_mod.handle(kb, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": name, "arguments": args}}, token)["result"]


def _payload(result):
    return json.loads(result["content"][0]["text"])


def test_instructions_are_in_initialize_and_modern_discover(vault):
    init = stdio_mod.handle(vault, {"id": 1, "method": "initialize", "params": {}}, None)["result"]
    assert init["instructions"] == INSTRUCTIONS
    assert "kb_search" in init["instructions"] and "kb_gaps" in init["instructions"]
    discover = stdio_mod.handle(vault, {
        "id": 2, "method": "server/discover", "params": {"_meta": META}}, None)["result"]
    assert discover["resultType"] == "complete" and discover["instructions"] == INSTRUCTIONS


def test_tool_errors_set_is_error_and_structured_content(vault):
    missing = _tool(vault, "kb_show", {"id": "ghost"})
    assert missing["isError"] is True
    assert missing["structuredContent"]["code"] == 404
    assert "not found" in missing["content"][0]["text"]

    refused = _tool(vault, "kb_put", {"text": "---\nid: new\n---\nbody"})
    assert refused["isError"] is True
    assert refused["structuredContent"]["code"] == 403

    stats = _tool(vault, "kb_stats", {})
    assert stats["isError"] is False
    assert stats["structuredContent"]["docs"] == 3
    assert json.loads(stats["content"][0]["text"]) == stats["structuredContent"]


def test_search_relax_offset_host_and_limit_contract(vault):
    out = _payload(_tool(vault, "kb_search", {"query": "gateway nonexistentterm"}))
    assert out["relaxed"] is True and out["hits"][0]["id"] == "gateway"
    strict = _payload(_tool(vault, "kb_search", {"query": "gateway nonexistentterm",
                                                 "relax": False}))
    assert strict["relaxed"] is False and strict["hits"] == []

    first = _payload(_tool(vault, "kb_search", {"query": "dns", "limit": 1, "offset": 0}))
    assert first["returned"] == 1 and first["n"] == 2 and first["next_offset"] == 1
    second = _payload(_tool(vault, "kb_search", {"query": "dns", "limit": 1, "offset": 1}))
    assert second["returned"] == 1 and second["offset"] == 1 and second["next_offset"] is None
    assert second["hits"][0]["id"] != first["hits"][0]["id"]

    hosts = _payload(_tool(vault, "kb_search", {"query": "dns", "host": "opnsense"}))
    assert [hit["id"] for hit in hosts["hits"]] == ["gateway"]
    capped = _payload(_tool(vault, "kb_search", {"query": "dns", "limit": 1000}))
    assert capped["limit"] == 50


def test_show_offset_continuation_and_structured_content(vault):
    result = _tool(vault, "kb_show", {"id": "gateway", "max_chars": 5, "offset": 0})
    assert result["isError"] is False
    assert "truncated at 5 chars" in result["content"][0]["text"]
    first = result["structuredContent"]
    assert first["offset"] == 0 and first["next_offset"] == 5
    assert len(first["body"]) == 5 and first["truncated"] is True
    result = _tool(vault, "kb_show", {"id": "gateway", "max_chars": 5,
                                      "offset": first["next_offset"]})
    part = result["structuredContent"]
    assert part["offset"] == 5 and "continue with offset=" in result["content"][0]["text"]
    assert part["next_offset"] == 10
    # An offset without max_chars returns the remainder and has no next page.
    tail = _tool(vault, "kb_show", {"id": "gateway", "offset": 5})["structuredContent"]
    assert tail["offset"] == 5 and tail["next_offset"] is None and tail["truncated"] is True


def test_list_pagination_and_bounds(vault):
    first = _payload(_tool(vault, "kb_list", {"limit": 1, "offset": 0}))
    assert first["count"] == 1 and first["total"] == 3 and first["next_offset"] == 1
    last = _payload(_tool(vault, "kb_list", {"limit": 1, "offset": 2}))
    assert last["count"] == 1 and last["next_offset"] is None
    assert _payload(_tool(vault, "kb_list", {}))["count"] == 3


def test_gaps_limit_and_stats_write_capability(vault):
    assert _payload(_tool(vault, "kb_stats", {}))["writes_enabled"] is False
    vault.meta.mkdir(parents=True, exist_ok=True)
    (vault.meta / "token").write_text("tok")
    assert _payload(_tool(vault, "kb_stats", {}))["writes_enabled"] is True
    vault.search("missingone", log=True)
    vault.search("missingtwo", log=True)
    gaps = _payload(_tool(vault, "kb_gaps", {"days": 7, "limit": 1}))
    assert len(gaps["misses"]) == 1 and gaps["limit"] == 1


def test_put_path_created_conflict_and_update(vault):
    vault.meta.mkdir(parents=True, exist_ok=True)
    (vault.meta / "token").write_text("tok")
    created = _tool(vault, "kb_put", {"text": "---\nid: newdoc\ntitle: New\n---\nbody",
                                      "path": "ops/newdoc.md"}, token="tok")
    payload = created["structuredContent"]
    assert created["isError"] is False and payload["created"] is True
    assert payload["path"] == "ops/newdoc.md"
    assert vault.show("newdoc")["path"] == "ops/newdoc.md"

    updated = _tool(vault, "kb_put", {"text": "---\nid: newdoc\ntitle: New\n---\nchanged",
                                      "path": "ignored/elsewhere.md"}, token="tok")
    assert updated["structuredContent"]["created"] is False
    assert updated["structuredContent"]["path"] == "ops/newdoc.md"

    conflict = _tool(vault, "kb_put", {"text": "---\nid: other\n---\nbody",
                                       "path": "ops/newdoc.md"}, token="tok")
    assert conflict["isError"] is True and conflict["structuredContent"]["code"] == 409
    invalid = _tool(vault, "kb_put", {"text": "---\nid: bad\n---\nbody",
                                      "path": "../escape.md"}, token="tok")
    assert invalid["isError"] is True and invalid["structuredContent"]["code"] == 400


def test_tool_annotations_and_argument_validation(vault):
    tools = {tool["name"]: tool for tool in TOOLS}
    assert tools["kb_search"]["annotations"]["readOnlyHint"] is True
    assert tools["kb_put"]["annotations"]["readOnlyHint"] is False
    assert tools["kb_put"]["annotations"]["destructiveHint"] is True
    assert tools["kb_search"]["inputSchema"]["properties"]["offset"]["default"] == 0
    with pytest.raises(ValueError, match="tags must be an array"):
        execute(vault, "kb_search", {"query": "x", "tags": "net"})
    with pytest.raises(ValueError, match="relax must be a boolean"):
        execute(vault, "kb_search", {"query": "x", "relax": "yes"})
    with pytest.raises(ValueError, match="domain must be a string"):
        execute(vault, "kb_search", {"query": "x", "domain": 3})
    with pytest.raises(ValueError, match="host must be a string"):
        execute(vault, "kb_search", {"query": "x", "host": 3})
    with pytest.raises(ValueError, match="text must be a string"):
        execute(vault, "kb_put", {"text": 3})
    with pytest.raises(ValueError, match="etag must be a string"):
        execute(vault, "kb_put", {"text": "x", "etag": 3})
    with pytest.raises(ValueError, match="path must be a string"):
        execute(vault, "kb_put", {"text": "x", "path": 3})
    with pytest.raises(ValueError, match="arguments must be an object"):
        execute(vault, "kb_stats", [])
    assert execute(vault, "kb_stats", None)[0]
