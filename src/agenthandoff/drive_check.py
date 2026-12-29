"""Check a desktop Drive copy against the saved manifest and that binding's receipt.

This operation cannot verify the account, sharing permissions or server-side upload.
It neither republishes files nor promotes desktop observations into new receipts.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from . import drive, store


@dataclass(frozen=True)
class Check:
    matched: int
    changed: int
    missing: int
    pending: int


def _snapshot(project: dict, binding: str) -> tuple[dict, dict]:
    path = store.location(project) / "state.sqlite3"
    drive._directory(path.parent)
    drive._plain(path)
    # Never open the normal read/write schema helper, or trust a stale WAL snapshot.
    for suffix in ("-wal", "-journal"):
        try:
            if drive._plain(path.with_name(path.name + suffix)).st_size:
                raise store.Blocked("resync")
        except FileNotFoundError:
            pass
    uri = path.as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        options = project.get("last", {}).get("options")
        if (options and options != store.meta(db, "options")) or db.execute(
            "SELECT 1 FROM files WHERE materialized IS NOT 1"
        ).fetchone():
            raise store.Blocked("resync")
        files = dict(db.execute("SELECT path,sha FROM files ORDER BY path"))
        receipt = dict(db.execute("SELECT path,sha FROM remote WHERE binding=?", (binding,)))
    if not files:
        raise store.Blocked("resync")
    drive._validate(files)
    drive._validate(receipt)
    return files, receipt


def check(project: dict, account: dict, notify) -> Check:
    """Classify current files only. Historical or unrelated paths are never opened."""
    store.validate(project)
    slug = project["slug"]
    drive._component(slug)
    root, binding = Path(account["root"]), account["binding"]
    local = store.location(project) / "memory"
    if local.is_relative_to(root) or root.is_relative_to(local):
        raise drive.DriveError("unsafe")
    files, receipt = _snapshot(project, binding)
    base = root / "AgentHandoff"
    try:
        folder = drive._target(base, binding, slug, create=False)
    except FileNotFoundError:
        # A freshly bound root has no project folder. Never create one during a check.
        if receipt or drive._binding(base) != binding:
            raise
        drive._directory(base / "Projects")
        if (base / "Projects" / slug).exists():
            raise
        notify(len(files), len(files), "")
        return Check(0, 0, 0, len(files))

    matched = changed = missing = pending = 0
    for i, (name, expected) in enumerate(files.items(), 1):
        notify(i, len(files), "")
        drive._target(base, binding, slug, create=False)
        dest = folder / name
        try:
            drive._directory(dest.parent)
            actual = drive._hash(dest)
        except FileNotFoundError:
            actual = None
        previous = receipt.get(name)
        if actual == expected == previous:
            matched += 1
        elif actual is None and previous is not None:
            missing += 1
        elif actual == expected or actual == previous:
            pending += 1
        else:
            changed += 1
    drive._target(base, binding, slug, create=False)
    return Check(matched, changed, missing, pending)
