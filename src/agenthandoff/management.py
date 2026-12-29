"""Local storage jobs. Session archives never enter the project or publication manifest."""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import sqlite3
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from . import inventory, store
from .vault import Vault

GB = 1_000_000_000
BUDGET = 10 * GB


def level(used):
    return sum(used >= boundary for boundary in (8 * GB, 9 * GB, 95 * GB // 10, BUDGET))


def codex_home():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def archive_root():
    # Dedicated local storage, never under the project memory folder.
    if os.name == "nt":
        return Path("D:/AgentHandoff-Storage")
    return store.home() / "private-archive"


def vault(config, cwd=None):
    root = archive_root()
    home = codex_home()
    store.check_path(root)
    if os.name == "nt" and ctypes.windll.kernel32.GetDriveTypeW(root.anchor) != 3:
        raise store.Blocked("unsafe")
    paths = [store.home() / "projects", *[Path(p["path"]) for p in config["projects"]]]
    if account := config.get("drive"):
        paths.append(Path(account["root"]))
    for path in paths:
        if not path.is_absolute() or ".." in path.parts:
            raise store.Blocked("unsafe")
        if path.is_relative_to(root) or root.is_relative_to(path):
            raise store.Blocked("unsafe")
    return Vault(root, home, allowed_cwd=cwd)


def allowed(s):
    return bool(
        not s.protected
        and s.kind == "main"
        and s.cwd
        and not s.branch
        and Path(s.cwd).is_absolute()
        and ".." not in Path(s.cwd).parts
        and time.time() - s.mtime >= 86400
    )


def trends(used, today=None):
    """Keep totals only. Missing samples are unknown, never interpolated."""
    today = today or date.today()
    path = store.home() / "storage-samples.json"
    store.check_path(path)
    if path.exists():
        if path.stat().st_nlink != 1 or path.stat().st_size > 64 * 1024:
            raise store.Blocked("unsafe")
        data = json.loads(path.read_text(encoding="utf8"))
        if not isinstance(data, dict) or not all(type(n) is int and n >= 0 for n in data.values()):
            raise store.Blocked("invalid")
    else:
        data = {}
    data[today.isoformat()] = used
    data = {k: v for k, v in data.items() if 0 <= (today - date.fromisoformat(k)).days <= 90}
    store.atomic(path, json.dumps(data).encode())
    return tuple(
        used - data[k] if (k := (today - timedelta(days=d)).isoformat()) in data else None
        for d in (7, 30)
    )


@dataclass
class Overview:
    report: inventory.Report
    growth: tuple
    free: int | None
    catalog: list | None
    current: set
    sample_error: bool = False


def inspect(config, notify):
    notify(0, 0, "")
    r = inventory.scan(codex_home(), extra_roots=inventory.runtime_roots())
    notify(0, 0, "")
    view = Overview(r, (None, None), None, None, set())
    if not r.errors:
        try:
            view.growth = trends(r.total)
        except (OSError, ValueError, store.Blocked):
            view.sample_error = True
    try:
        v = vault(config)
        view.free = shutil.disk_usage(v.root if v.root.exists() else v.root.anchor).free
        view.catalog = v.entries()
        archived = {e.session_id for e in view.catalog}
        for s in r.sessions:
            if s.session_id in archived and allowed(s):
                notify(0, 0, "")
                if vault(config, s.cwd).current(s.path):
                    view.current.add(s.session_id)
    except InterruptedError:
        raise
    except (OSError, sqlite3.Error, ValueError, store.Blocked):
        view.catalog = None
        view.current.clear()
    return view


def save_selected(config, selected, notify):
    """Recheck eligibility after confirmation. New or changed rows require a new selection."""
    notify(0, len(selected), "")
    live = inventory.scan(codex_home())
    latest = {s.path: s for s in live.sessions}
    saved = skipped = failed = 0
    for i, s in enumerate(selected):
        notify(i, len(selected), "")
        if live.errors or latest.get(s.path) != s or not allowed(s):
            failed += 1
            continue
        try:
            v = vault(config, s.cwd)
            if v.current(s.path):
                skipped += 1
            else:
                v.save(s.path, expected=s.stamp)
                saved += 1
        except InterruptedError:
            raise
        except (OSError, store.Blocked, ValueError, sqlite3.Error):
            failed += 1
    notify(len(selected), len(selected), "")
    return saved, skipped, failed


def verify_entries(config, entries, notify):
    v = vault(config)
    passed = set()
    for i, e in enumerate(entries):
        notify(i, len(entries), "")
        try:
            if v.verify(e.key):
                passed.add(e.key)
        except (OSError, store.Blocked, ValueError, sqlite3.Error):
            continue
    notify(len(entries), len(entries), "")
    return passed
