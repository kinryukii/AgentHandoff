"""Local profile and per-project database. Never add these files to a repository."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from .privacy import clean


class Blocked(Exception):
    """Only short, localizable codes should cross the GUI boundary."""


def home() -> Path:
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "AgentHandoff"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/AgentHandoff"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "AgentHandoff"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_path(path: Path) -> None:
    if not path.is_absolute() or ".." in path.parts:
        raise Blocked("unsafe")
    for p in (*reversed(path.parents), path):
        try:
            st = p.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 1024:
            raise Blocked("unsafe")


def target(root: Path, relative: str) -> Path:
    path = PurePosixPath(relative)
    if (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in relative
        or ":" in relative
        or path.suffix not in (".md", ".json")
        or path.as_posix() != relative
    ):
        raise Blocked("unsafe")
    dest = root / path
    check_path(dest)
    return dest


def atomic(path: Path, data: bytes):
    check_path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
        except Exception:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        for attempt in range(3):
            try:
                os.replace(temp, path)
                break
            except PermissionError:
                if attempt == 2:
                    raise
                time.sleep(0.12 * (attempt + 1))
    finally:
        temp.unlink(missing_ok=True)


def new_project(path: Path, name: str) -> dict:
    path = path.absolute()
    check_path(path)
    name = name.strip()
    if (
        not path.is_dir()
        or path == path.parent
        or path == Path.home()
        or path.is_relative_to(home())
        or home().is_relative_to(path)
        or not 1 <= len(name) <= 56
        or not re.fullmatch(r"[\w .()-]+", name)
        or clean(name) != name
    ):
        raise Blocked("invalid")
    if any(
        (p / ".agenthandoff.json").exists()
        or (p.name == "AgentHandoff" and (p / "Projects").exists())
        for p in (path, *path.parents)
    ):
        raise Blocked("unsafe")
    project_id = digest(os.fsencode(os.path.normcase(str(path.resolve()))))[:16]
    info = path.stat()
    return {
        "slug": "project-" + project_id,
        "path": str(path),
        "name": name,
        "identity": [info.st_dev, info.st_ino],
        "agents": ["Codex", "Claude Code", "Import"],
        "imports": [],
        "reports": [],
        "git": True,
        "progress": True,
        "note": "",
        "last": {},
    }


def location(project: dict) -> Path:
    if not re.fullmatch("project-[a-f0-9]{16}", project["slug"]):
        raise Blocked("invalid")
    return home() / "projects" / project["slug"]


def validate(project):
    root = Path(project["path"])
    current = new_project(root, project["name"])
    if project["slug"] != current["slug"] or current["identity"] != project["identity"]:
        raise Blocked("unsafe")


def load() -> dict:
    path = home() / "preferences.json"
    check_path(path)
    if not path.is_file():
        return {"projects": [], "index": 0, "drive": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save(settings: dict):
    atomic(
        home() / "preferences.json",
        json.dumps(settings, ensure_ascii=False, indent=2).encode("utf-8"),
    )


@contextmanager
def database(project: dict):
    folder = location(project)
    path = folder / "state.sqlite3"
    check_path(path)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=1)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA cache_size=-3072")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS events(sid TEXT, agent TEXT, stamp TEXT, role TEXT,
                text TEXT, hash TEXT PRIMARY KEY);
            CREATE INDEX IF NOT EXISTS chronological ON events(sid,stamp);
            CREATE INDEX IF NOT EXISTS timeline ON events(stamp);
            CREATE TABLE IF NOT EXISTS sources(key TEXT PRIMARY KEY, size INTEGER,
                mtime INTEGER, cursor TEXT);
            CREATE TABLE IF NOT EXISTS reports(path TEXT PRIMARY KEY, title TEXT, stamp TEXT);
            CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, sha TEXT, size INTEGER, body BLOB,
                materialized INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS remote(binding TEXT, path TEXT, sha TEXT,
                PRIMARY KEY(binding,path));
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, val TEXT);
        """)
        with db:
            yield db
    finally:
        db.close()


def meta(db, key, value=None):
    if value is None:
        row = db.execute("SELECT val FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else ""
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, value))
