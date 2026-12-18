import io
import json

from kb_scout.stdio import serve


def _session(kb, messages):
    stdin = io.StringIO("\n".join(json.dumps(m) for m in messages) + "\n")
    stdout = io.StringIO()
    serve(kb, stdin=stdin, stdout=stdout)
    return [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]


def test_initialize_and_tools(vault):
    out = _session(vault, [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ])
    assert out[0]["result"]["protocolVersion"]
    names = [t["name"] for t in out[1]["result"]["tools"]]
    assert {"kb_search", "kb_show", "kb_list", "kb_gaps", "kb_stats", "kb_put"} <= set(names)


def test_tool_call(vault):
    out = _session(vault, [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "kb_search", "arguments": {"query": "gateway"}}},
    ])
    text = out[1]["result"]["content"][0]["text"]
    assert "gateway" in text


def test_unknown_method(vault):
    out = _session(vault, [{"jsonrpc": "2.0", "id": 9, "method": "nope"}])
    assert out[0]["error"]["code"] == -32601
