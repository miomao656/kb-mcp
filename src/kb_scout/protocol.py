"""MCP protocol constants, version negotiation and modern-request validation."""
from __future__ import annotations

PROTOCOL = "2026-07-28"
LEGACY_PROTOCOL = "2025-06-18"
LEGACY = ("2025-06-18", "2025-03-26", "2024-11-05")
SUPPORTED = (PROTOCOL,) + LEGACY

PROTOCOL_META = "io.modelcontextprotocol/protocolVersion"
CAPS_META = "io.modelcontextprotocol/clientCapabilities"
SERVER_INFO_META = "io.modelcontextprotocol/serverInfo"

_EMPTY = {"resources/list": "resources",
          "resources/templates/list": "resourceTemplates",
          "prompts/list": "prompts"}


def negotiate(requested: object) -> str:
    """Legacy initialize negotiation: echo a supported legacy version or our legacy latest."""
    return requested if requested in LEGACY else LEGACY_PROTOCOL


def empty_listing(method: str) -> dict:
    """kb-scout exposes tools only; answer the resource/prompt listings instead of erroring."""
    return {_EMPTY[method]: []}


def is_modern(msg: dict) -> bool:
    """True when the message carries modern per-request protocol metadata."""
    params = msg.get("params")
    meta = params.get("_meta") if isinstance(params, dict) else None
    return isinstance(meta, dict) and PROTOCOL_META in meta


def modern_version(msg: dict) -> str | None:
    params = msg.get("params")
    meta = params.get("_meta") if isinstance(params, dict) else None
    if isinstance(meta, dict):
        value = meta.get(PROTOCOL_META)
        return value if isinstance(value, str) else None
    return None


def validate_modern(msg: dict) -> dict | None:
    """Validate a modern request; return a JSON-RPC error object or None."""
    params = msg.get("params")
    if not isinstance(params, dict):
        return {"code": -32602, "message": "modern requests require object params"}
    meta = params.get("_meta")
    if not isinstance(meta, dict) or PROTOCOL_META not in meta:
        return {"code": -32602, "message": "params._meta protocolVersion is required"}
    requested = meta.get(PROTOCOL_META)
    if requested not in SUPPORTED:
        return {"code": -32022, "message": "Unsupported protocol version",
                "data": {"supported": list(SUPPORTED), "requested": requested}}
    if not isinstance(meta.get(CAPS_META), dict):
        return {"code": -32602, "message": "params._meta clientCapabilities is required"}
    return None


def complete(result: dict, server_info: dict) -> dict:
    """Wrap a result for a modern request with resultType and server identity."""
    out = dict(result)
    out["resultType"] = "complete"
    meta = dict(out.get("_meta") or {})
    meta[SERVER_INFO_META] = server_info
    out["_meta"] = meta
    return out


def cacheable(result: dict) -> dict:
    """Mark a 2026-07-28 list/read result as uncached (required by modern clients)."""
    out = dict(result)
    out.setdefault("ttlMs", 0)
    out.setdefault("cacheScope", "private")
    return out


def discover_result(server_info: dict, instructions: str | None = None) -> dict:
    payload = {"supportedVersions": list(SUPPORTED),
               "capabilities": {"tools": {}, "resources": {}},
               "ttlMs": 3600000, "cacheScope": "public"}
    if instructions:
        payload["instructions"] = instructions
    return complete(payload, server_info)


def rpc_error(mid, code: int, message: str, data: dict | None = None) -> dict:
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": mid, "error": error}
