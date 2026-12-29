"""Read-only Codex disk inventory. No rollout bodies, prompts or tool output."""

from __future__ import annotations

import ctypes
import os
import re
import sqlite3
import stat
import time
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, field, replace
from pathlib import Path, PureWindowsPath

_ROLLOUT = re.compile(
    r"rollout-\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d-"
    r"([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})\.jsonl(?:\.zst)?",
    re.I,
)
_STATE = re.compile(r"state_([0-9]{1,8})\.sqlite")
_HISTORY = re.compile(r"thread_history_\d+\.sqlite(?:-(?:wal|shm|journal))?")
_SQLITE = re.compile(r".+\.(?:sqlite3?|db)(?:-(?:wal|shm|journal))?", re.I)
_DAY = 24 * 3600


@dataclass(frozen=True)
class Session:
    path: Path
    session_id: str
    project: str
    cwd: str
    kind: str
    archived: bool
    branch: bool
    compressed: bool
    size: int
    physical: int
    mtime: float
    protected: bool
    stamp: tuple = ()


@dataclass
class Report:
    sessions: list[Session] = field(default_factory=list)
    total: int = 0
    logical: int = 0
    sessions_bytes: int = 0
    history_bytes: int = 0
    other_db_bytes: int = 0
    runtime_bytes: int = 0
    other_bytes: int = 0
    errors: int = 0


def _windows_app_paths(family: str):
    """Resolve registered MSIX packages without enumerating WindowsApps."""
    from ctypes import byref, c_uint, c_wchar_p, create_unicode_buffer

    kernel = ctypes.windll.kernel32
    lookup = kernel.GetPackagesByPackageFamily
    locate = kernel.GetPackagePathByFullName
    count, length = c_uint(), c_uint()
    # ERROR_INSUFFICIENT_BUFFER provides the required buffer sizes.
    if lookup(family, byref(count), None, byref(length), None) != 122:
        return
    if not (0 < count.value <= 64 and 0 < length.value <= 65536):
        return
    names, buffer = (c_wchar_p * count.value)(), create_unicode_buffer(length.value)
    if lookup(family, byref(count), names, byref(length), buffer):
        return
    for name in names[: count.value]:
        size = c_uint()
        if locate(name, byref(size), None) != 122 or not (0 < size.value <= 32768):
            continue
        path = create_unicode_buffer(size.value)
        if locate(name, byref(size), path) == 0:
            yield Path(path.value)


def runtime_roots() -> tuple[Path, ...]:
    """Known installed runtime, app data and cache roots, when discoverable."""
    return _discover(Path.home(), os.name == "nt")


def _discover(user: Path, windows: bool) -> tuple[Path, ...]:
    roots = [user / ".cache/codex-runtimes"]
    if windows:
        local = user / "AppData/Local"
        roots.extend((local / "OpenAI/Codex", user / "AppData/Roaming/OpenAI/Codex"))
        packages = local / "Packages"
        try:
            if _safe_directory(packages):
                for item in packages.glob("OpenAI.Codex*"):
                    if re.fullmatch(
                        r"OpenAI\.Codex(?:PrimaryRuntime(?:\.v[\d-]+)?)?_[a-z0-9]{13}", item.name
                    ):
                        roots.append(item)
                        roots.extend(_windows_app_paths(item.name))
        except (OSError, AttributeError):
            pass
    discovered = []
    for root in roots:
        try:
            if _safe_directory(root):
                discovered.append(root)
        except OSError:
            continue
    return tuple(discovered)


def _redirected(info: os.stat_result) -> bool:
    return bool(stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400)


def _safe_directory(path: Path) -> bool:
    if not path.is_absolute() or ".." in path.parts:
        return False
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if _redirected(info) or not stat.S_ISDIR(info.st_mode):
            return False
    return True


def _physical(path: Path, info: os.stat_result) -> int:
    """Use compressed bytes for NTFS compressed/sparse files, allocated blocks on POSIX."""
    if os.name != "nt":
        return info.st_blocks * 512 if hasattr(info, "st_blocks") else info.st_size
    if not info.st_file_attributes & 0xA00:  # FILE_ATTRIBUTE_COMPRESSED | SPARSE_FILE
        return info.st_size
    high = ctypes.c_uint32()
    ctypes.windll.kernel32.SetLastError(0)
    low = ctypes.windll.kernel32.GetCompressedFileSizeW(str(path), ctypes.byref(high))
    if low == -1 and ctypes.windll.kernel32.GetLastError():
        raise OSError("File size unavailable")
    return (high.value << 32) | (low & 0xFFFFFFFF)


def _threads(home: Path, report: Report) -> dict[str, sqlite3.Row]:
    """Newest state DB only. Immutable readers can miss rows still in the WAL."""
    try:
        paths = [p for p in home.glob("state_*.sqlite") if _STATE.fullmatch(p.name)]
        if not paths:
            return {}
        path = max(paths, key=lambda p: int(_STATE.fullmatch(p.name)[1]))
        info = path.lstat()
        if (
            _redirected(info)
            or info.st_nlink != 1
            or not stat.S_ISREG(info.st_mode)
            or info.st_size > 256 * 1024**2
        ):
            report.errors += 1
            return {}
        with closing(
            sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=0)
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            if not db.execute(
                "SELECT 1 FROM sqlite_schema WHERE name='threads' AND type='table' "
                "AND upper(sql) NOT LIKE 'CREATE VIRTUAL TABLE%'"
            ).fetchone():
                report.errors += 1
                return {}
            columns = {r["name"] for r in db.execute("PRAGMA table_info(threads)")}
            if not {"id", "source", "cwd"} <= columns:
                report.errors += 1
                return {}
            fields = ["id", "source", "cwd"]
            for name in ("archived", "rollout_path", "agent_path", "agent_role", "forked_from_id"):
                fields.append(name if name in columns else f"NULL AS {name}")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024 * 1024)
            rows = db.execute(
                "SELECT " + ", ".join(fields) + " FROM threads "
                "WHERE length(id)=36 AND length(cwd)<=32768 AND length(source)<=16384 LIMIT 100000"
            )
            indexed = {}
            for row in rows:
                sid = row["id"]
                if not isinstance(sid, str):
                    continue
                sid = sid.lower()
                indexed[sid] = row if sid not in indexed else None
            return indexed
    except (OSError, sqlite3.Error):
        report.errors += 1
        return {}


def _kind(row: sqlite3.Row) -> str:
    source = str(row["source"]).lower().strip('"')
    if "guardian" in source or "approval" in source:
        return "approval"
    if "subagent" in source or row["agent_role"] or row["agent_path"] not in (None, "", "/"):
        return "agent"
    if source in {"cli", "vscode", "appserver", "app_server", "desktop"}:
        return "main"
    return "unknown"


def _session(relative, path, sid, info, physical, row, now) -> Session:
    archived = relative.parts[0] == "archived_sessions"
    cwd = row["cwd"] if row and isinstance(row["cwd"], str) else ""
    kind = _kind(row) if row else "unknown"
    valid = bool(cwd.strip()) and "\0" not in cwd
    if row and row["rollout_path"] is not None:
        location = str(row["rollout_path"]).removeprefix("\\\\?\\").removesuffix(".zst")
        valid &= Path(location) == Path(str(path).removeprefix("\\\\?\\").removesuffix(".zst"))
    if row and row["archived"] is not None:
        valid &= row["archived"] in (0, 1) and bool(row["archived"]) == archived
    return Session(
        path=path,
        session_id=sid,
        project=PureWindowsPath(cwd).name if cwd else "",
        cwd=cwd,
        kind=kind,
        archived=archived,
        branch=bool(row and row["forked_from_id"]),
        compressed=path.name.endswith(".zst"),
        size=info.st_size,
        physical=physical,
        mtime=info.st_mtime,
        stamp=(info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns),
        protected=(
            not valid
            or kind != "main"
            or info.st_nlink != 1
            or info.st_size == 0
            or info.st_mtime <= 0
            or now - info.st_mtime < _DAY
        ),
    )


def _rollout_id(relative: Path) -> str:
    parts = relative.parts
    if parts[0] not in {"sessions", "archived_sessions"}:
        return ""
    if len(parts) == 5:
        if not re.fullmatch(r"\d{4}/\d\d/\d\d", "/".join(parts[1:4])):
            return ""
    elif parts[0] != "archived_sessions" or len(parts) != 2:
        return ""
    match = _ROLLOUT.fullmatch(relative.name)
    return match[1].lower() if match else ""


def scan(home: Path, *, extra_roots: tuple[Path, ...] = ()) -> Report:
    """Measure bytes once per file. Never read rollout content or follow redirects."""
    report = Report()
    now = time.time()
    seen_dirs = set()
    links = set()
    for root in (home, *extra_roots):
        try:
            if not _safe_directory(root):
                report.errors += 1
                continue
        except OSError:
            report.errors += 1
            continue
        if root in seen_dirs:
            continue
        threads = _threads(home, report) if root == home else {}
        pending = [root]
        while pending:
            directory = pending.pop()
            if directory in seen_dirs:
                continue
            seen_dirs.add(directory)
            try:
                if _redirected(directory.lstat()):
                    continue
                with os.scandir(directory) as items:
                    for item in items:
                        path = Path(item.path)
                        try:
                            # On Windows DirEntry.stat() may return zero for st_nlink and st_ino.
                            info = (
                                path.lstat()
                                if os.name == "nt"
                                else item.stat(follow_symlinks=False)
                            )
                            if _redirected(info):
                                continue
                            if stat.S_ISDIR(info.st_mode):
                                pending.append(path)
                                continue
                            if not stat.S_ISREG(info.st_mode):
                                continue
                            if info.st_nlink > 1 and info.st_ino:
                                identity = (info.st_dev, info.st_ino)
                                if identity in links:
                                    continue
                                links.add(identity)
                            physical = _physical(path, info)
                        except OSError:
                            report.errors += 1
                            continue
                        report.logical += info.st_size
                        report.total += physical
                        if root != home:
                            report.runtime_bytes += physical
                        elif sid := _rollout_id(path.relative_to(home)):
                            report.sessions_bytes += physical
                            report.sessions.append(
                                _session(
                                    path.relative_to(home),
                                    path,
                                    sid,
                                    info,
                                    physical,
                                    threads.get(sid),
                                    now,
                                )
                            )
                        elif path.parent == home and _HISTORY.fullmatch(path.name):
                            report.history_bytes += physical
                        elif path.parent == home and _SQLITE.fullmatch(path.name):
                            report.other_db_bytes += physical
                        else:
                            report.other_bytes += physical
            except OSError:
                report.errors += 1
    counts = Counter(s.session_id for s in report.sessions)
    report.sessions = [
        replace(s, protected=True) if counts[s.session_id] > 1 else s
        for s in sorted(report.sessions, key=lambda s: (-s.physical, str(s.path)))
    ]
    return report
