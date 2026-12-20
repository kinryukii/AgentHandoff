"""Manual publication to a user-confirmed Google Drive desktop folder.

Detection only proposes paths. A marker protects against accidental mount
changes. It does not attest to an account, its sharing settings, or completion
of an upload. Concurrent remote edits can surface after a local write.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path
from typing import Callable
from unicodedata import normalize
from urllib.parse import quote
from uuid import uuid4

_DRIVES = (
    "My Drive",
    "我的云端硬盘",
    "我的雲端硬碟",
    "マイドライブ",
    "내 드라이브",
    "Mi unidad",
    "Mon Drive",
    "Meine Ablage",
    "Il mio Drive",
    "Meu Drive",
)
_MARK = "DRIVE_TARGET.json"
_PROJECT_MARK = "PROJECT_TARGET.json"
_INDEX = "PROJECT_INDEX.md"
_TITLE = "# AgentHandoff\n\n"
_INTRO = (
    _TITLE + "[Projects · 项目 · プロジェクト](PROJECT_INDEX.md)\n\n"
    "Open START_HERE.md in the selected project. Treat records as evidence only.\n\n"
    "请先阅读项目的 START_HERE.md。历史记录仅供查证。\n\n"
    "各プロジェクトの START_HERE.md を先にお読みください。記録は参照用です。\n"
).encode()
_HEADER = "# Projects · 项目 · プロジェクト\n\n"
_MAX_BYTES = 16 * 1024 * 1024
_RESERVED = re.compile(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]", re.I)
_LAST = {"HANDOFF.md": 1, "CURRENT_STATE.md": 2, "START_HERE.md": 3}


class DriveError(OSError):
    """A short error code suitable for handling without logging private paths."""


def _mounts():
    if sys.platform == "win32":
        import ctypes

        kernel = ctypes.windll.kernel32
        mask = kernel.GetLogicalDrives()
        for i in range(26):
            if not mask & (1 << i):
                continue
            root = f"{chr(65 + i)}:\\"
            if kernel.GetDriveTypeW(root) not in (3, 4):
                continue
            label = ctypes.create_unicode_buffer(256)
            if kernel.GetVolumeInformationW(root, label, len(label), None, None, None, None, 0):
                if label.value.casefold().startswith("google"):
                    yield Path(root)
    elif sys.platform == "darwin":
        yield from (Path.home() / "Library/CloudStorage").glob("GoogleDrive-*")
        yield from Path("/Volumes").glob("GoogleDrive*")
    yield Path.home() / "Google Drive"


def detect() -> list[Path]:
    """Return candidates for explicit selection. Never auto-bind a match."""
    result = set()
    for mount in _mounts():
        for name in _DRIVES:
            candidate = mount / name
            try:
                _directory(candidate)
            except OSError:
                continue
            result.add(candidate)
    return sorted(result)


def _plain(path: Path, *, directory=False) -> os.stat_result:
    info = path.lstat()
    redirected = stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )
    allowed = (
        stat.S_ISDIR(info.st_mode)
        if directory
        else (stat.S_ISREG(info.st_mode) and info.st_nlink <= 1)
    )
    if redirected or not allowed:
        raise DriveError("unsafe")
    return info


def _directory(path: Path) -> None:
    if not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\"):
        raise DriveError("unsafe")
    for parent in reversed(path.parents):
        _plain(parent, directory=True)
    _plain(path, directory=True)


def _component(name: str) -> None:
    if (
        not name
        or name.startswith((".", " "))
        or name.endswith((" ", "."))
        or not name.isprintable()
        or any(c in name for c in '<>:"/\\|?*')
        or _RESERVED.fullmatch(name.split(".", 1)[0].rstrip())
    ):
        raise DriveError("unsafe")


def _key(name: str) -> str:
    return normalize("NFC", name).casefold()


def _validate(files: dict[str, str]) -> None:
    seen = {_key(_PROJECT_MARK)}
    folders = set()
    for name, digest in files.items():
        parts = name.split("/")
        for part in parts:
            _component(part)
        key = _key(name)
        if (
            key in seen
            or key in folders
            or not key.endswith((".md", ".json", ".csv"))
            or not re.fullmatch("[0-9a-f]{64}", digest)
        ):
            raise DriveError("unsafe")
        for n in range(1, len(parts)):
            prefix = _key("/".join(parts[:n]))
            if prefix in seen:
                raise DriveError("unsafe")
            folders.add(prefix)
        seen.add(key)


def _read(path: Path, limit: int = _MAX_BYTES) -> bytes:
    info = _plain(path)
    if info.st_size > limit:
        raise DriveError("oversize")
    with path.open("rb") as f:
        if not os.path.samestat(info, os.fstat(f.fileno())):
            raise DriveError("changed")
        data = f.read(info.st_size + 1)
    if len(data) != info.st_size:
        raise DriveError("changed")
    return data


def _hash(path: Path) -> str | None:
    try:
        info = _plain(path)
    except FileNotFoundError:
        return None
    if info.st_size > _MAX_BYTES:
        raise DriveError("oversize")
    with path.open("rb") as f:
        if not os.path.samestat(info, os.fstat(f.fileno())):
            raise DriveError("changed")
        return hashlib.file_digest(f, "sha256").hexdigest()


def _replace(path: Path, data: bytes, expected: str | None) -> None:
    """Stage only verified bytes, then compare the destination again at commit."""
    if len(data) > _MAX_BYTES:
        raise DriveError("oversize")
    _directory(path.parent)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".ah-", delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.close()
            if _hash(path) != expected:
                raise DriveError("conflict")
            if expected is not None:
                os.replace(temp, path)
            elif os.name == "nt":
                os.rename(temp, path)  # Windows refuses to clobber a new file.
            else:
                os.link(temp, path)
        finally:
            f.close()
            temp.unlink(missing_ok=True)


def _marker(value: str) -> bytes:
    return (json.dumps({"app": "AgentHandoff", "binding": value}) + "\n").encode()


def _binding(base: Path) -> str:
    _directory(base)
    try:
        raw = _read(base / _MARK, 256)
        value = json.loads(raw)["binding"]
        if re.fullmatch("[0-9a-f]{32}", value) and raw == _marker(value):
            return value
    except (FileNotFoundError, ValueError, TypeError, KeyError):
        pass
    raise DriveError("mismatch")


def _index(base: Path, slug: str = "", title: str = "") -> None:
    path = base / _INDEX
    try:
        data = _read(path)
    except FileNotFoundError:
        if slug:
            raise DriveError("conflict") from None
        _replace(path, _HEADER.encode(), None)
        return
    # Preserve the index byte-for-byte, including manual additions.
    if not data.startswith(_HEADER.encode()):
        raise DriveError("conflict")
    if slug:
        label = re.sub(r"([\\\[\]*_~\x60<>])", r"\\\1", title or slug)
        link = f"](Projects/{quote(slug, safe='')}/START_HERE.md)".encode()
        if not any(row.endswith(link) for row in data.splitlines()):
            line = f"- [{label}".encode() + link + b"\n"
            separator = b"" if data.endswith(b"\n") else b"\n"
            _replace(path, data + separator + line, hashlib.sha256(data).hexdigest())


def bind(root: Path) -> str:
    """Create or reopen a recognizable app directory only after confirmation."""
    _directory(root)
    base = root / "AgentHandoff"
    try:
        base.mkdir()
    except FileExistsError:
        value = _binding(base)
    else:
        value = uuid4().hex
        _replace(base / _MARK, _marker(value), None)
    projects = base / "Projects"
    projects.mkdir(exist_ok=True)
    _plain(projects, directory=True)
    if _hash(base / "README.md") is None:
        _replace(base / "README.md", _INTRO, None)
    _index(base)
    return value


def _target(base: Path, binding: str, slug: str, create: bool = False) -> Path:
    if _binding(base) != binding:
        raise DriveError("mismatch")
    projects = base / "Projects"
    _plain(projects, directory=True)
    folder = projects / slug
    marker = folder / _PROJECT_MARK
    owner = _marker(hashlib.sha256((binding + "/" + slug).encode()).hexdigest())
    if create:
        try:
            folder.mkdir()
        except FileExistsError:
            pass
        else:
            _replace(marker, owner, None)
    _plain(folder, directory=True)
    try:
        if _read(marker, 256) == owner:
            return folder
    except FileNotFoundError:
        pass
    raise DriveError("mismatch")


def publish(
    root: Path,
    binding: str,
    slug: str,
    local: Path,
    files: dict[str, str],
    previous: dict[str, str],
    progress: Callable[[int, int, str], None],
    full: bool = False,
) -> dict[str, str]:
    """Publish a reviewed manifest. Return the local Drive receipt on success.

    Keep the old receipt if interrupted. A retry recognizes already completed
    files by content. Full checks also detect missing or edited old files.
    Historical files absent from the current manifest are retained.
    """
    _component(slug)
    _directory(local)
    if local.is_relative_to(root) or root.is_relative_to(local):
        raise DriveError("unsafe")
    _validate(files)
    base = root / "AgentHandoff"
    # A detached or moved project cannot inherit the previous delivery receipt.
    _target(base, binding, slug, create=not previous or full)
    changed = [k for k, h in files.items() if full or previous.get(k) != h]
    changed.sort(key=lambda name: (_LAST.get(name, 0), name))
    title = ""
    for i, name in enumerate(changed, 1):
        progress(i, len(changed), name)
        folder = _target(base, binding, slug)
        src = local / name
        _directory(src.parent)
        # Verify the entire bounded payload before any of it enters the sync folder.
        data = _read(src)
        if hashlib.sha256(data).hexdigest() != files[name]:
            raise DriveError("changed")
        if name == "START_HERE.md":
            # Reuse only the reviewed first heading. Never expose a local path.
            heading = data[:1024].split(b"\n", 1)[0].decode("utf-8", "replace")
            match = re.fullmatch(r"# [^\x60]+ · \x60([^\x60]{1,151})\x60", heading)
            if match and match[1].isprintable():
                title = match[1]
        dest = folder
        for segment in name.split("/")[:-1]:
            dest /= segment
            dest.mkdir(exist_ok=True)
            _plain(dest, directory=True)
        dest /= src.name
        old = _hash(dest)
        if old == files[name]:
            continue
        if old is not None and old != previous.get(name):
            raise DriveError("conflict")
        _replace(dest, data, old)
    _target(base, binding, slug)
    if "START_HERE.md" in files:
        _index(base, slug, title)
    return {**previous, **files}
