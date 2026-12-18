"""Resources, dry-run writes, output schemas, harness helper and guidance contract."""
import json
import pathlib

import pytest

from kb_scout import cli
from kb_scout import harness as harness_mod
from kb_scout import stdio as stdio_mod
from kb_scout.protocol import PROTOCOL
from kb_scout.tools import INSTRUCTIONS, TOOLS, execute

META = {"io.modelcontextprotocol/protocolVersion": PROTOCOL,
        "io.modelcontextprotocol/clientCapabilities": {}}
ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_output_schemas_cover_real_results(vault):
    for tool in TOOLS:
        assert tool["outputSchema"]["type"] == "object"
    result = stdio_mod.handle(vault, {
        "id": 1, "method": "tools/call",
        "params": {"name": "kb_search", "arguments": {"query": "gateway"}}}, None)["result"]
    assert isinstance(result["structuredContent"], dict)
    assert result["structuredContent"]["hits"]
    assert "structuredContent" in stdio_mod.handle(vault, {
        "id": 2, "method": "tools/call",
        "params": {"name": "kb_list", "arguments": {"limit": 1}}}, None)["result"]


def test_resources_list_template_read_and_errors(vault):
    listed = stdio_mod.handle(vault, {"id": 1, "method": "resources/list"}, None)["result"]
    assert {r["name"] for r in listed["resources"]} == {"gateway", "backup", "switch"}
    assert listed["resources"][0]["mimeType"] == "text/markdown"
    templates = stdio_mod.handle(vault, {"id": 2, "method": "resources/templates/list"},
                                  None)["result"]
    assert templates["resourceTemplates"][0]["uriTemplate"] == "kb://doc/{id}"
    read = stdio_mod.handle(vault, {"id": 3, "method": "resources/read",
                                    "params": {"uri": "kb://doc/gateway"}}, None)["result"]
    assert "port 53" in read["contents"][0]["text"]
    assert stdio_mod.handle(vault, {"id": 4, "method": "resources/read",
                                    "params": {"uri": "kb://doc/nope"}}, None)["error"]["code"] == -32602
    assert stdio_mod.handle(vault, {"id": 5, "method": "resources/read",
                                    "params": {"uri": "http://example"}}, None)["error"]["code"] == -32602
    modern = stdio_mod.handle(vault, {
        "id": 6, "method": "resources/read",
        "params": {"uri": "kb://doc/gateway", "_meta": META}}, None)["result"]
    assert modern["resultType"] == "complete" and modern["contents"]
    modern_templates = stdio_mod.handle(vault, {
        "id": 7, "method": "resources/templates/list",
        "params": {"_meta": META}}, None)["result"]
    assert modern_templates["resultType"] == "complete"
    assert modern_templates["resourceTemplates"]
    modern_missing = stdio_mod.handle(vault, {
        "id": 8, "method": "resources/read",
        "params": {"uri": "kb://doc/nope", "_meta": META}}, None)["error"]
    assert modern_missing["code"] == -32602
    assert stdio_mod.handle(vault, {
        "id": 9, "method": "prompts/list", "params": {"_meta": META}},
        None)["result"]["resultType"] == "complete"


def test_put_dry_run_validates_without_writing(vault):
    vault.meta.mkdir(parents=True, exist_ok=True)
    (vault.meta / "token").write_text("tok")
    out = execute(vault, "kb_put", {
        "text": "---\nid: drydoc\ntitle: Dry\n---\nbody",
        "path": "ops/drydoc.md", "dry_run": True}, token="tok")
    payload = out[1]
    assert out[2] is False and payload["ok"] and payload["dry_run"] is True
    assert payload["created"] is True and not (vault.root / "ops/drydoc.md").exists()
    assert payload["etag"]
    with pytest.raises(ValueError, match="dry_run must be a boolean"):
        execute(vault, "kb_put", {"text": "---\nid: x\n---\nb", "dry_run": "yes"}, token="tok")


def test_harness_helper_renders_configs():
    dsh = harness_mod.render("dsh", "/tmp/kb", "kb-scout")
    assert dsh["format"] == "yaml" and "serverName: kb" in dsh["config"]
    assert "mcp" in dsh["config"]
    pi = harness_mod.render("pi", "/tmp/kb")
    assert pi["format"] == "shell" and "pi mcp add kb" in pi["command"]
    oc = harness_mod.render("opencode", "/tmp/kb")
    assert "opencode mcp add kb --global" in oc["command"]
    generic = harness_mod.render("generic", "/tmp/kb")
    assert json.loads(generic["config"])["mcpServers"]["kb"]["command"] == "kb-scout"
    with pytest.raises(ValueError, match="harness must be one of"):
        harness_mod.render("nope", "/tmp/kb")


def test_cli_harness_command(capsys):
    assert cli.main(["--root", "/tmp/kb", "harness", "dsh"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["harness"] == "dsh" and "serverName: kb" in payload["config"]


def test_guidance_is_consistent_across_instructions_and_skill():
    skill = (ROOT / "SKILL.md").read_text()
    for needle in ("kb_search", "kb_show", "kb_gaps", "offset", "etag", "writes_enabled"):
        assert needle in INSTRUCTIONS
        assert needle in skill
    assert "relaxed" in INSTRUCTIONS and "relaxed" in skill
    assert "terms are AND-ed." not in skill
