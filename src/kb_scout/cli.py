"""Command line: kb-scout search|show|list|put|delete|gaps|stats|doctor|reindex|serve|mcp."""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from . import harness as harness_mod
from .core import KB


def build_kb(args) -> KB:
    root = args.root or os.environ.get("KB_ROOT") or os.path.expanduser("~/.kb")
    token_file = args.token_file or os.environ.get("KB_TOKEN_FILE")
    interval = getattr(args, "reindex_interval", None)
    if interval is None:
        raw_interval = os.environ.get("KB_REINDEX_INTERVAL")
        if raw_interval is not None:
            try:
                interval = float(raw_interval)
            except ValueError:
                interval = None
    kwargs = {"index_path": args.index, "token_file": token_file}
    if interval is not None:
        kwargs["reindex_interval"] = interval
    buffer_flag = getattr(args, "query_log_buffer", None)
    if buffer_flag is None:
        buffer_flag = os.environ.get("KB_QUERY_LOG_BUFFER", "").lower() in ("1", "true", "yes", "on")
    if buffer_flag:
        kwargs["query_log_buffer"] = True
    return KB(root, **kwargs)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="kb-scout", description="markdown KB with FTS5 search + MCP")
    p.add_argument("--version", action="version", version=f"kb-scout {__version__}")
    p.add_argument("--root", help="documents directory (env KB_ROOT, default ~/.kb)")
    p.add_argument("--index", help="SQLite index path (default <root>/_meta/index.db)")
    p.add_argument("--token-file", help="write token file (writes disabled without one)")
    p.add_argument("--reindex-interval", type=float, default=None,
                   help="seconds between lazy staleness checks (env KB_REINDEX_INTERVAL, default 30; "
                        "0 checks every request)")
    p.add_argument("--query-log-buffer", action="store_true", default=None,
                   help="batch query-log appends (env KB_QUERY_LOG_BUFFER=1); flush on interval/exit")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--tags", help="comma-separated tag filter")
    s.add_argument("--domain")
    s.add_argument("--json", action="store_true")

    sh = sub.add_parser("show")
    sh.add_argument("id")

    ls = sub.add_parser("list")
    ls.add_argument("--tag")
    ls.add_argument("--domain")
    ls.add_argument("--json", action="store_true")

    put = sub.add_parser("put")
    put.add_argument("file", help="markdown file, or - for stdin")
    put.add_argument("--token", help="write token (env KB_TOKEN)")
    put.add_argument("--etag", help="only update when the current document has this sha256 etag")
    put.add_argument("--path", help="relative .md path for a new document (ignored for updates)")
    put.add_argument("--dry-run", action="store_true", help="validate and show target without writing")

    dl = sub.add_parser("delete", help="remove one document (audited to _meta/pruned.jsonl)")
    dl.add_argument("id")
    dl.add_argument("--token", help="write token (env KB_TOKEN)")
    dl.add_argument("--reason", default="", help="why it is removed; written to the audit log")

    g = sub.add_parser("gaps")
    g.add_argument("--days", type=int, default=7)

    sub.add_parser("stats")
    sub.add_parser("doctor")
    ri = sub.add_parser("reindex")
    ri.add_argument("--force", action="store_true", help="rebuild even when the tree is unchanged")

    sv = sub.add_parser("serve")
    sv.add_argument("--bind", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8117)
    sv.add_argument("--token", help="fallback write token for the MCP kb_put tool over HTTP "
                                    "(REST /put always needs the X-KB-Token header; env KB_TOKEN)")
    sv.add_argument("--quiet", action="store_true")

    sub.add_parser("mcp")

    h = sub.add_parser("harness", help="print MCP setup for a harness")
    h.add_argument("name", choices=harness_mod.HARNESSES)
    h.add_argument("--command", default="kb-scout", help="installed command path")

    args = p.parse_args(argv)
    kb = build_kb(args)

    try:
        return _run(kb, args)
    except KeyboardInterrupt:
        return 130
    except OSError as exc:
        print(f"kb-scout: {exc}", file=sys.stderr)
        return 1
    finally:
        kb.flush_queries()


def _run(kb: KB, args) -> int:
    if args.cmd == "search":
        out = kb.search(args.query, limit=args.limit,
                        tags=[t for t in (args.tags or "").split(",") if t], domain=args.domain)
        if args.json:
            print(json.dumps(out, ensure_ascii=False))
            return 0
        for h in out["hits"]:
            print(f"{h['id']}  ({h['updated'] or '?'})  {h['title']}\n  {h['snippet'][:160]}")
        print(f"\n{out['n']} hit(s) for {out['query']!r}", file=sys.stderr)
        return 0
    if args.cmd == "show":
        doc = kb.show(args.id)
        if not doc:
            print(f"not found: {args.id}", file=sys.stderr)
            return 1
        print(f"# {doc['title']}\n\nid: {doc['id']}\nupdated: {doc['updated'] or '?'}\n"
              f"path: {doc['path']}\ntags: {', '.join(doc['tags']) or '-'}\n\n{doc['body']}")
        return 0
    if args.cmd == "list":
        docs = kb.list(tag=args.tag, domain=args.domain)
        if args.json:
            print(json.dumps(docs, ensure_ascii=False))
        else:
            for d in docs:
                print(f"{d['id']}  {d['title']}")
        return 0
    if args.cmd == "put":
        if args.file == "-":
            text = sys.stdin.read()
        else:
            with open(args.file, encoding="utf-8") as fh:
                text = fh.read()
        res = kb.put(text, token=args.token or os.environ.get("KB_TOKEN"), etag=args.etag,
                     path=args.path, dry_run=args.dry_run)
        print(json.dumps(res))
        return 0 if res.get("ok") else 1
    if args.cmd == "delete":
        res = kb.delete(args.id, token=args.token or os.environ.get("KB_TOKEN"),
                        reason=args.reason)
        print(json.dumps(res))
        return 0 if res.get("ok") else 1
    if args.cmd == "gaps":
        print(json.dumps(kb.gaps(days=args.days), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "stats":
        print(json.dumps(kb.stats(), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "doctor":
        problems = kb.doctor()
        print("\n".join(problems) if problems else "ok")
        return 1 if problems else 0
    if args.cmd == "reindex":
        try:
            rebuilt = kb.reindex(force=bool(getattr(args, "force", False)))
        except OSError as exc:
            print(f"kb-scout: cannot write the index: {exc}", file=sys.stderr)
            return 1
        print("rebuilt" if rebuilt else "up to date")
        return 0
    if args.cmd == "serve":
        from .http import serve as serve_http

        serve_http(kb, bind=args.bind, port=args.port,
                   token=args.token or os.environ.get("KB_TOKEN") or None, quiet=args.quiet)
        return 0
    if args.cmd == "mcp":
        from .stdio import serve as serve_stdio

        serve_stdio(kb, token=os.environ.get("KB_TOKEN") or None)
        return 0
    if args.cmd == "harness":
        root = args.root or os.environ.get("KB_ROOT") or os.path.expanduser("~/.kb")
        print(json.dumps(harness_mod.render(args.name, root, args.command),
                         indent=2, ensure_ascii=False))
        return 0
    return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
