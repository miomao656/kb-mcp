"""KB core: markdown store + SQLite FTS5 index + ranked search + query log.

Markdown files are the source of truth. The FTS5 index is disposable and rebuilds
itself lazily when the tree changes (mtime+size signature), so there is no daemon and
no timer. Queries are logged so `gaps()` can show what agents searched for and did not
find — that is the basis for curation.
"""
from __future__ import annotations

import atexit
import contextlib
import hashlib
import hmac
import json
import math
import os
import pathlib
import re
import sqlite3
import tempfile
import threading
import time

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows has no fcntl
    fcntl = None
try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX has no msvcrt
    msvcrt = None

from .frontmatter import as_list, parse

SKIP_DIRS = {"_meta", "_sources", ".git", "_raw", "__pycache__"}
MAX_LOGGED_QUERY = 2000
INDEX_VERSION = "3"
_ID_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SECRETISH = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|client[_-]?secret|private[_-]?key)\b"
    r"\s*[:=]\s*['\"]?[A-Za-z0-9+/_\-\.]{16,}"
)


class _PooledConnection:
    """Connection proxy returned to the KB read pool on close instead of closing SQLite."""

    __slots__ = ("_conn", "_pool", "_key", "_closed")

    def __init__(self, conn: sqlite3.Connection, key: tuple, pool: KB) -> None:
        self._conn = conn
        self._pool = pool
        self._key = key
        self._closed = False

    def execute(self, *args, **kwargs):
        return self._conn.execute(*args, **kwargs)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._pool._release_read(self._conn, self._key)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False

    def __getattr__(self, name):
        return getattr(self._conn, name)

# Meta docs quote gap queries verbatim, so they satisfy an AND search even when nothing
# documents the topic. They must never count as coverage, and they sort below real content.
META_PREFIXES = ("kb-open-gaps", "kb-digest-")


class KB:
    """A directory of markdown documents, indexed for search.

    Args:
        root: documents directory (created on first write).
        index_path: SQLite index location; defaults to ``<root>/_meta/index.db``.
        token_file: file holding the write token; writes are disabled without it.
        reindex_interval: seconds between staleness checks (default 30).
        weights: (title, tags, hosts, body) BM25 weights.
    """

    def __init__(
        self,
        root: str | os.PathLike[str],
        index_path: str | os.PathLike[str] | None = None,
        token_file: str | os.PathLike[str] | None = None,
        reindex_interval: float = 30.0,
        weights: tuple[float, float, float, float] = (10.0, 5.0, 3.0, 1.0),
        query_log_buffer: bool = False,
    ) -> None:
        self.root = pathlib.Path(root).expanduser().resolve()
        self.meta = self.root / "_meta"
        self.index_path = pathlib.Path(index_path) if index_path else self.meta / "index.db"
        self.token_file = pathlib.Path(token_file) if token_file else self.meta / "token"
        self.reindex_interval = max(0.0, float(reindex_interval))
        self.weights = weights
        self._lock = threading.Lock()
        self._check_at = 0.0
        self._built = ""
        self._doctor_cache: tuple[tuple, list[str]] | None = None
        self._gaps_cache: tuple[tuple, dict] | None = None
        self._pruned_cache: tuple[tuple, list[dict]] | None = None
        self._db_pool: list[tuple[tuple, sqlite3.Connection]] = []
        self._db_pool_lock = threading.Lock()
        self._read_generation = 0
        self.query_log_buffer = bool(query_log_buffer)
        self._pending_queries: list[str] = []
        self._query_log_lock = threading.Lock()
        self._query_log_timer: threading.Timer | None = None
        if self.query_log_buffer:
            atexit.register(self.flush_queries)

    # ---------------------------------------------------------------- documents
    def _iter_paths(self):
        if not self.root.is_dir():
            return
        for p in sorted(self.root.rglob("*.md")):
            rel = p.relative_to(self.root)
            if p.name == "INDEX.md" or any(part in SKIP_DIRS for part in rel.parts[:-1]):
                continue
            try:
                resolved = p.resolve()
            except OSError:
                continue
            if not self._inside(resolved):
                continue
            yield p

    @staticmethod
    def _doc(p: pathlib.Path, raw: str, root: pathlib.Path) -> dict:
        fm, body = parse(raw)
        rel = p.relative_to(root)
        return {
            "id": fm.get("id") or p.stem,
            "title": fm.get("title") or p.stem,
            "updated": fm.get("updated") or "",
            "tags": [t.lower() for t in as_list(fm.get("tags"))],
            "keywords": [k.lower() for k in as_list(fm.get("keywords"))],
            "hosts": [h.lower() for h in as_list(fm.get("hosts"))],
            "domain": rel.parts[0] if len(rel.parts) > 1 else "",
            "path": str(rel),
            "size": p.stat().st_size,
            "body": body,
        }

    def load(self) -> list[dict]:
        """Read every document (the slow path; `search` uses the index)."""
        docs = []
        for p in self._iter_paths():
            try:
                raw = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            docs.append(self._doc(p, raw, self.root))
        return docs

    def _indexed_path(self, doc_id: str) -> pathlib.Path | None:
        """Resolve a frontmatter id from the SQLite docmeta map when an index exists."""
        if not self.index_path.exists():
            return None
        try:
            db = self._connect(self.index_path)
            try:
                row = db.execute("SELECT path FROM docmeta WHERE id=? LIMIT 1", (doc_id,)).fetchone()
            finally:
                db.close()
        except sqlite3.Error:
            return None
        if not row or not isinstance(row[0], str):
            return None
        p = (self.root / row[0]).resolve()
        if p.is_file() and p.suffix == ".md" and self._inside(p):
            return p
        return None

    def _find(self, doc_id: str) -> pathlib.Path | None:
        """Resolve a document id (frontmatter `id:` or relative path) to a file inside the root."""
        if not doc_id:
            return None
        candidate = (self.root / doc_id).resolve()
        if candidate.is_file() and candidate.suffix == ".md" and self._inside(candidate):
            return candidate
        indexed = self._indexed_path(doc_id)
        if indexed is not None:
            return indexed
        for p in self._iter_paths():
            if p.stem == doc_id or p.name == f"{doc_id}.md":
                return p
        # frontmatter id may differ from the filename: scan (ids are small, this is rare)
        for p in self._iter_paths():
            try:
                fm, _ = parse(p.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if str(fm.get("id") or "").strip() == doc_id:
                return p
        return None

    def _inside(self, path: pathlib.Path) -> bool:
        try:
            path.relative_to(self.root)
            return True
        except ValueError:
            return False

    def show(self, doc_id: str) -> dict | None:
        p = self._find(doc_id)
        if not p:
            return None
        try:
            raw = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        doc = self._doc(p, raw, self.root)
        doc["etag"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        return doc

    @staticmethod
    def _atomic_write(path: pathlib.Path, text: str) -> None:
        fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp",
                                        dir=str(path.parent))
        tmp = pathlib.Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink()

    def put(self, text: str, token: str | None = None, etag: str | None = None,
            path: str | None = None, dry_run: bool = False) -> dict:
        """Create/update one document. Requires the write token when one is configured."""
        if not self._authorised(token):
            return {"ok": False, "code": 403,
                    "error": "writes disabled (no token file) or bad token"}
        fm, _ = parse(text)
        doc_id = str(fm.get("id") or "").strip()
        if not doc_id:
            return {"ok": False, "code": 400, "error": "frontmatter needs an `id:`"}
        if not _ID_OK.match(doc_id):
            return {"ok": False, "code": 400,
                    "error": "id must match [A-Za-z0-9][A-Za-z0-9._-]{0,127}"}
        existing = self._find(doc_id)
        created = existing is None
        if existing is not None:
            dest = existing
        elif path:
            rel = pathlib.Path(str(path))
            if (rel.is_absolute() or ".." in rel.parts or not rel.parts
                    or rel.suffix != ".md"):
                return {"ok": False, "code": 400,
                        "error": "path must be a relative .md path inside the KB root"}
            dest = self.root / rel
            if dest.exists():
                return {"ok": False, "code": 409,
                        "error": "a different document already exists at that path"}
        else:
            dest = self.root / f"{doc_id}.md"
        if not self._inside(dest.resolve()):
            return {"ok": False, "code": 400, "error": "path escapes the KB root"}
        current = None
        if existing is not None:
            try:
                current = hashlib.sha256(
                    existing.read_text(encoding="utf-8", errors="replace").encode("utf-8")
                ).hexdigest()
            except OSError as exc:
                return {"ok": False, "code": 500, "error": str(exc)}
        if etag is not None and etag != current:
            return {"ok": False, "code": 409, "error": "etag mismatch",
                    "etag": current}
        if dry_run:
            return {"ok": True, "id": doc_id, "path": str(dest.relative_to(self.root)),
                    "created": created, "dry_run": True,
                    "etag": hashlib.sha256(text.encode("utf-8")).hexdigest()}
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            self._atomic_write(dest, text)
        except OSError as exc:
            return {"ok": False, "code": 500, "error": str(exc)}
        self.reindex(force=False)
        return {"ok": True, "id": doc_id, "path": str(dest.relative_to(self.root)),
                "created": created,
                "etag": hashlib.sha256(text.encode("utf-8")).hexdigest()}

    def delete(self, doc_id: str, token: str | None = None, reason: str = "") -> dict:
        """Remove one document. Requires the write token when one is configured.

        Every deletion is audited to `<root>/_meta/pruned.jsonl` (id, path, reason, ts) —
        the trace that makes a wrong delete recoverable from backups.
        """
        if not self._authorised(token):
            return {"ok": False, "code": 403, "error": "writes disabled (no token file) or bad token"}
        p = self._find(doc_id)
        if not p or not p.is_file():
            return {"ok": False, "code": 404, "error": f"not found: {doc_id}"}
        rel = str(p.relative_to(self.root))
        try:
            p.unlink()
        except OSError as exc:
            return {"ok": False, "code": 500, "error": str(exc)}
        self.reindex(force=False)
        self._audit_delete(doc_id, rel, reason)
        return {"ok": True, "id": doc_id, "path": rel}

    def _audit_delete(self, doc_id: str, rel: str, reason: str) -> None:
        try:
            self.meta.mkdir(parents=True, exist_ok=True)
            rec = {"id": doc_id, "path": rel, "reason": str(reason)[:500],
                   "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
            with open(self.meta / "pruned.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def pruned(self, limit: int = 50) -> list[dict]:
        """Recent deletions from the audit log, newest first."""
        path = self.meta / "pruned.jsonl"
        limit = max(1, int(limit))
        try:
            st = path.stat()
            state = (st.st_mtime_ns, st.st_size)
        except OSError:
            state = None
        key = (state, limit)
        if self._pruned_cache is not None and self._pruned_cache[0] == key:
            return list(self._pruned_cache[1])
        if state is None:
            return []
        try:
            lines = path.read_text(errors="replace").splitlines()
        except OSError:
            return []
        out = []
        for line in lines[-limit:]:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            out.append(rec)
        out.reverse()
        self._pruned_cache = (key, out)
        return out

    def _authorised(self, token: str | None) -> bool:
        try:
            want = self.token_file.read_text(encoding="utf-8").strip()
        except OSError:
            return False
        return bool(want and token and hmac.compare_digest(token, want))

    # ---------------------------------------------------------------- index
    def _signature(self) -> str:
        parts = []
        for p in self._iter_paths():
            try:
                st = p.stat()
            except OSError:
                continue
            parts.append(f"{p}:{st.st_mtime_ns}:{st.st_size}")
        return hashlib.sha1("\n".join(parts).encode()).hexdigest()

    def _connect(self, path: pathlib.Path, readonly: bool = True) -> sqlite3.Connection:
        if not readonly:
            return sqlite3.connect(path, timeout=5.0)
        key = (str(path), self._read_generation)
        db = None
        with self._db_pool_lock:
            for i, (pooled_key, conn) in enumerate(self._db_pool):
                if pooled_key == key:
                    db = conn
                    del self._db_pool[i]
                    break
        if db is None:
            db = sqlite3.connect(path, timeout=5.0)
            db.execute("PRAGMA query_only=1")
        return _PooledConnection(db, key, self)

    def _release_read(self, conn: sqlite3.Connection, key: tuple) -> None:
        with self._db_pool_lock:
            if key == (str(self.index_path), self._read_generation) and len(self._db_pool) < 8:
                self._db_pool.append((key, conn))
                return
        with contextlib.suppress(sqlite3.Error, OSError):
            conn.close()

    def _bump_read_generation(self) -> None:
        with self._db_pool_lock:
            self._read_generation += 1
            old = self._db_pool
            self._db_pool = []
        for _key, conn in old:
            with contextlib.suppress(sqlite3.Error, OSError):
                conn.close()

    @contextlib.contextmanager
    def _file_lock(self):
        """Serialize index rebuilds across processes sharing the same index path."""
        lock_path = self.index_path.with_name(self.index_path.name + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX)
            elif msvcrt is not None:  # pragma: no cover - Windows-only branch
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"\0")
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
            elif msvcrt is not None:  # pragma: no cover - Windows-only branch
                with contextlib.suppress(OSError):
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            os.close(fd)

    def reindex(self, force: bool = True) -> bool:
        """Rebuild atomically when the tree changed. Returns True when rewritten."""
        with self._lock:
            self.index_path.parent.mkdir(parents=True, exist_ok=True)
            with self._file_lock():
                sig = self._signature()
                if not force and self._signature_matches(sig):
                    self._check_at = time.time()
                    return False
                if not force:
                    built = self._try_incremental(sig)
                    if built is not None:
                        self._check_at, self._built = time.time(), built
                        self._bump_read_generation()
                        return True
                fd, tmp_name = tempfile.mkstemp(prefix=self.index_path.name + ".",
                                                suffix=".tmp", dir=str(self.index_path.parent))
                os.close(fd)
                tmp = pathlib.Path(tmp_name)
                try:
                    db = sqlite3.connect(tmp)
                    try:
                        db.execute("PRAGMA journal_mode=OFF")
                        db.execute("PRAGMA synchronous=OFF")
                        db.execute("PRAGMA temp_store=MEMORY")
                        db.execute(
                            "CREATE VIRTUAL TABLE docs USING fts5(id UNINDEXED, title, tags, hosts, body,"
                            " tokenize=\"porter unicode61 remove_diacritics 2\")"
                        )
                        db.execute(
                            "CREATE TABLE docmeta(id TEXT PRIMARY KEY, title TEXT, updated TEXT, domain TEXT,"
                            " path TEXT, tags TEXT, hosts TEXT, tags_json TEXT, hosts_json TEXT,"
                            " size_bytes INTEGER)"
                        )
                        db.execute(
                            "CREATE TABLE docstat(path TEXT PRIMARY KEY, id TEXT, mtime_ns INTEGER, size INTEGER)"
                        )
                        db.execute("CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT)")
                        docs = self.load()
                        for d in docs:
                            db.execute(
                                "INSERT INTO docs(id,title,tags,hosts,body) VALUES (?,?,?,?,?)",
                                (d["id"], d["title"], " ".join(d["tags"] + d["keywords"]),
                                 " ".join(d["hosts"]), d["body"]),
                            )
                            db.execute(
                                "INSERT OR REPLACE INTO docmeta VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (d["id"], d["title"], d["updated"], d["domain"], d["path"],
                                 " ".join(d["tags"]), " ".join(d["hosts"]),
                                 json.dumps(d["tags"], ensure_ascii=False),
                                 json.dumps(d["hosts"], ensure_ascii=False), d.get("size", 0)),
                            )
                            try:
                                st = (self.root / d["path"]).stat()
                            except OSError:
                                st = None
                            db.execute(
                                "INSERT OR REPLACE INTO docstat VALUES (?,?,?,?)",
                                (d["path"], d["id"], st.st_mtime_ns if st else 0,
                                 st.st_size if st else d.get("size", 0)),
                            )
                        built = time.strftime("%Y-%m-%dT%H:%M:%S")
                        db.execute("INSERT INTO meta VALUES('sig',?)", (sig,))
                        db.execute("INSERT INTO meta VALUES('built',?)", (built,))
                        db.execute("INSERT INTO meta VALUES('schema',?)", (INDEX_VERSION,))
                        db.commit()
                    finally:
                        db.close()
                    os.replace(tmp, self.index_path)
                finally:
                    with contextlib.suppress(OSError):
                        tmp.unlink()
                self._check_at, self._built = time.time(), built
                self._bump_read_generation()
                return True

    def _try_incremental(self, sig: str) -> str | None:
        """Update changed documents in the existing index; return built time or None for full rebuild."""
        if not self._index_usable():
            return None
        current: dict[str, tuple[int, int]] = {}
        for p in self._iter_paths():
            rel = str(p.relative_to(self.root))
            try:
                st = p.stat()
            except OSError:
                continue
            current[rel] = (st.st_mtime_ns, st.st_size)
        try:
            db = sqlite3.connect(self.index_path, timeout=5.0)
        except sqlite3.Error:
            return None
        try:
            try:
                old_rows = db.execute(
                    "SELECT path, id, mtime_ns, size FROM docstat").fetchall()
            except sqlite3.Error:
                return None
            old = {row[0]: (row[1], row[2], row[3]) for row in old_rows}
            if len({v[0] for v in old.values()}) != len(old):
                return None
            removed = [path for path in old if path not in current]
            changed = [path for path in current
                       if path not in old or old[path][1] != current[path][0]
                       or old[path][2] != current[path][1]]
            newdocs = {}
            for rel in changed:
                p = self.root / rel
                try:
                    raw = p.read_text(encoding="utf-8", errors="replace")
                    newdocs[rel] = self._doc(p, raw, self.root)
                except OSError:
                    continue
            if not removed and not newdocs:
                return None
            ids = [old[path][0] for path in current
                   if path in old and path not in newdocs]
            ids += [d["id"] for d in newdocs.values()]
            if len(ids) != len(set(ids)):
                return None
            try:
                db.execute("BEGIN")
                for path in removed:
                    old_id = old[path][0]
                    db.execute("DELETE FROM docs WHERE id=?", (old_id,))
                    db.execute("DELETE FROM docmeta WHERE id=?", (old_id,))
                    db.execute("DELETE FROM docstat WHERE path=?", (path,))
                for path, d in newdocs.items():
                    if path in old:
                        old_id = old[path][0]
                        db.execute("DELETE FROM docs WHERE id=?", (old_id,))
                        db.execute("DELETE FROM docmeta WHERE id=?", (old_id,))
                        db.execute("DELETE FROM docstat WHERE path=?", (path,))
                    db.execute(
                        "INSERT INTO docs(id,title,tags,hosts,body) VALUES (?,?,?,?,?)",
                        (d["id"], d["title"], " ".join(d["tags"] + d["keywords"]),
                         " ".join(d["hosts"]), d["body"]),
                    )
                    db.execute(
                        "INSERT OR REPLACE INTO docmeta VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (d["id"], d["title"], d["updated"], d["domain"], d["path"],
                         " ".join(d["tags"]), " ".join(d["hosts"]),
                         json.dumps(d["tags"], ensure_ascii=False),
                         json.dumps(d["hosts"], ensure_ascii=False), d.get("size", 0)),
                    )
                    db.execute(
                        "INSERT OR REPLACE INTO docstat VALUES (?,?,?,?)",
                        (path, d["id"], current[path][0], current[path][1]),
                    )
                built = time.strftime("%Y-%m-%dT%H:%M:%S")
                db.execute("INSERT OR REPLACE INTO meta VALUES('sig',?)", (sig,))
                db.execute("INSERT OR REPLACE INTO meta VALUES('built',?)", (built,))
                db.execute("INSERT OR REPLACE INTO meta VALUES('schema',?)", (INDEX_VERSION,))
                db.commit()
            except sqlite3.Error:
                db.rollback()
                return None
            return built
        finally:
            db.close()

    def _signature_matches(self, sig: str) -> bool:
        if not self.index_path.exists():
            return False
        try:
            db = self._connect(self.index_path)
            try:
                rows = dict(db.execute(
                    "SELECT k, v FROM meta WHERE k IN ('sig', 'schema')").fetchall())
            finally:
                db.close()
            return bool(rows.get("sig") == sig and rows.get("schema") == INDEX_VERSION)
        except sqlite3.Error:
            return False

    def _index_usable(self) -> bool:
        if not self.index_path.exists():
            return False
        try:
            db = self._connect(self.index_path)
            try:
                row = db.execute("SELECT v FROM meta WHERE k='schema'").fetchone()
            finally:
                db.close()
            return bool(row and row[0] == INDEX_VERSION)
        except sqlite3.Error:
            return False

    def _maybe_reindex(self) -> None:
        if time.time() - self._check_at < self.reindex_interval:
            return
        try:
            self.reindex(force=False)
        except (OSError, sqlite3.Error):
            self._check_at = time.time()

    # ---------------------------------------------------------------- search
    @staticmethod
    def _fts(terms: list[str], op: str = "AND") -> str:
        """FTS5 match expression. Space-joined terms are AND; op="OR" relaxes it."""
        return (" " if op == "AND" else " OR ").join('"' + t.replace('"', '""') + '"' for t in terms)

    def search(
        self,
        query: str,
        limit: int = 10,
        tags: list[str] | None = None,
        domain: str | None = None,
        log: bool = True,
        relax: bool = True,
        host: str | None = None,
        offset: int = 0,
    ) -> dict:
        """Ranked search over the index. Returns {"hits": [...], "n": N, "query": q}.

        FTS5 reads space-joined terms as AND, so a multi-term question misses documents
        that cover most but not all of them. ``relax`` retries with OR when AND matched
        nothing outside the meta docs; pass ``relax=False`` when measuring coverage, so
        a single-term overlap is not counted as an answer.
        """
        terms = [t for t in re.split(r"\s+", (query or "").strip().lower()) if t]
        limit = max(0, int(limit))
        offset = max(0, int(offset))
        if not terms:
            return {"query": query, "hits": [], "n": 0, "returned": 0,
                    "offset": offset, "next_offset": None, "relaxed": False}
        self._maybe_reindex()
        w = self.weights
        where, extra = "", []
        if domain:
            where += " AND m.domain = ?"
            extra.append(str(domain))
        tags = [str(t).lower() for t in (tags or []) if str(t).strip()]
        if tags:
            where += " AND (" + " OR ".join(
                "instr(' ' || m.tags || ' ', ?) > 0" for _ in tags) + ")"
            extra.extend(" " + t + " " for t in tags)
        if host:
            where += " AND instr(' ' || m.hosts || ' ', ?) > 0"
            extra.append(" " + str(host).lower() + " ")
        fetch_limit = max(200, offset + limit)
        sql = (
            "SELECT d.id, d.title, m.updated, m.domain, m.tags, m.path,"
            " bm25(docs, ?, ?, ?, ?)"
            " FROM docs d JOIN docmeta m ON m.id = d.id WHERE docs MATCH ?" + where +
            f" ORDER BY bm25(docs, ?, ?, ?, ?) LIMIT {fetch_limit}"
        )
        count_sql = ("SELECT count(*) FROM docs d JOIN docmeta m ON m.id = d.id"
                     " WHERE docs MATCH ?" + where)
        params = (w[0], w[1], w[2], w[3], self._fts(terms)) + tuple(extra) + (w[0], w[1], w[2], w[3])
        rows: list = []
        exact_n = None
        relaxed = False
        match_expr = None
        if self.index_path.exists():
            try:
                db = self._connect(self.index_path)
                try:
                    match_expr = self._fts(terms)
                    rows = db.execute(sql, params).fetchall()
                    covered = any(not str(r[0]).startswith(META_PREFIXES) for r in rows)
                    if relax and len(terms) > 1 and not covered:
                        # OR retry; bm25 still ranks docs matching more terms higher.
                        match_expr = self._fts(terms, "OR")
                        relaxed = True
                        rows = db.execute(
                            sql, params[:4] + (match_expr,) + params[5:]).fetchall()
                    if len(rows) >= fetch_limit:
                        # Count with the expression that actually produced the rows,
                        # otherwise the total contradicts the hits on the relaxed path.
                        exact_n = db.execute(count_sql, (match_expr,) + tuple(extra)).fetchone()[0]
                finally:
                    db.close()
            except (OSError, sqlite3.Error):
                rows = []
        now = time.time()
        hits = []
        for doc_id, title, updated, dom, _tg, path, score in rows:
            adj = score
            try:
                age = max(0.0, (now - time.mktime(time.strptime(updated, "%Y-%m-%d"))) / 86400.0)
                adj = score * (1.0 + 0.10 * math.exp(-age / 90.0))
            except (ValueError, TypeError):
                pass
            hits.append({
                "score": round(-adj, 3),
                "id": doc_id,
                "title": title or doc_id,
                "updated": updated or "",
                "domain": dom or "",
                "path": path,
                "snippet": "",
            })
        # Meta docs (gap lists, digests) go last: they quote queries verbatim and would
        # otherwise lead the results for the very topic they say is undocumented.
        hits.sort(key=lambda h: (h["id"].startswith(META_PREFIXES), -h["score"], h["id"]))
        n = len(hits) if exact_n is None else exact_n
        window = hits[offset:offset + limit]
        if window and match_expr:
            snippets = self._snippets([h["id"] for h in window], match_expr)
            for hit in window:
                hit["snippet"] = snippets.get(hit["id"], "")
        next_offset = offset + len(window) if offset + len(window) < n else None
        out = {"query": query, "hits": window, "n": n, "returned": len(window),
               "offset": offset, "next_offset": next_offset, "relaxed": relaxed}
        if log:
            self._log_query(query, out)
        return out

    def _snippets(self, ids: list[str], match_expr: str) -> dict[str, str]:
        """Compute FTS snippets only for the returned window, not every ranked candidate."""
        if not ids or not match_expr or not self.index_path.exists():
            return {}
        try:
            db = self._connect(self.index_path)
            try:
                placeholders = ",".join("?" for _ in ids)
                rows = db.execute(
                    "SELECT d.id, snippet(docs, 4, '', '', '…', 12) FROM docs d"
                    " WHERE docs MATCH ? AND d.id IN (" + placeholders + ")",
                    (match_expr, *ids)).fetchall()
            finally:
                db.close()
        except (OSError, sqlite3.Error):
            return {}
        return {str(ident): (snip or "").strip() for ident, snip in rows}

    def list(self, tag: str | None = None, domain: str | None = None) -> list[dict]:
        if self.index_path.exists():
            self._maybe_reindex()
            if self._index_usable():
                try:
                    db = self._connect(self.index_path)
                    try:
                        rows = db.execute(
                            "SELECT id, title, updated, domain, path, tags_json"
                            " FROM docmeta ORDER BY path").fetchall()
                    finally:
                        db.close()
                    docs = []
                    for ident, title, updated, dom, path, tags_raw in rows:
                        try:
                            tags = json.loads(tags_raw or "[]")
                        except (TypeError, ValueError):
                            tags = []
                        docs.append({"id": ident, "title": title, "updated": updated,
                                     "domain": dom, "path": path, "tags": tags})
                    if tag:
                        docs = [d for d in docs if tag.lower() in d["tags"]]
                    if domain:
                        docs = [d for d in docs if d["domain"] == domain]
                    return docs
                except sqlite3.Error:
                    pass
        docs = self.load()
        if tag:
            docs = [d for d in docs if tag.lower() in d["tags"]]
        if domain:
            docs = [d for d in docs if d["domain"] == domain]
        return [{"id": d["id"], "title": d["title"], "updated": d["updated"],
                 "domain": d["domain"], "path": d["path"], "tags": d["tags"]} for d in docs]

    def count(self) -> int:
        if self.index_path.exists():
            self._maybe_reindex()
            if self._index_usable():
                try:
                    db = self._connect(self.index_path)
                    try:
                        return int(db.execute("SELECT count(*) FROM docmeta").fetchone()[0])
                    finally:
                        db.close()
                except sqlite3.Error:
                    pass
        return len(self.load())

    # ---------------------------------------------------------------- query log
    @staticmethod
    def _rotate(path: pathlib.Path, limit: int = 5 * 1024 * 1024) -> None:
        with contextlib.suppress(OSError):
            if path.exists() and path.stat().st_size > limit:
                path.replace(path.with_name(path.name + ".1"))

    def _log_query(self, query: str, out: dict) -> None:
        try:
            rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                   "q": str(query)[:MAX_LOGGED_QUERY], "n": out["n"],
                   "top": [h["id"] for h in out["hits"][:3]]}
            line = json.dumps(rec, ensure_ascii=False) + "\n"
        except (TypeError, ValueError):
            pass
        else:
            if not self.query_log_buffer:
                self._write_query_lines([line])
                return
            start_timer = False
            timer = None
            with self._query_log_lock:
                self._pending_queries.append(line)
                if len(self._pending_queries) >= 100:
                    flush_now = True
                else:
                    flush_now = False
                    if self._query_log_timer is None:
                        timer = threading.Timer(1.0, self._timer_flush_queries)
                        timer.daemon = True
                        self._query_log_timer = timer
                        start_timer = True
            if flush_now:
                self.flush_queries()
            elif start_timer and timer is not None:
                timer.start()

    def _write_query_lines(self, lines: list[str]) -> None:
        try:
            self.meta.mkdir(parents=True, exist_ok=True)
            self._rotate(self.meta / "queries.jsonl")
            with open(self.meta / "queries.jsonl", "a", encoding="utf-8") as fh:
                fh.writelines(lines)
        except OSError:
            pass

    def _timer_flush_queries(self) -> None:
        with self._query_log_lock:
            self._query_log_timer = None
        self.flush_queries()

    def flush_queries(self) -> None:
        """Flush any buffered query-log records (no-op unless query_log_buffer=True)."""
        with self._query_log_lock:
            lines = self._pending_queries
            self._pending_queries = []
            timer = self._query_log_timer
            self._query_log_timer = None
        if timer is not None:
            timer.cancel()
        if lines:
            self._write_query_lines(lines)

    def gaps(self, days: int = 7, limit: int = 30) -> dict:
        """Queries that matched nothing (documentation gaps) and frequent queries."""
        limit = max(0, int(limit))
        path = self.meta / "queries.jsonl"
        try:
            st = path.stat()
            state = (st.st_mtime_ns, st.st_size)
        except OSError:
            state = None
        now = time.time()
        key = (state, days, limit, int(now // 60))
        if self._gaps_cache is not None and self._gaps_cache[0] == key:
            return self._gaps_cache[1]
        cutoff = now - max(0, days) * 86400
        misses: dict[str, int] = {}
        frequent: dict[str, int] = {}
        if path.exists():
            try:
                lines = path.read_text(errors="replace").splitlines()
            except OSError:
                lines = []
            for line in lines:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                q = str(rec.get("q") or "").strip().lower()
                if not q:
                    continue
                try:
                    ts = time.mktime(time.strptime(str(rec.get("ts", ""))[:19], "%Y-%m-%dT%H:%M:%S"))
                except ValueError:
                    ts = time.time()
                if ts < cutoff:
                    continue
                frequent[q] = frequent.get(q, 0) + 1
                if not rec.get("n"):
                    misses[q] = misses.get(q, 0) + 1
        out = {
            "days": days,
            "misses": sorted(((c, q) for q, c in misses.items()), reverse=True)[:limit],
            "frequent": sorted(((c, q) for q, c in frequent.items()), reverse=True)[:limit],
            "limit": limit,
        }
        self._gaps_cache = (key, out)
        return out

    def stats(self) -> dict:
        if self.index_path.exists():
            self._maybe_reindex()
            if self._index_usable():
                try:
                    db = self._connect(self.index_path)
                    try:
                        rows = db.execute(
                            "SELECT domain, tags_json, size_bytes FROM docmeta").fetchall()
                        meta = dict(db.execute(
                            "SELECT k, v FROM meta WHERE k IN ('built', 'schema')").fetchall())
                    finally:
                        db.close()
                    docs_count = len(rows)
                    total_bytes = sum(int(row[2] or 0) for row in rows)
                    domains = sorted({row[0] for row in rows if row[0]})
                    tags = set()
                    for _domain, tags_raw, _size in rows:
                        try:
                            tags.update(json.loads(tags_raw or "[]"))
                        except (TypeError, ValueError):
                            continue
                    queries = self._count_lines(self.meta / "queries.jsonl")
                    pruned = self._count_lines(self.meta / "pruned.jsonl")
                    return {
                        "docs": docs_count, "bytes": total_bytes,
                        "queries": queries, "pruned": pruned,
                        "root": str(self.root), "index": str(self.index_path),
                        "index_exists": self.index_path.exists(),
                        "writes_enabled": self._write_enabled(),
                        "built": self._built or meta.get("built", ""),
                        "domains": domains, "tags": sorted(tags),
                    }
                except sqlite3.Error:
                    pass
        docs = self.load()
        built = self._built
        if not built and self.index_path.exists():
            with contextlib.suppress(sqlite3.Error, OSError):
                db = self._connect(self.index_path)
                try:
                    row = db.execute("SELECT v FROM meta WHERE k='built'").fetchone()
                finally:
                    db.close()
                built = row[0] if row else ""
        total_bytes = 0
        for p in self._iter_paths():
            with contextlib.suppress(OSError):
                total_bytes += p.stat().st_size
        queries = self._count_lines(self.meta / "queries.jsonl")
        pruned = self._count_lines(self.meta / "pruned.jsonl")
        return {
            "docs": len(docs),
            "bytes": total_bytes,
            "queries": queries,
            "pruned": pruned,
            "root": str(self.root),
            "index": str(self.index_path),
            "index_exists": self.index_path.exists(),
            "writes_enabled": self._write_enabled(),
            "built": built,
            "domains": sorted({d["domain"] for d in docs if d["domain"]}),
            "tags": sorted({t for d in docs for t in d["tags"]}),
        }

    def _write_enabled(self) -> bool:
        try:
            return bool(self.token_file.read_text(encoding="utf-8").strip())
        except OSError:
            return False

    @staticmethod
    def _count_lines(path: pathlib.Path) -> int:
        try:
            with open(path, "rb") as fh:
                return sum(1 for line in fh if line.strip())
        except OSError:
            return 0

    def doctor(self) -> list[str]:
        """Problems a human should fix: duplicate ids, unsafe ids, secret-looking lines."""
        key = self._doctor_key()
        with self._lock:
            if self._doctor_cache is not None and self._doctor_cache[0] == key:
                return list(self._doctor_cache[1])
        problems = []
        seen: dict[str, str] = {}
        for d in self.load():
            if not _ID_OK.match(d["id"]):
                problems.append(f"unsafe id {d['id']!r} in {d['path']} (allowed: A-Za-z0-9._-)")
            if d["id"] in seen:
                problems.append(f"duplicate id {d['id']!r}: {seen[d['id']]} and {d['path']}")
            seen[d["id"]] = d["path"]
            for line in d["body"].splitlines():
                if _SECRETISH.search(line):
                    problems.append(f"possible secret in {d['path']}: {line.strip()[:60]}")
                    break
        with self._lock:
            self._doctor_cache = (key, problems)
        return problems

    def _doctor_key(self):
        # An up-to-date index already holds a cheap source signature; only stat files when
        # there is no usable index (or the lazy interval has not run yet).
        if self.index_path.exists():
            self._maybe_reindex()
            if self._index_usable():
                try:
                    db = self._connect(self.index_path)
                    try:
                        row = db.execute("SELECT v FROM meta WHERE k='sig'").fetchone()
                    finally:
                        db.close()
                    if row and row[0]:
                        return ("index", row[0])
                except sqlite3.Error:
                    pass
        return ("files", self._signature())
