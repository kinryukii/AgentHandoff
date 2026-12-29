"""Immutable, per-project history for *already reviewed* project exports.

This module does not discover or read source sessions. The caller supplies
filtered in-memory documents. A bound desktop copy cannot attest to a remote
upload. Hashes detect corruption, not a malicious replacement of a whole tree.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from unicodedata import normalize
from uuid import uuid4

import zstandard as zstd

from . import drive, privacy, store

_NAME = re.compile(r"(?:INDEX|(?:Conversations|Experience)/[A-Za-z0-9_-]{1,116})\.md")
_SHA = re.compile("[0-9a-f]{64}")
_MAX_FILE = 8 * 1024**2
_MAX_TOTAL = 1024**3
_MAX_FILES = 20000
_FORMAT = "AgentHandoff/Markdown/1"
_PROJECT = "AgentHandoff/ProjectMemory/1"
_UNSET = object()
_CHAT = re.compile(r"^(?:Conversations|[0-9]{2}_CONVERSATIONS)/.+\.md$")
_FORBIDDEN = re.compile(
    r"(?:auth|credentials?|secrets?|tokens?|cookies?|passwords?|settings|config|preferences|"
    r"project_target|drive_target|backup_target|raw|logs?|backups?|private|vault|"
    r"id_rsa|id_ed25519|archived_sessions)(?:\..*)?"
    r"|.*\.(?:sqlite[0-9]*|db|pem|pfx|key|jsonl|zst|log)(?:\..*)?",
    re.I,
)


@dataclass(frozen=True)
class Snapshot:
    key: str
    created: str
    files: int
    size: int


def _encode(obj) -> bytes:
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _names(files, project_memory=False):
    if (
        not isinstance(files, dict)
        or not 0 < len(files) <= _MAX_FILES
        or not all(isinstance(n, str) and n.isprintable() for n in files)
    ):
        raise store.Blocked("unsafe")
    if project_memory:
        if "START_HERE.md" not in files or not any(_CHAT.fullmatch(n) for n in files):
            raise store.Blocked("unsafe")
        prefixes = {}
        for name in files:
            if not name.endswith((".md", ".json")):
                raise store.Blocked("unsafe")
            components = name.split("/")
            for i, component in enumerate(components, 1):
                normalized = normalize("NFKC", component)
                drive._component(normalized)
                if _FORBIDDEN.fullmatch(normalized) or normalized.casefold() == "sessions":
                    raise store.Blocked("unsafe")
                prefix = "/".join(components[:i])
                canonical = drive._key(normalize("NFKC", prefix))
                if prefixes.setdefault(canonical, prefix) != prefix:
                    raise store.Blocked("unsafe")
    elif not all(_NAME.fullmatch(n) for n in files) or not any(
        n.startswith("Conversations/") for n in files
    ):
        raise store.Blocked("unsafe")
    drive._validate(dict.fromkeys(files, "0" * 64))


def _json_pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise store.Blocked("unsafe")
    return result


# Cache digests only, never document text. Both review and delivery rehash
# their inputs. Distinguish JSON validation from Markdown validation.
_validated: set[tuple[bool, str]] = set()


def _document(raw, name):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= _MAX_FILE:
        raise store.Blocked("oversize")
    try:
        key = (name.endswith(".json"), store.digest(raw))
        if key in _validated:
            return
        text = raw.decode("utf8")
        if privacy.unsafe(text):
            raise store.Blocked("unsafe")
        if name.endswith(".json"):
            # Inspect escaped values and labels too. Never edit the reviewed bytes.
            body = json.loads(text, object_pairs_hook=_json_pairs)
            decoded = json.dumps(body, ensure_ascii=False, allow_nan=False)
            if privacy.unsafe(decoded):
                raise store.Blocked("unsafe")
            pending = [body]
            while pending:
                part = pending.pop()
                if isinstance(part, dict):
                    pending.extend(part.keys())
                    pending.extend(part.values())
                elif isinstance(part, list):
                    pending.extend(part)
                elif isinstance(part, str) and privacy.unsafe(part):
                    raise store.Blocked("unsafe")
        if len(_validated) >= _MAX_FILES:
            _validated.clear()
        _validated.add(key)
    except (ValueError, RecursionError):
        raise store.Blocked("unsafe") from None


def validate(files: dict[str, bytes], *, project_memory=False):
    """Validate the exact proposed payload without touching a folder or an account."""
    _names(files, project_memory)
    total = 0
    for name, raw in files.items():
        _document(raw, name)
        total += len(raw)
        if total > _MAX_TOTAL:
            raise store.Blocked("oversize")


def _manifest(data, parent, owner, project_memory=False):
    """Check the complete, canonical record, including name and size constraints."""
    try:
        entry = json.loads(data)
        key = entry.pop("key")
        if (
            set(entry) != {"format", "owner", "created", "parent", "files"}
            or not (entry["format"] == _FORMAT or (project_memory and entry["format"] == _PROJECT))
            or entry["owner"] != owner
            or entry["parent"] != parent
            or key != store.digest(_encode(entry))
            or data != _encode(dict(entry, key=key))
        ):
            raise store.Blocked("conflict")
        created = entry["created"]
        if datetime.fromisoformat(created).tzinfo != timezone.utc:
            raise store.Blocked("damaged")
        records = entry["files"]
        _names(records, entry["format"] == _PROJECT)
        total = 0
        for record in records.values():
            if not isinstance(record, list) or len(record) != 2:
                raise store.Blocked("damaged")
            digest, size = record
            if not _SHA.fullmatch(digest) or type(size) is not int or not 0 < size <= _MAX_FILE:
                raise store.Blocked("damaged")
            total += size
        if total > _MAX_TOTAL:
            raise store.Blocked("oversize")
        return Snapshot(key, created, len(records), total), records
    except (TypeError, AttributeError, KeyError, ValueError, RecursionError):
        raise store.Blocked("damaged") from None


def _unpack(data, digest, size):
    try:
        if zstd.frame_content_size(data) != size:
            raise store.Blocked("damaged")
        raw = zstd.ZstdDecompressor(max_window_size=_MAX_FILE).decompress(
            data, max_output_size=size, allow_extra_data=False
        )
    except zstd.ZstdError:
        raise store.Blocked("damaged") from None
    if len(raw) != size or store.digest(raw) != digest:
        raise store.Blocked("damaged")
    return raw


class Versions:
    """Append objects once, then publish a manifest with an exclusive sequence slot."""

    def __init__(self, account: dict, slug: str, *, project_memory=False):
        drive._component(slug)
        self._mount = Path(account["root"])
        self._binding = account["binding"]
        self._slug = slug
        self._project_memory = project_memory
        self._base = self._mount / "AgentHandoff"
        self.root = self._base / "Backups" / slug
        self._owner = store.digest(_encode([_FORMAT, self._binding, slug]))
        self._objects = self.root / "objects"
        self._commits = self.root / "versions"

    def _bound(self):
        drive._target(self._base, self._binding, self._slug, create=False)

    def _ready(self, create=False, *, writing=False):
        """Never implicitly adopt an existing folder, even if empty."""
        # A lost live project should not disable read-only recovery. The
        # account marker and backup owner remain mandatory for every read.
        if create or writing:
            self._bound()
        elif drive._binding(self._base) != self._binding:
            raise drive.DriveError("mismatch")
        marker = self.root / "BACKUP_TARGET.json"
        if create:
            self.root.parent.mkdir(exist_ok=True)
            drive._directory(self.root.parent)
            try:
                self.root.mkdir()
            except FileExistsError:
                pass
            else:
                drive._replace(marker, drive._marker(self._owner), None)
                self._objects.mkdir()
                self._commits.mkdir()
        try:
            drive._directory(self.root)
        except FileNotFoundError:
            if create:
                raise
            return False
        if drive._read(marker, 256) != drive._marker(self._owner):
            raise store.Blocked("conflict")
        for folder in (self._objects, self._commits):
            drive._plain(folder, directory=True)
        return True

    def _history(self):
        if not self._ready():
            return
        parent = ""
        n = 0
        for path in sorted(self._commits.iterdir(), key=lambda p: p.name):
            if path.name.startswith(".ah-"):
                continue
            n += 1
            if path.name != f"{n:08d}.json":
                raise store.Blocked("conflict")
            drive._directory(self._commits)
            snap, records = _manifest(drive._read(path), parent, self._owner, self._project_memory)
            yield snap, records
            parent = snap.key

    def list(self) -> list[Snapshot]:
        return [s for s, _ in self._history()][::-1]

    def _read_object(self, digest, size):
        drive._directory(self._objects)
        return _unpack(drive._read(self._objects / (digest + ".zst")), digest, size)

    def publish(self, files: dict[str, bytes], notify, *, expected_head=_UNSET) -> Snapshot:
        """Recheck a frozen copy and every referenced object before committing."""
        files = files.copy()
        validate(files, project_memory=self._project_memory)
        records = {}
        unique = {}
        for name, raw in files.items():
            digest = store.digest(raw)
            records[name] = [digest, len(raw)]
            unique[digest] = raw
        notify(0, len(unique), "")
        count = 0
        latest = None
        previous = {}
        tracked = set()
        for latest, previous in self._history():
            count += 1
            tracked.update(v[0] for v in previous.values())
        parent = latest.key if latest else ""
        if expected_head is not _UNSET and parent != (
            "" if expected_head is None else expected_head
        ):
            raise store.Blocked("conflict")
        self._ready(True)
        encoder = zstd.ZstdCompressor(level=6, write_checksum=True)
        for i, (digest, raw) in enumerate(unique.items(), 1):
            notify(i, len(unique), "")
            if not self._ready(writing=True):
                raise store.Blocked("conflict")
            try:
                self._read_object(digest, len(raw))
            except FileNotFoundError:
                if digest in tracked:
                    raise store.Blocked("conflict") from None
                packed = encoder.compress(raw)
                drive._replace(self._objects / (digest + ".zst"), packed, None)
                self._read_object(digest, len(raw))
        if not self._ready(writing=True):
            raise store.Blocked("conflict")
        # A concurrent publisher must never replace a version already committed.
        current = self.list()
        if len(current) != count or (current and current[0] != latest):
            raise store.Blocked("conflict")
        if latest and records == previous:
            return latest
        info = dict(
            format=_PROJECT if self._project_memory else _FORMAT,
            owner=self._owner,
            parent=parent,
            created=datetime.now(timezone.utc).isoformat(),
            files=records,
        )
        key = store.digest(_encode(info))
        payload = _encode(dict(info, key=key))
        result, _ = _manifest(payload, parent, self._owner, self._project_memory)
        path = self._commits / f"{count + 1:08d}.json"
        drive._replace(path, payload, None)
        if not self._ready(writing=True) or drive._read(path) != payload:
            raise store.Blocked("conflict")
        return result

    def _extract(self, key, notify, folder=None):
        chosen = None
        for snap, records in self._history():
            if snap.key == key:
                chosen = records
        if not chosen:
            raise store.Blocked("invalid")
        notify(0, len(chosen), "")
        for i, (name, (digest, size)) in enumerate(chosen.items(), 1):
            notify(i, len(chosen), "")
            if not self._ready():
                raise store.Blocked("conflict")
            raw = self._read_object(digest, size)
            if folder is not None:
                _document(raw, name)
                dest = store.target(folder, name)
                node = folder
                for part in name.split("/")[:-1]:
                    node /= part
                    node.mkdir(mode=0o700, exist_ok=True)
                    drive._plain(node, directory=True)
                drive._replace(dest, raw, None)
                if drive._hash(dest) != digest:
                    raise store.Blocked("damaged")
        if not self._ready():
            raise store.Blocked("conflict")

    def verify(self, key: str, notify) -> bool:
        self._extract(key, notify)
        return True

    def restore(self, key: str, folder: Path, notify) -> Path:
        """Publish a fresh verified local directory only if every file passed."""
        folder = Path(folder)
        store.check_path(folder)
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        if (
            folder == folder.parent
            or folder.drive.startswith("\\\\")
            or any(
                folder.is_relative_to(base) or base.is_relative_to(folder)
                for base in (self._mount, home)
            )
            or any(
                p.casefold() in {"my drive", "google drive", "dropbox", ".codex"}
                or p.casefold().startswith("onedrive")
                for p in folder.parts
            )
        ):
            raise store.Blocked("unsafe")
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        drive._directory(folder)
        target = folder / ("restored-" + uuid4().hex)
        with tempfile.TemporaryDirectory(prefix=".restore-", dir=folder) as tmp:
            self._extract(key, notify, Path(tmp))
            drive._directory(folder)
            drive._directory(Path(tmp))
            if target.exists():
                raise store.Blocked("conflict")
            os.rename(tmp, target)
        return target
