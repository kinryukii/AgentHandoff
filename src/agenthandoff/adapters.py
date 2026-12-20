"""Project-scoped public message readers. No tool transcripts or session databases."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sqlite3
import stat
from contextlib import ExitStack, closing
from datetime import datetime, timezone
from pathlib import Path

from .privacy import MAX_TEXT, clean

CODEX, CLAUDE, MANUAL = "Codex", "Claude Code", "Import"
MAX_LINE = 2 * 1024**2
MAX_IMPORT = 4 * 1024**2
MAX_STREAM = 256 * 1024**2
MAX_RESULT = 8 * 1024**2
MAX_EVENTS = 20000
_DIGEST_WINDOW = 4096
_FORBIDDEN = re.compile(
    r"(?i)(?:^\.|(?:^|[._-])(?:auth|access[_-]?token|credentials?|config|settings|"
    r"login|cookies?|passwords?|secrets?|keyring|private[_-]?key|tokens?)(?:[._-]|$))"
)
_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}\Z")
_HEADER = re.compile(rb'"type"\s*:\s*"([^"]+)"')
_VISIBLE = re.compile(rb'"type"\s*:\s*"(?:message|user_message|agent_message)"')
_UUID = re.compile(r"([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})\.jsonl(?:\.zst)?$", re.I)
_AMBIENT = re.compile(
    r"(?i)^\s*(?:# AGENTS\.md instructions|<(?:environment_context|system-reminder|"
    r"recommended_plugins|ide_selection|ide_opened_file)(?=[\s>]))"
)


def _checked(path: Path):
    """Reject symlinks, junctions and redirected ancestors, even for imports."""
    try:
        if ".." in path.parts:
            return None
        for parent in (*reversed(path.parents), path):
            info = parent.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
                return None
        return info
    except OSError:
        return None


def _regular(path: Path):
    info = _checked(path)
    if info and stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
        return info


def _manual(path: Path) -> bool:
    return path.suffix.lower() in {".md", ".json", ".jsonl"} and not _FORBIDDEN.search(path.name)


def _subagents(home: Path) -> set[str]:
    """Negative filter only. Never use a stale SQLite snapshot to allow access.

    A missing database, new schema or absent WAL rows simply leave more headers
    to check. No queries for prompts, titles, messages or other session data.
    """
    if not _checked(home):
        return set()
    result = set()
    for path in home.glob("state_[0-9]*.sqlite"):
        if not re.fullmatch(r"state_\d+\.sqlite", path.name):
            continue
        info = _regular(path)
        if not info or info.st_size > 256 * 1024**2:
            continue
        try:
            uri = path.as_uri() + "?mode=ro&immutable=1"
            with closing(sqlite3.connect(uri, uri=True, timeout=0)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA query_only=ON")
                if not db.execute(
                    "SELECT 1 FROM sqlite_schema WHERE name='threads' AND type='table'"
                ).fetchone():
                    continue
                rows = db.execute(
                    "SELECT id FROM threads WHERE source LIKE '%subagent%' AND length(id)=36 LIMIT 100000"
                )
                result.update(sid.lower() for (sid,) in rows if isinstance(sid, str))
        except (sqlite3.Error, OSError):
            continue
    return result


def _files(folder: Path, codex: bool, excluded=(), depth=0):
    info = _checked(folder)
    if not info or not stat.S_ISDIR(info.st_mode):
        return
    with os.scandir(folder) as entries:
        for entry in entries:
            name = entry.name
            if codex and depth < 3 and re.fullmatch(r"\d{2,4}", name):
                if entry.is_dir(follow_symlinks=False):
                    yield from _files(folder / name, True, excluded, depth + 1)
            elif (
                codex and name.startswith("rollout-") and name.endswith((".jsonl", ".jsonl.zst"))
            ) or (not codex and name.endswith(".jsonl") and not name.startswith(("agent-", "."))):
                if excluded and (m := _UUID.search(name)) and m[1].lower() in excluded:
                    continue
                if entry.is_file(follow_symlinks=False):
                    info = entry.stat(follow_symlinks=False)
                    if not getattr(info, "st_file_attributes", 0) & 1024:
                        yield folder / name


def discover(project: Path, imports: list[Path], enabled=None):
    """List candidate metadata only. parse() enforces membership on the source."""
    project = Path(project).absolute()
    info = _checked(project)
    if not info or not stat.S_ISDIR(info.st_mode):
        return
    if enabled is None:
        enabled = (CODEX, CLAUDE, MANUAL)
    codex = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").expanduser()
    claude = Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
    if CODEX in enabled and codex.is_absolute():
        excluded = _subagents(codex)
        for group in ("sessions", "archived_sessions"):
            for file in _files(codex / group, True, excluded):
                yield file, CODEX
    if CLAUDE in enabled and claude.is_absolute():
        slug = re.sub(r"[^a-zA-Z0-9]", "-", str(project))
        for file in _files(claude / "projects" / slug, False):
            yield file, CLAUDE
    if MANUAL in enabled:
        for path in dict.fromkeys(Path(p).absolute() for p in imports):
            if _manual(path) and _regular(path):
                yield path, MANUAL


def _same(value, root: Path) -> bool:
    if not isinstance(value, str) or not value or "\x00" in value:
        return False
    if os.name == "nt":
        value = value.removeprefix("\\\\?\\")
    candidate = Path(value)
    return candidate.is_absolute() and ".." not in candidate.parts and candidate == root


def _codex_scope(obj, project):
    if obj.get("type") != "session_meta" or not isinstance(obj.get("payload"), dict):
        return "", "invalid"
    meta = obj["payload"]
    sid = meta.get("id") or meta.get("session_id")
    if (
        meta.get("source") not in ("cli", "desktop", "vscode", "appServer", "app_server", None)
        or meta.get("thread_source") not in ("user", "realtime_voice", None)
        or any(
            meta.get(k) for k in ("agent_nickname", "agent_path", "parent_thread_id", "subagent")
        )
    ):
        return "", "internal"
    if not isinstance(sid, str) or not _ID.fullmatch(sid) or clean(sid) != sid:
        return "", "invalid"
    roots = meta.get("runtime_workspace_roots")
    if not (
        _same(meta.get("cwd"), project)
        or isinstance(roots, list)
        and len(roots) == 1
        and _same(roots[0], project)
    ):
        return "", "unrelated"
    return sid, ""


def _text(value, kind="text"):
    if isinstance(value, str):
        return clean(value)
    if not isinstance(value, list):
        return ""
    # Strip entire known ambient blocks. Inspect other blocks together so
    # credentials split between a label and its value cannot survive masking.
    parts = []
    for part in value:
        if isinstance(part, dict) and part.get("type") == kind and _public(part):
            text = part.get("text")
            if isinstance(text, str) and not _AMBIENT.match(text):
                parts.append(text)
    return clean("\n".join(parts))


def _stamp(raw):
    if not isinstance(raw, str) or len(raw) > 48:
        raise ValueError("timestamp")
    when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if when.tzinfo is None:
        raise ValueError("missing timezone")
    return when.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _public(row):
    return (
        row.get("recipient") in (None, "all")
        and row.get("phase") in (None, "final_answer", "commentary")
        and row.get("channel") in (None, "final", "commentary")
        and not any(row.get(key) for key in ("hidden", "isMeta", "isSidechain", "agentId"))
    )


def _codex(obj):
    family = obj.get("type")
    p = obj.get("payload")
    if not isinstance(p, dict):
        return None
    kind = p.get("type")
    if not _public(obj) or not _public(p):
        return None
    if family == "response_item" and kind == "message" and p.get("role") in ("user", "assistant"):
        role = p["role"]
        text = _text(p.get("content"), "input_text" if role == "user" else "output_text")
    elif family == "event_msg" and kind in ("agent_message", "user_message"):
        role = "user" if kind == "user_message" else "assistant"
        text = clean(p.get("message"))
    else:
        return None
    if role == "assistant" and "commentary" in (p.get("phase"), p.get("channel")):
        role = "progress"
    return role, text, family


def _claude(obj, project, state):
    role = obj.get("type")
    if role not in ("assistant", "user"):
        return None
    if not _public(obj) or any(
        obj.get(k)
        for k in (
            "isCompactSummary",
            "toolUseResult",
            "sourceToolAssistantUUID",
            "isApiErrorMessage",
        )
    ):
        return None
    if not _same(obj.get("cwd"), project):
        if "sid" not in state:
            state["reason"] = "unrelated"
        return None
    sid = obj.get("sessionId")
    if "sid" in state:
        if state["sid"] != sid:
            return None
    elif not isinstance(sid, str) or not _ID.fullmatch(sid) or clean(sid) != sid:
        return None
    state["sid"] = sid
    msg = obj.get("message")
    if not isinstance(msg, dict) or msg.get("role") != role or not _public(msg):
        return None
    return role, _text(msg.get("content")), CLAUDE


class _Batch:
    """Bound output retained by one parse call and deduplicate visible mirrors."""

    def __init__(self, state):
        self.state = state
        self.events = []
        self.length = 0
        self.seen = set()

    def add(self, role, text, family, stamp):
        if not text:
            self.state["skipped"] += 1
            return
        author = "user" if role == "user" else "assistant"
        fingerprint = hashlib.sha256((author + text).encode()).hexdigest()
        key = (stamp, fingerprint)
        if self.state.get("last_digest") == fingerprint:
            old_time = self.state["last_time"]
            delay = (
                datetime.fromisoformat(stamp) - datetime.fromisoformat(old_time)
            ).total_seconds()
            if not delay or (self.state["last_family"] != family and abs(delay) <= 60):
                if self.events and role == "progress":
                    self.events[-1]["role"] = role
                return
        if key in self.seen:
            return
        self.length += len(text.encode("utf-8"))
        if self.length > MAX_RESULT or len(self.events) >= MAX_EVENTS:
            raise OverflowError
        self.seen.add(key)
        self.state.update(last_digest=fingerprint, last_time=stamp, last_family=family)
        self.events.append(dict(sid=self.state["sid"], stamp=stamp, role=role, text=text))


def _manual_import(file, path, info):
    if info.st_size > MAX_IMPORT:
        raise OverflowError
    raw = file.read(MAX_IMPORT + 1)
    if len(raw) > MAX_IMPORT:
        raise OverflowError
    data = raw.decode("utf-8-sig")
    state = dict(
        offset=len(raw), skipped=0, reason="", sid="import-" + hashlib.sha256(raw).hexdigest()[:24]
    )
    batch = _Batch(state)
    fallback = datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(
        timespec="microseconds"
    )
    if path.suffix.lower() == ".md":
        if len(data) > MAX_TEXT:
            raise OverflowError
        batch.add("user", clean(data), MANUAL, fallback)
    else:
        if path.suffix.lower() == ".jsonl":
            rows = (json.loads(row) for row in data.splitlines() if row.strip())
        else:
            obj = json.loads(data)
            rows = obj.get("messages", [obj]) if isinstance(obj, dict) else obj
            if not isinstance(rows, list):
                raise ValueError("messages")
        for row in rows:
            if not isinstance(row, dict):
                continue
            role = row.get("role")
            if (
                role not in ("user", "assistant", "progress")
                or not _public(row)
                or row.get("type") not in (None, "message", "text")
            ):
                continue
            text = _text(row.get("content", row.get("text")))
            stamp = _stamp(row["timestamp"]) if row.get("timestamp") else fallback
            batch.add(role, text, MANUAL, stamp)
    if not batch.events:
        state["reason"] = "redacted" if state["skipped"] else "empty"
    return batch.events, state


def _edge(stream, offset):
    """Caller owns stream. On return the file position is exactly offset."""
    head = min(offset, _DIGEST_WINDOW)
    stream.seek(0)
    digest = hashlib.sha256(stream.read(head))
    stream.seek(max(offset - _DIGEST_WINDOW, 0))
    digest.update(stream.read(head))
    return digest.hexdigest()


def _lines(stream, state, limit):
    """Finish complete lines only. Skip huge tool payloads in bounded chunks."""
    while state["offset"] < limit:
        length = 0
        while True:
            line = stream.readline(MAX_LINE + 1)
            length += len(line)
            if not line:
                return
            if state["offset"] + length > MAX_STREAM:
                raise OverflowError
            if line.endswith(b"\n"):
                break
            if len(line) <= MAX_LINE:
                return
        state["offset"] += length
        if length > MAX_LINE:
            if state["offset"] == length:
                raise OverflowError
            state["skipped"] += 1
            continue
        yield line


def _session(file, agent, project, state, limit):
    batch = _Batch(state)
    for line in _lines(file, state, limit):
        if agent == CODEX and "sid" not in state:
            head = json.loads(line)
            if not isinstance(head, dict):
                raise ValueError("metadata")
            sid, reason = _codex_scope(head, project)
            if reason:
                state["reason"] = reason
                return [], state
            state["sid"] = sid
            continue
        if agent == CODEX and not _VISIBLE.search(line[:512]):
            continue
        if agent == CLAUDE:
            marker = _HEADER.search(line[:1024])
            if marker and marker[1] in (
                b"progress",
                b"file-history-snapshot",
                b"queue-operation",
                b"system",
                b"summary",
                b"attachment",
            ):
                continue
        try:
            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue
            message = _codex(obj) if agent == CODEX else _claude(obj, project, state)
            if state["reason"]:
                return [], state
            if message:
                batch.add(*message, _stamp(obj.get("timestamp")))
        except (ValueError, RecursionError):
            state["skipped"] += 1
    if not batch.events and not state.get("last_digest"):
        state["reason"] = "redacted" if state["skipped"] else "empty"
    return batch.events, state


def parse(
    path: Path, agent: str, project: Path, cursor: dict | None = None
) -> tuple[list[dict], dict]:
    """Return sanitized events and a JSON-compatible checkpoint for this source."""
    path, project = Path(path).absolute(), Path(project).absolute()
    state = dict(offset=0, reason="", skipped=0)
    if (
        agent not in (CODEX, CLAUDE, MANUAL)
        or agent == MANUAL
        and not _manual(path)
        or agent != MANUAL
        and not (path.suffix == ".jsonl" or agent == CODEX and path.name.endswith(".jsonl.zst"))
    ):
        return [], dict(state, reason="invalid")
    try:
        with ExitStack() as stack:
            # Project is a comparison value, never traversed. Discovery verified
            # it once. Re-check every actual input component before each open.
            original = _regular(path)
            if not original:
                return [], dict(state, reason="invalid")
            file = stack.enter_context(path.open("rb"))
            info = os.fstat(file.fileno())
            if not os.path.samestat(original, info) or info.st_nlink != 1:
                return [], dict(state, reason="invalid")
            if agent == MANUAL:
                return _manual_import(file, path, info)
            if info.st_size > MAX_STREAM:
                raise OverflowError
            compressed = path.suffix == ".zst"
            if compressed:
                import zstandard

                stream = zstandard.ZstdDecompressor(max_window_size=64 * 1024**2).stream_reader(
                    file, read_across_frames=True, closefd=False
                )
                file = stack.enter_context(io.BufferedReader(stream))
            binding = hashlib.sha256((agent + "\0" + str(project)).encode()).hexdigest()
            state["binding"] = binding
            if cursor and not compressed and cursor.get("binding") == binding and cursor.get("sid"):
                offset = cursor.get("offset", 0)
                if (
                    isinstance(offset, int)
                    and 0 < offset <= info.st_size
                    and _edge(file, offset) == cursor.get("edge")
                ):
                    state = dict(cursor, skipped=0, reason="")
                else:
                    file.seek(0)
            events, state = _session(
                file, agent, project, state, MAX_STREAM if compressed else info.st_size
            )
            if not compressed:
                state["edge"] = _edge(file, state["offset"])
            return events, state
    except OverflowError:
        return [], dict(offset=0, reason="oversize", skipped=0)
    except (ValueError, TypeError, RecursionError, EOFError):
        return [], dict(offset=0, reason="invalid", skipped=0)
    except Exception as exc:
        # Lazy optional codec. Report damage, but do not hide OS or dependency errors.
        if type(exc).__module__.startswith("zstandard"):
            return [], dict(offset=0, reason="invalid", skipped=0)
        raise
