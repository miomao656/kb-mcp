import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from kb_scout.http import make_handler


def _serve(kb):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(kb, None))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def test_health_and_search(vault):
    httpd, base = _serve(vault)
    try:
        health = json.load(urllib.request.urlopen(base + "/health", timeout=5))
        assert health["ok"] and health["docs"] == 3
        res = json.load(urllib.request.urlopen(base + "/search?q=gateway", timeout=5))
        assert res["hits"][0]["id"] == "gateway"
        assert urllib.request.urlopen(base + "/show?id=backup", timeout=5).status == 200
    finally:
        httpd.shutdown()


def test_mcp_post(vault):
    httpd, base = _serve(vault)
    try:
        req = urllib.request.Request(
            base + "/mcp",
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "kb_stats", "arguments": {}}}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        res = json.load(urllib.request.urlopen(req, timeout=5))
        assert "docs" in res["result"]["content"][0]["text"]
    finally:
        httpd.shutdown()


def test_delete_endpoint(vault):
    httpd, base = _serve(vault)
    try:
        req = urllib.request.Request(base + "/delete", data=json.dumps({"id": "backup"}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            urllib.request.urlopen(req, timeout=5)
            assert False, "expected 403 without a token"
        except urllib.error.HTTPError as e:
            assert e.code == 403
        (vault.root / "_meta").mkdir(exist_ok=True)
        vault.token_file.write_text("secret")
        req = urllib.request.Request(
            base + "/delete",
            data=json.dumps({"id": "backup", "reason": "test"}).encode(),
            headers={"Content-Type": "application/json", "X-KB-Token": "secret"}, method="POST")
        res = json.load(urllib.request.urlopen(req, timeout=5))
        assert res["ok"] and res["id"] == "backup"
        req = urllib.request.Request(base + "/delete", data=json.dumps({"id": "backup"}).encode(),
                                     headers={"Content-Type": "application/json",
                                              "X-KB-Token": "secret"}, method="POST")
        try:
            urllib.request.urlopen(req, timeout=5)
            assert False, "expected 404 for a missing doc"
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        httpd.shutdown()


def test_dashboard_and_read_endpoints(vault):
    httpd, base = _serve(vault)
    try:
        r = urllib.request.urlopen(base + "/", timeout=5)
        html = r.read().decode()
        assert r.status == 200 and r.headers["Content-Type"].startswith("text/html")
        assert "kb-scout" in html and "/delete" in html
        assert urllib.request.urlopen(base + "/ui", timeout=5).status == 200
        assert json.load(urllib.request.urlopen(base + "/pruned", timeout=5)) == []
        assert "problems" in json.load(urllib.request.urlopen(base + "/doctor", timeout=5))
        assert json.load(urllib.request.urlopen(base + "/health", timeout=5))["version"]
    finally:
        httpd.shutdown()
