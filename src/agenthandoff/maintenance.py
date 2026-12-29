"""Explicit NTFS space maintenance. Never remove or rewrite a session or its index."""

from __future__ import annotations

import ctypes
import hashlib
import os
import sqlite3
import stat
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache

from . import inventory, store
from . import management as mg
from .vault import _regular, _space, _stamp

_AGE = 30 * 86400
_MINIMUM = 64 * 1024
_COMPRESSED = 0x800
# Read-only, system, sparse, reparse, offline and encrypted files stay untouched.
_UNSAFE = 0x1 | 0x4 | 0x200 | 0x400 | 0x1000 | 0x4000
_ERRORS = (OSError, store.Blocked, ValueError, sqlite3.Error)


@dataclass(frozen=True)
class Candidate:
    session: inventory.Session
    bytes: int
    estimate: int
    reason: str
    eligible: bool
    version: str = ""


@dataclass(frozen=True)
class Result:
    changed: int
    skipped: int
    failed: int
    released: int


def _ntfs(path):
    if os.name != "nt" or path.drive.startswith("\\\\"):
        return False
    kernel = ctypes.windll.kernel32
    name = ctypes.create_unicode_buffer(64)
    flags = ctypes.c_ulong()
    return bool(
        kernel.GetDriveTypeW(path.anchor) == 3
        and kernel.GetVolumeInformationW(
            path.anchor, None, 0, None, None, ctypes.byref(flags), name, len(name)
        )
        and name.value == "NTFS"
        and flags.value & 0x10
    )


def _receipt(vault, key):
    # Bind undo to this exact archived version. No conversation text or user paths.
    path = vault.root / "maintenance" / (key + ".state")
    store.check_path(path)
    if path.exists():
        if _regular(path).st_size > 128 or path.read_bytes() not in (b"off", key.encode()):
            raise store.Blocked("unsafe")
    return path


def _candidate(config, s, current, valid):
    def row(reason, estimate=0, key=""):
        return Candidate(s, s.physical, estimate, reason, reason == "ready", key)

    if not valid or not mg.allowed(s):
        return row("protected")
    if s.compressed or s.path.suffix.lower() != ".jsonl":
        return row("compressed")
    if time.time() - s.mtime < _AGE:
        return row("recent")
    if s.size < _MINIMUM:
        return row("small")
    if not current:
        return row("unverified")
    try:
        vault = mg.vault(config, s.cwd)
        if not vault.current(s.path):
            return row("unverified")
        info = _regular(s.path)
        attrs = getattr(info, "st_file_attributes", 0)
        if _stamp(info) != s.stamp or attrs & _UNSAFE:
            return row("protected")
        if not _ntfs(s.path):
            return row("unsupported")
        with vault._index() as db:
            key = db.execute("SELECT key FROM receipts WHERE session=?", (s.session_id,)).fetchone()
        if not key:
            return row("unverified")
        entry = vault._get(key[0])
        if entry.session_id != s.session_id or entry.size != s.size:
            return row("unverified")
        mark = _receipt(vault, entry.key)
        if attrs & _COMPRESSED:
            if mark.exists() and mark.read_bytes() == entry.key.encode():
                return row("undo", 0, entry.key)
            return row("compressed")
        # The stored Zstandard size is only a proxy. Savings are measured after FSCTL.
        return row("ready", max(0, s.physical - entry.stored), entry.key)
    except InterruptedError:
        raise
    except _ERRORS:
        return row("unverified")


def plan(config: dict, view: mg.Overview, notify) -> list[Candidate]:
    """Metadata only. No rollout bodies, archive decompression or writes."""
    sessions = view.report.sessions
    result = []
    for i, s in enumerate(sessions):
        notify(i, len(sessions), "")
        result.append(_candidate(config, s, s.session_id in view.current, not view.report.errors))
    notify(len(sessions), len(sessions), "")
    return result


@lru_cache(maxsize=1)
def _kernel():
    from ctypes import wintypes as w

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    k.CreateFileW.restype = w.HANDLE
    k.DeviceIoControl.argtypes = [
        w.HANDLE,
        w.DWORD,
        w.LPVOID,
        w.DWORD,
        w.LPVOID,
        w.DWORD,
        ctypes.POINTER(w.DWORD),
        w.LPVOID,
    ]
    k.DeviceIoControl.restype = w.BOOL
    k.GetFileInformationByHandleEx.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    k.GetFileInformationByHandleEx.restype = w.BOOL
    k.FlushFileBuffers.argtypes = k.CloseHandle.argtypes = [w.HANDLE]
    k.FlushFileBuffers.restype = k.CloseHandle.restype = w.BOOL
    return k


@contextmanager
def _exclusive(path):
    import msvcrt

    k = _kernel()
    # GENERIC_READ | GENERIC_WRITE, no sharing, OPEN_EXISTING, OPEN_REPARSE_POINT.
    handle = k.CreateFileW(str(path), 0xC0000000, 0, None, 3, 0x00200000, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
    except BaseException:
        k.CloseHandle(handle)
        raise
    with os.fdopen(fd, "rb", buffering=0) as stream:
        yield stream, handle


def _state(handle):
    # FILE_COMPRESSION_INFO starts with a 64-bit byte count and a 16-bit format.
    buf = (ctypes.c_ulonglong * 3)()
    if not _kernel().GetFileInformationByHandleEx(handle, 8, ctypes.byref(buf), ctypes.sizeof(buf)):
        raise ctypes.WinError(ctypes.get_last_error())
    return buf[0], buf[1] & 0xFFFF


def _toggle(handle, enable):
    from ctypes import wintypes as w

    k = _kernel()
    mode = w.WORD(int(enable))
    returned = w.DWORD()
    # FSCTL_SET_COMPRESSION with COMPRESSION_FORMAT_DEFAULT or COMPRESSION_FORMAT_NONE.
    if not k.DeviceIoControl(
        handle, 0x9C040, ctypes.byref(mode), 2, None, 0, ctypes.byref(returned), None
    ) or not k.FlushFileBuffers(handle):
        raise ctypes.WinError(ctypes.get_last_error())


def _check_source(s, stream, digest):
    file_info = os.fstat(stream.fileno())
    if (
        not stat.S_ISREG(file_info.st_mode)
        or file_info.st_nlink != 1
        or getattr(file_info, "st_file_attributes", 0) & _UNSAFE
        or _stamp(file_info)[:4] != s.stamp[:4]
        or _stamp(_regular(s.path)) != s.stamp
    ):
        raise store.Blocked("changed")
    stream.seek(0)
    if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
        raise store.Blocked("changed")


def _prove(vault, entry):
    # TemporaryFile uses delete-on-close on Windows, including process termination.
    _space(vault.root, entry.size)
    with tempfile.TemporaryFile(dir=vault.root) as tmp:
        vault._check(entry, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp.seek(0)
        if hashlib.file_digest(tmp, "sha256").hexdigest() != entry.digest:
            raise store.Blocked("damaged")


def _change(config, item, undo):
    s = item.session
    vault = mg.vault(config, s.cwd)
    entry = vault._get(item.version)
    mark = _receipt(vault, entry.key)
    _prove(vault, entry)
    _space(s.path.parent, s.size)
    if not vault.current(s.path) or _stamp(_regular(s.path)) != s.stamp:
        raise store.Blocked("changed")
    with _exclusive(s.path) as (source, handle):
        before, mode = _state(handle)
        if mode != (2 if undo else 0) or not mg.allowed(s):
            raise store.Blocked("changed")
        _check_source(s, source, entry.digest)
        if undo and mark.read_bytes() != entry.key.encode():
            raise store.Blocked("unsafe")
        try:
            _toggle(handle, not undo)
            after, new_mode = _state(handle)
            if new_mode != (0 if undo else 2):
                raise store.Blocked("changed")
            _check_source(s, source, entry.digest)
            if not undo and after >= before:
                _toggle(handle, False)
                _check_source(s, source, entry.digest)
                if _state(handle)[1]:
                    raise store.Blocked("changed")
                return 0
            store.atomic(mark, b"off" if undo else entry.key.encode())
            return before - after
        except BaseException:
            # The compression setting is the only mutable property on this handle.
            _toggle(handle, undo)
            _check_source(s, source, entry.digest)
            if _state(handle)[1] != mode:
                raise store.Blocked("changed") from None
            raise


def apply(config: dict, selected: list[Candidate], notify, undo=False) -> Result:
    """Process approved rows one by one. Refuse any drift since the preview."""
    changed = skipped = failed = released = 0
    notify(0, len(selected), "")
    live = inventory.scan(mg.codex_home())
    sessions = {s.path: s for s in live.sessions}
    for i, item in enumerate(selected):
        notify(i, len(selected), "")
        s = item.session
        if (
            live.errors
            or sessions.pop(s.path, None) != s
            or item.reason != ("undo" if undo else "ready")
            or item != _candidate(config, s, True, True)
        ):
            skipped += 1
            continue
        try:
            delta = _change(config, item, undo)
            if delta or undo:
                changed += 1
                released += delta
            else:
                skipped += 1
        except InterruptedError:
            raise
        except _ERRORS:
            failed += 1
    notify(len(selected), len(selected), "")
    return Result(changed, skipped, failed, released)


def automatic(config, rows):
    """Manual undo is a veto on automatic recompression of that version."""
    for row in rows:
        if not row.eligible:
            continue
        try:
            vault = mg.vault(config, row.session.cwd)
            if not _receipt(vault, row.version).exists():
                yield row
        except _ERRORS:
            continue
