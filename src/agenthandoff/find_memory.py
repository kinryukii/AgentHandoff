"""Literal, read-only search of the project's published-to-disk Markdown snapshot."""

from __future__ import annotations

import os
import re
import sqlite3
import stat
from contextlib import closing
from dataclasses import dataclass
from io import StringIO
from pathlib import Path

from . import engine, memory, store

_MAX_FILE = 8 * 1024**2  # Same per-file limit as engine.preview.
_MAX_HITS = 100
_DOCUMENT = re.compile(
    r"(?:(?:START_HERE|"
    + "|".join(memory.PAGES)
    + r"|Daily/[0-9]{4}-[0-9]{2}-[0-9]{2})(?:-[0-9]{3,})?"
    r"|Conversations/(?:Codex|Claude|Imports)/[0-9a-f]{24}-[0-9]{3,}"
    r"|Reports/[0-9a-f]{20}|CodeChanges/GIT)\.md"
)


@dataclass(frozen=True)
class Hit:
    file: str
    line: int
    excerpt: str
    session_id: str = ""


def _ordinary(path: Path):
    store.check_path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise store.Blocked("unsafe")
    return info


def _read(path: Path, sha: str) -> str:
    info = _ordinary(path)
    if info.st_size > _MAX_FILE:
        raise store.Blocked("unsafe")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(info, opened) or opened.st_nlink != 1:
            raise store.Blocked("unsafe")
        data = stream.read(_MAX_FILE + 1)
    if len(data) != info.st_size or store.digest(data) != sha:
        raise store.Blocked("resync")
    return data.decode("utf8")


def _snippet(line: str, match: re.Match) -> str:
    start = max(0, match.start() - 54)
    end = start + 220
    return ("…" if start else "") + line[start:end].strip() + ("…" if end < len(line) else "")


def search(project: dict, query: str, limit: int = 100) -> list[Hit]:
    """Return 1-based lines of verified Markdown only. Never build or migrate an index."""
    query = query.strip()
    if not query or limit <= 0:
        return []
    if len(query) > 160:
        raise store.Blocked("invalid")
    match = re.compile(re.escape(query), re.IGNORECASE)
    store.validate(project)
    root = store.location(project)
    path = root / "state.sqlite3"
    results = []
    try:
        _ordinary(path)
        # immutable avoids creating SQLite sidecars. Reject potentially stale snapshots.
        for suffix in ("-journal", "-wal"):
            sidecar = path.with_name(path.name + suffix)
            store.check_path(sidecar)
            if sidecar.exists() and _ordinary(sidecar).st_size:
                raise store.Blocked("resync")
        uri = path.as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            lang = store.meta(db, "lang")
            options = store.meta(db, "options")
            if (
                not lang
                or options != engine.fingerprint(project, lang)
                or project.get("last", {}).get("options", options) != options
                or db.execute("SELECT 1 FROM files WHERE materialized IS NOT 1").fetchone()
            ):
                raise store.Blocked("resync")
            for name, sha in db.execute("SELECT path,sha FROM files ORDER BY path"):
                if not _DOCUMENT.fullmatch(name):
                    continue
                text = _read(store.target(root / "memory", name), sha)
                for number, line in enumerate(StringIO(text), 1):
                    found = match.search(line)
                    if found:
                        results.append(Hit(name, number, _snippet(line, found)))
                        if len(results) >= min(limit, _MAX_HITS):
                            return results
    except (sqlite3.Error, FileNotFoundError, UnicodeError) as exc:
        raise store.Blocked("resync") from exc
    return results
