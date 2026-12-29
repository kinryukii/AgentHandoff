"""Local evidence finder. Categories are textual clues, never proof of execution or consent."""

from __future__ import annotations

import posixpath
import re
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing
from dataclasses import dataclass
from io import StringIO
from pathlib import PurePosixPath
from urllib.parse import unquote

from . import engine, find_memory, store

CATEGORIES = (
    "all",
    "requirement",
    "correction",
    "decision",
    "failure",
    "verification",
    "result",
    "other",
)


@dataclass(frozen=True)
class Evidence:
    file: str
    line: int
    excerpt: str
    category: str
    session_id: str
    related: tuple[str, ...]
    date: str


# Match explicit markers. In particular, instructions to run a test are not a pass.
_LABEL = re.compile(
    r"^(?:(?:[-*+]|\d{1,3}[.)])\s+|#{1,6}\s+)?(?:\*\*)?(?:"
    r"(?P<correction>correction|retraction|erratum|更正|纠正|修正|撤回|訂正|取り消し)|"
    r"(?P<requirement>requirement|request|要求|需求|要件|依頼)|"
    r"(?P<decision>decision|decided|决策|决定|已决定|決定|採用)|"
    r"(?P<failure>failed attempt|failure|regression|counterexample|失败尝试|失败原因|失败|反例|失敗|反証)|"
    r"(?P<verification>test results?|verification|verified|验收结果|验证结果|测试结果|验证|検証結果|検証)|"
    r"(?P<result>results?|findings?|outcome|结论|结果|实验结果|実験結果|結論|結果)"
    r")(?:\*\*)?\s*[:：](?:\*\*)?\s*(?=\S)",
    re.IGNORECASE,
)
_DATE = re.compile(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)")
_SID = re.compile(
    r"(?<![0-9a-f])(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9a-f]{24})(?![0-9a-f])", re.I
)
_LINK = re.compile(r"\]\(([^()\r\n]{1,400})\)")
_PREFIX = re.compile(
    r"^(?:请(?:你|帮我|把)|我需要|我希望|不要|必须|please\s|I need\s|we need\s|必ず|お願い)", re.I
)
_OWNER = re.compile(
    r"^#{1,4}\s*(用户|User|ユーザー|Assistant|助手|答复|アシスタント|Progress|进度|進捗)(?:\s|[·:：]|$)",
    re.I,
)


def _document(name: str) -> bool:
    return bool(find_memory._DOCUMENT.fullmatch(name))


def _safe(name):
    path = PurePosixPath(name)
    return (
        path.suffix == ".md"
        and path.as_posix() == name
        and not path.is_absolute()
        and ".." not in path.parts
        and "\\" not in name
        and ":" not in name
        and name.isprintable()
    )


def _manifest(project):
    store.validate(project)
    db_path = store.location(project) / "state.sqlite3"
    find_memory._ordinary(db_path)
    for suffix in ("-wal", "-journal"):
        side = db_path.with_name(db_path.name + suffix)
        store.check_path(side)
        if side.exists() and find_memory._ordinary(side).st_size:
            raise store.Blocked("resync")
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        lang = store.meta(db, "lang")
        options = store.meta(db, "options")
        # Some older snapshots record the language only in the policy fingerprint.
        choices = (lang,) if lang else ("en", "zh", "ja")
        last = project.get("last", {})
        if (
            not any(
                k in {"en", "zh", "ja"} and engine.fingerprint(project, k) == options
                for k in choices
            )
            or options != last.get("options", options)
            or (last.get("snapshot") and last["snapshot"] != store.meta(db, "snapshot"))
            or db.execute("SELECT 1 FROM files WHERE materialized IS NOT 1").fetchone()
        ):
            raise store.Blocked("resync")
        return {
            name: sha
            for name, sha in db.execute("SELECT path,sha FROM files ORDER BY path")
            if _safe(name) and _document(name)
        }


def _read(project, name, sha):
    return find_memory._read(store.target(store.location(project) / "memory", name), sha)


def _links(name, line, known):
    result = []
    for raw in _LINK.findall(line[:4096]):
        href = unquote(raw.partition("#")[0].strip())
        if not href or "\\" in href or ":" in href or href.startswith("/"):
            continue
        target = posixpath.normpath(posixpath.join(posixpath.dirname(name), href))
        if (
            target != name
            and _safe(target)
            and target not in result
            and (known is None or target in known)
        ):
            result.append(target)
            if len(result) == 6:
                break
    return tuple(result)


def _classify(line, owner):
    marker = _LABEL.match(line[:300])
    if marker and marker.lastgroup:
        return marker.lastgroup
    if owner == "user":
        if line.startswith(("不是，我", "不是 我", "我的意思是", "不对，", "不对。", "違います")):
            return "correction"
        if _PREFIX.match(line):
            return "requirement"
    return "other"


def _lines(name, text, query=None, category="all", known=None):
    match_id = _SID.search(PurePosixPath(name).stem)
    sid = match_id[0] if match_id else ""
    file_date = _DATE.search(name.replace("/", "-"))
    date = file_date[0] if file_date else ""
    match_file = bool(query and query.search(f"{name} {sid}"))
    owner = ""
    fence = ""
    for n, line in enumerate(StringIO(text), 1):
        body = line.strip()
        if not body:
            continue
        if line.startswith("#") and (m := _OWNER.match(line)):
            owner = "user" if m[1].casefold() in ("user", "用户", "ユーザー") else "other"
            fence = ""
        if line.startswith("#") or (n < 6 and body[:1].isdigit()):
            if d := _DATE.search(body[:200]):
                date = d[0]
            if not sid and n < 6 and (s := _SID.search(body[:200])):
                sid = s[0]
        if body.startswith((chr(96) * 3, "~~~")):
            if not fence:
                fence = body[:3]
            elif body.startswith(fence):
                fence = ""
            continue
        exact = query.search(line) if query else None
        if query and not exact and not match_file and not query.search(date):
            continue
        clue = "other" if fence else _classify(body, owner)
        if category != "all" and category != clue:
            continue
        links = _links(name, line, known) if "](" in line and not fence else ()
        linked = _SID.search(links[0]) if links and not sid else None
        excerpt = find_memory._snippet(line, exact) if exact else body[:220]
        yield Evidence(name, n, excerpt, clue, linked[0] if linked else sid, links, date)


def analyze(documents: Iterable[tuple[str, str]]) -> Iterator[Evidence]:
    """Process only the caller's already sanitized Markdown. No filesystem access."""
    for path, text in documents:
        name = str(path)
        if not _safe(name):
            raise store.Blocked("unsafe")
        yield from _lines(name, text)


def search(project, query, category="all", notify=None, limit=200) -> list[Evidence]:
    """Browse or search original lines, session IDs, dates and source filenames."""
    query = query.strip()
    if category not in CATEGORIES or len(query) > 160:
        raise store.Blocked("invalid")
    if limit <= 0:
        return []
    term = re.compile(re.escape(query), re.I) if query else None
    hits = []
    try:
        manifest = _manifest(project)
        # Search source conversations and reports before derivative navigation pages.
        ordered = sorted(
            sorted(manifest, reverse=True), key=lambda k: (not bool(_SID.search(k)), "/" not in k)
        )
        for i, name in enumerate(ordered):
            if notify:
                notify(i, len(ordered), "")
            text = _read(project, name, manifest[name])
            for hit in _lines(name, text, term, category, manifest):
                hits.append(hit)
                if len(hits) >= min(limit, 200):
                    return hits
        if notify:
            notify(len(ordered), len(ordered), "")
        return hits
    except (sqlite3.Error, FileNotFoundError, UnicodeError) as exc:
        raise store.Blocked("resync") from exc


def context(project, hit: Evidence) -> str:
    """Revalidate the source and render a bounded, plain-text window around a result."""
    try:
        manifest = _manifest(project)
        if hit.file not in manifest or hit.line <= 0:
            raise store.Blocked("invalid")
        text = _read(project, hit.file, manifest[hit.file])
    except (sqlite3.Error, FileNotFoundError, UnicodeError) as exc:
        raise store.Blocked("resync") from exc
    lines = []
    for n, line in enumerate(StringIO(text), 1):
        if n < hit.line - 3:
            continue
        if n > hit.line + 3:
            break
        start = 0
        if n == hit.line:
            offset = line.find(hit.excerpt.strip("…"))
            if offset < 0:
                raise store.Blocked("resync")
            start = max(0, offset - 250)
        fragment = line.rstrip()[start : start + 900]
        lines.append(f"{'›' if n == hit.line else ' '} {n:>4}  {fragment}")
    if not any(s.startswith("›") for s in lines):
        raise store.Blocked("resync")
    return "\n".join(lines)


def reference(project, hit: Evidence, name: str) -> str:
    """Open an existing generated reference only after rechecking the actual source link."""
    manifest = _manifest(project)
    if name not in hit.related or name not in manifest or hit.file not in manifest:
        raise store.Blocked("unsafe")
    source = _read(project, hit.file, manifest[hit.file])
    for i, line in enumerate(StringIO(source), 1):
        if i == hit.line:
            if name in _links(hit.file, line, manifest):
                return _read(project, name, manifest[name])
            break
    raise store.Blocked("resync")
