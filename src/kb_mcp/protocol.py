"""MCP protocol constants and version negotiation (shared by both transports)."""
from __future__ import annotations

PROTOCOL = "2025-06-18"
SUPPORTED = ("2025-06-18", "2025-03-26", "2024-11-05")

_EMPTY = {"resources/list": "resources",
          "resources/templates/list": "resourceTemplates",
          "prompts/list": "prompts"}


def negotiate(requested: object) -> str:
    """Echo the client's protocol version when it is one we speak, else our latest."""
    return requested if requested in SUPPORTED else PROTOCOL


def empty_listing(method: str) -> dict:
    """kb-mcp exposes tools only; answer the resource/prompt listings instead of erroring."""
    return {_EMPTY[method]: []}
