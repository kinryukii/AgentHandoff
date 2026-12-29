"""Opt-in local Codex originals. No project store, sync, or retention operations."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
from contextlib import closing, contextmanager
from dataclasses import astuple, dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import zstandard as zstd

from .store import Blocked, check_path

_NAME = re.compile(
    r"rollout-\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d-"
    r"([a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12})\.jsonl(?:\.zst)?",
    re.ASCII | re.IGNORECASE,
)
_CHUNK = 128 * 1024
_MAX_LINE = 32 * 1024**2
_MAX_BYTES = 8 * 1024**3


@dataclass(frozen=True)
class Entry:
    key: str
    session_id: str
    created: str
    size: int
    stored: int
    digest: str
    source_name: str
    packed_digest: str


def _key(*fields) -> str:
    return hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()


def _entry(row) -> Entry:
    if not row or row[0] != _key(*row[1:]):
        raise Blocked("damaged")
    entry = Entry(*row)
    match = _NAME.fullmatch(entry.source_name)
    if (
        not match
        or match[1].lower() != entry.session_id
        or not re.fullmatch("[0-9a-f]{64}", entry.digest)
        or not re.fullmatch("[0-9a-f]{64}", entry.packed_digest)
        or not 0 < entry.size <= _MAX_BYTES
        or not 0 < entry.stored <= _MAX_BYTES * 2
    ):
        raise Blocked("damaged")
    try:
        datetime.fromisoformat(entry.created)
    except (TypeError, ValueError):
        raise Blocked("damaged") from None
    return entry


def _regular(path: Path):
    check_path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise Blocked("unsafe")
    return info


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def _stable(path: Path):
    before = _stamp(_regular(path))
    with path.open("rb") as f:
        # Windows may report creation time for path.ctime but change time
        # for the handle. Compare those independently.
        handle = _stamp(os.fstat(f.fileno()))
        if before[:4] != handle[:4]:
            raise Blocked("changed")
        yield f
        if handle != _stamp(os.fstat(f.fileno())) or before != _stamp(_regular(path)):
            raise Blocked("changed")


def _space(folder: Path, required: int):
    if shutil.disk_usage(folder).free < required + 64 * 1024**2:
        raise Blocked("space")


@contextmanager
def _temporary(folder: Path):
    check_path(folder)
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as f:
        path = Path(f.name)
        try:
            yield f, path
        finally:
            f.close()
            path.unlink(missing_ok=True)


def _publish(temp: Path, dest: Path):
    """Publish without replacing an existing object, even on simultaneous saves."""
    _regular(temp)
    check_path(dest)
    if os.name == "nt":
        os.rename(temp, dest)
    else:
        os.link(temp, dest)
        temp.unlink()
        folder_fd = os.open(dest.parent, os.O_RDONLY)
        try:
            os.fsync(folder_fd)
        finally:
            os.close(folder_fd)


def _unpack(f):
    # stream_reader alone can accept a truncated final frame. Require a frame
    # boundary at physical EOF, including for concatenated zstd streams.
    decoder = zstd.ZstdDecompressor(max_window_size=128 * 1024**2)
    frame = None
    while data := f.read(1024):
        while data:
            if frame is None:
                frame = decoder.decompressobj()
            yield frame.decompress(data)
            data = frame.unused_data
            if frame.eof:
                frame = None
    if frame is not None:
        raise Blocked("damaged")


def _normalized(value: str) -> str:
    if os.name == "nt":
        value = value.removeprefix("\\\\?\\")
    if not os.path.isabs(value) or ".." in Path(value).parts:
        raise Blocked("unsafe")
    return os.path.normcase(os.path.normpath(value))


def _reject_constant(_):
    raise Blocked("invalid")


def _validate(line: bytes, first: bool, session: str, cwd=None):
    try:
        record = json.loads(line.decode("utf-8"), parse_constant=_reject_constant)
        if not isinstance(record, dict) or not isinstance(record.get("type"), str):
            raise Blocked("invalid")
        if first or record["type"] == "session_meta":
            if record["type"] != "session_meta" or record["payload"]["id"].lower() != session:
                raise Blocked("invalid")
            if cwd is not None and (
                _normalized(record["payload"]["cwd"]) != cwd
                or record["payload"].get("source")
                not in (None, "cli", "vscode", "desktop", "appServer", "app_server")
                or any(
                    record["payload"].get(k)
                    for k in ("agent_path", "agent_role", "agent_nickname", "parent_thread_id")
                )
            ):
                raise Blocked("unsafe")
    except (ValueError, AttributeError, TypeError, KeyError, RecursionError):
        raise Blocked("invalid") from None


def _header(path: Path, compressed: bool, session: str, cwd: str):
    """Require the approved workspace before making even a temporary archive."""
    with _stable(path) as f:
        if compressed:
            try:
                line = bytearray()
                for block in _unpack(f):
                    prefix, sep, _ = block.partition(b"\n")
                    line.extend(prefix)
                    if sep or len(line) > _MAX_LINE:
                        break
            except zstd.ZstdError:
                raise Blocked("invalid") from None
        else:
            line = f.readline(_MAX_LINE + 1).removesuffix(b"\n")
        if len(line) > _MAX_LINE:
            raise Blocked("invalid")
        _validate(line, True, session, cwd)


def _inspect(path: Path, session: str, out=None, *, packing=False, limit=_MAX_BYTES, cwd=None):
    """Check both byte streams and JSONL framing. Copy decoded bytes only for recovery."""
    plain = hashlib.sha256()
    packed = hashlib.sha256()
    size = 0
    first = True
    pending = bytearray()
    with _stable(path) as f:
        if packing:
            compressor = zstd.ZstdCompressor(level=3, write_checksum=True).compressobj()
            chunks = iter(lambda: f.read(_CHUNK), b"")
        else:
            chunks = _unpack(f)
        try:
            for chunk in chunks:
                size += len(chunk)
                if size > limit:
                    raise Blocked("invalid")
                plain.update(chunk)
                pending.extend(chunk)
                start = 0
                while (end := pending.find(b"\n", start)) >= 0:
                    if end - start > _MAX_LINE:
                        raise Blocked("invalid")
                    _validate(pending[start:end], first, session, cwd)
                    first = False
                    start = end + 1
                del pending[:start]
                if len(pending) > _MAX_LINE:
                    raise Blocked("invalid")
                if out is not None:
                    out.write(compressor.compress(chunk) if packing else chunk)
            if pending:
                _validate(pending, first, session, cwd)
            if not size:
                raise Blocked("invalid")
            if packing:
                out.write(compressor.flush())
            else:
                f.seek(0)
                while data := f.read(_CHUNK):
                    packed.update(data)
        except zstd.ZstdError:
            raise Blocked("damaged") from None
    return size, plain.hexdigest(), packed.hexdigest()


_SCHEMA = """CREATE TABLE IF NOT EXISTS versions (
    key TEXT PRIMARY KEY, session TEXT NOT NULL, created TEXT NOT NULL,
    size INTEGER NOT NULL, stored INTEGER NOT NULL, digest TEXT NOT NULL,
    filename TEXT NOT NULL, packed TEXT NOT NULL
)"""


class Vault:
    def __init__(self, root: Path, codex_home: Path, *, allowed_cwd: str | None = None):
        self.cwd = _normalized(str(allowed_cwd)) if allowed_cwd is not None else None
        self.root = Path(root)
        self.home = Path(codex_home)
        self.db = self.root / "vault.sqlite"
        self.objects = self.root / "objects"
        check_path(self.root)
        if (
            self.root == self.root.parent
            or self.root.is_relative_to(self.home)
            or self.home.is_relative_to(self.root)
            or self.root.drive.startswith("\\\\")
            or any(
                p.casefold() in {"onedrive", "google drive", "my drive", "dropbox"}
                for p in self.root.parts
            )
        ):
            raise Blocked("unsafe")

    @contextmanager
    def _index(self, *, write=False):
        check_path(self.db)
        for suffix in ("", "-journal", "-wal", "-shm"):
            path = self.db.with_name(self.db.name + suffix)
            try:
                _regular(path)
            except FileNotFoundError:
                pass
        mode = "rwc" if write else "ro"
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=" + mode, uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            with db:
                if write:
                    db.execute("PRAGMA synchronous=FULL")
                    db.execute("BEGIN IMMEDIATE")
                    db.execute(_SCHEMA)
                    db.execute(
                        "CREATE TABLE IF NOT EXISTS receipts ("
                        "session TEXT PRIMARY KEY, key TEXT NOT NULL, stamp TEXT NOT NULL)"
                    )
                yield db

    def entries(self) -> list[Entry]:
        check_path(self.db)
        if not self.db.exists():
            return []
        with self._index() as db:
            return [_entry(row) for row in db.execute("SELECT * FROM versions ORDER BY rowid DESC")]

    def stats(self) -> dict[str, int]:
        entries = self.entries()
        objects = {e.digest: e.stored for e in entries}
        return {"versions": len(entries), "objects": len(objects), "bytes": sum(objects.values())}

    def _get(self, key: str) -> Entry:
        with self._index() as db:
            return _entry(db.execute("SELECT * FROM versions WHERE key=?", (key,)).fetchone())

    def _source(self, path: Path) -> str:
        match = _NAME.fullmatch(path.name)
        if not match or not path.is_relative_to(self.home):
            raise Blocked("unsafe")
        parent = path.parent.relative_to(self.home).as_posix()
        if parent != "archived_sessions" and not re.fullmatch(
            r"(?:archived_sessions|sessions)/[0-9]{4}/[0-9]{2}/[0-9]{2}", parent
        ):
            raise Blocked("unsafe")
        return match[1].lower()

    def _receipt(self, source: Path, entry: Entry) -> str:
        obj = _regular(self.objects / (entry.digest + ".zst"))
        if obj.st_size != entry.stored:
            raise Blocked("damaged")
        return _key(entry.key, self.cwd, str(source), _stamp(_regular(source)), _stamp(obj))

    def current(self, source: Path) -> bool:
        """Cheap incremental hint only. Call verify before relying on an archive."""
        try:
            session = self._source(source)
            check_path(self.db)
            if not self.db.exists():
                return False
            with self._index() as db:
                row = db.execute(
                    "SELECT v.*, r.stamp FROM versions v JOIN receipts r ON v.key=r.key "
                    "WHERE v.session=? AND r.session=?",
                    (session, session),
                ).fetchone()
                return bool(row and self._receipt(source, _entry(row[:-1])) == row[-1])
        except (OSError, sqlite3.Error, Blocked):
            return False

    def save(self, source: Path, *, expected: tuple | None = None) -> Entry:
        """Archive a user-selected rollout only. The caller checks project/activity policy."""
        session = self._source(source)
        before = _regular(source)
        if expected is not None and _stamp(before) != expected:
            raise Blocked("changed")
        if not 0 < before.st_size <= _MAX_BYTES:
            raise Blocked("invalid")
        compressed = source.suffix.lower() == ".zst"
        if self.cwd is not None:
            _header(source, compressed, session, self.cwd)
        check_path(self.objects)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.objects.mkdir(mode=0o700, exist_ok=True)
        _space(self.objects, before.st_size + before.st_size // 128 + _CHUNK)
        with _temporary(self.objects) as (out, temp):
            if compressed:
                with _stable(source) as f:
                    shutil.copyfileobj(f, out, length=_CHUNK)
            else:
                original = _inspect(source, session, out, packing=True, cwd=self.cwd)
            out.flush()
            os.fsync(out.fileno())
            out.close()
            size, digest, packed = _inspect(temp, session, cwd=self.cwd)
            if not compressed and original[:2] != (size, digest):
                raise Blocked("damaged")
            if _stamp(_regular(source)) != _stamp(before):
                raise Blocked("changed")
            dest = self.objects / (digest + ".zst")
            with self._index(write=True) as db:
                row = db.execute(
                    "SELECT * FROM versions WHERE session=? ORDER BY rowid DESC LIMIT 1",
                    (session,),
                ).fetchone()
                prior = _entry(row) if row else None
                older = db.execute(
                    "SELECT * FROM versions WHERE digest=? LIMIT 1", (digest,)
                ).fetchone()
                check_path(dest)
                if dest.exists():
                    total, sha, packed = _inspect(dest, session, limit=size)
                    if (total, sha) != (size, digest):
                        raise Blocked("damaged")
                elif older:
                    raise Blocked("damaged")
                else:
                    _publish(temp, dest)
                stored = _regular(dest).st_size
                if older and _entry(older).packed_digest != packed:
                    raise Blocked("damaged")
                if prior and prior.digest == digest:
                    entry = prior
                else:
                    fields = (
                        session,
                        datetime.now(timezone.utc).isoformat(),
                        size,
                        stored,
                        digest,
                        source.name,
                        packed,
                    )
                    entry = Entry(_key(*fields), *fields)
                    db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?,?,?)", astuple(entry))
                stamp = self._receipt(source, entry)
                if _stamp(_regular(source)) != _stamp(before):
                    raise Blocked("changed")
                db.execute(
                    "INSERT OR REPLACE INTO receipts VALUES (?,?,?)", (session, entry.key, stamp)
                )
                return entry

    def _check(self, entry: Entry, out=None):
        path = self.objects / (entry.digest + ".zst")
        if _regular(path).st_size != entry.stored:
            raise Blocked("damaged")
        values = _inspect(path, entry.session_id, out, limit=entry.size)
        if values != (entry.size, entry.digest, entry.packed_digest):
            raise Blocked("damaged")

    def verify(self, key: str) -> bool:
        self._check(self._get(key))
        return True

    def restore(self, key: str) -> Path:
        entry = self._get(key)
        folder = self.root / "restore"
        check_path(folder)
        _space(self.root, entry.size)
        folder.mkdir(mode=0o700, exist_ok=True)
        with _temporary(folder) as (out, temp):
            self._check(entry, out)
            out.flush()
            os.fsync(out.fileno())
            out.close()
            with _stable(temp) as restored:
                if hashlib.file_digest(restored, "sha256").hexdigest() != entry.digest:
                    raise Blocked("damaged")
            dest = folder / uuid4().hex / re.sub(r"(?i)\.zst$", "", entry.source_name)
            check_path(dest)
            dest.parent.mkdir(mode=0o700)
            _publish(temp, dest)
            return dest
