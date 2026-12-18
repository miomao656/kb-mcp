"""Small harness setup helper: print copy-paste MCP configuration per harness."""
from __future__ import annotations

import json
import os

HARNESSES = ("dsh", "pi", "opencode", "generic")


def render(harness: str, root: str, command: str = "kb-scout") -> dict:
    """Return a config/command snippet without editing any harness config file."""
    if harness not in HARNESSES:
        raise ValueError("harness must be one of: " + ", ".join(HARNESSES))
    root = os.path.expanduser(root)
    args = ["--root", root, "mcp"]
    if harness == "dsh":
        config = (
            "- insert:\n"
            "    - id: mcp-kb\n"
            "      name: '@deepseek-ai/dsh-mcp-client'\n"
            "      config:\n"
            "        serverName: kb\n"
            "        transport: stdio\n"
            f"        command: {command}\n"
            "        args: " + json.dumps(args) + "\n"
        )
        return {"harness": harness, "format": "yaml", "config": config,
                "apply": "Add this block to ~/.dsh/cordis.patch.yml, then open a fresh session."}
    if harness == "pi":
        cmd = "pi mcp add kb -- " + " ".join([command] + [json.dumps(a) for a in args])
        return {"harness": harness, "format": "shell", "command": cmd,
                "apply": "Run the command, then restart the harness session."}
    if harness == "opencode":
        cmd = "opencode mcp add kb --global -- " + " ".join(
            [command] + [json.dumps(a) for a in args])
        return {"harness": harness, "format": "shell", "command": cmd,
                "apply": "Run the command, then restart the harness session."}
    config = json.dumps({"mcpServers": {"kb": {"command": command, "args": args}}})
    return {"harness": harness, "format": "json", "config": config,
            "apply": "Merge this object into your MCP client configuration."}
