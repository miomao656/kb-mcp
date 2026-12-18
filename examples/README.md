# Harness snippets

## DSH (`~/.dsh/cordis.patch.yml`)

```yaml
    - id: mcp-kb
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: kb
        transport: stdio
        command: uvx
        args: ["--from", "git+https://github.com/miomao656/kb-scout", "kb-scout", "--root", "/home/me/kb", "mcp"]
```

## opencode (`opencode.json`)

```json
{ "mcp": { "servers": { "kb": { "type": "local", "command": ["uvx", "--from", "git+https://github.com/miomao656/kb-scout", "kb-scout", "--root", "/home/me/kb", "mcp"], "enabled": true } } } }
```

## pi (`mcp-adapter.json`)

```json
{ "mcpServers": { "kb": { "command": "uvx", "args": ["--from", "git+https://github.com/miomao656/kb-scout", "kb-scout", "--root", "/home/me/kb", "mcp"] } } }
```

## Open WebUI (streamable HTTP)

```json
{ "type": "mcp", "url": "http://127.0.0.1:8117/mcp", "info": { "id": "kb" } }
```

## Nearby documents: the "search first" rule

Add to the harness instructions (or load `SKILL.md`):

> Search the knowledge base before re-deriving anything: `kb_search` / `kb_show <id>`. Update it when you change
> something; if a fact is missing, write the document.
