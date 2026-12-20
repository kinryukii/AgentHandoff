"""Incremental local snapshot. Publication is a separate explicit operation."""

from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import subprocess
import time
import zlib
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import adapters, drive, memory, privacy
from .store import (
    Blocked,
    atomic,
    check_path,
    database,
    digest,
    home,
    location,
    meta,
    target,
    validate,
)


def utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def git_context(root: Path) -> str:
    exe = shutil.which("git")
    if not exe or not (root / ".git").exists():
        return ""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1")
    cmd = [
        exe,
        "-C",
        str(root),
        "--no-pager",
        "--no-optional-locks",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.hooksPath=" + os.devnull,
        "-c",
        "core.quotePath=false",
    ]

    def read(*args):
        result = subprocess.run(
            [*cmd, *args],
            stdout=subprocess.PIPE,
            check=False,
            stderr=subprocess.DEVNULL,
            timeout=10,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.stdout.decode("utf-8", "replace") if not result.returncode else ""

    try:
        status = read(
            "status",
            "--porcelain=v1",
            "--branch",
            "--untracked-files=normal",
            "--ignore-submodules=all",
            "--no-renames",
        )
        log = read("log", "-5", "--format=%h %cs %s", "--no-show-signature")
    except (OSError, subprocess.TimeoutExpired):
        return ""
    lines = []
    for s in [*status.splitlines()[:201], *log.splitlines()]:
        if re.search(
            r"(?i)private|token|\.key\b|\.pem\b|\.pfx\b|secret|auth\.|password|credential", s
        ):
            continue
        if text := privacy.clean(s):
            lines.append(text[:250])
    if status.count("\n") > 201:
        lines.append("…")
    return "\n".join(lines)


def fingerprint(p: dict, lang: str) -> str:
    options = [
        p[k] for k in ("path", "name", "agents", "progress", "git", "imports", "reports", "note")
    ]
    return digest(json.dumps([options, lang], ensure_ascii=False).encode())


def _key(path: Path) -> str:
    return digest(os.fsencode(os.path.normcase(str(path.absolute()))))


def _store(db, path: str, body: str) -> bool:
    raw = body.encode("utf-8")
    sha = digest(raw)
    if db.execute("SELECT 1 FROM files WHERE path=? AND sha=?", (path, sha)).fetchone():
        return False
    if len(raw) > 8 * 1024**2 or privacy.unsafe(body):
        raise Blocked("unsafe")
    db.execute(
        "INSERT OR REPLACE INTO files VALUES(?,?,?,?,0)",
        (path, sha, len(raw), zlib.compress(raw, 1)),
    )
    return True


def _report(db, path: Path, stat):
    check_path(path)
    if (
        path.suffix.lower() != ".md"
        or path.name.startswith(".")
        or stat.st_size > 128 * 1024
        or path.is_relative_to(home())
        or stat.st_nlink != 1
    ):
        return "invalid"
    try:
        raw = path.read_bytes().decode("utf-8-sig")
    except UnicodeError:
        return "invalid"
    title, text = privacy.clean(path.stem), privacy.clean(raw)
    if not text or not title or len(title) > 100:
        return "redacted"
    key = "Reports/" + _key(path)[:20] + ".md"
    stamp = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(timespec="seconds")
    _store(db, key, f"# {memory._inline(title)}\n\n{stamp}\n\n{memory._literal(text)}\n")
    db.execute("INSERT OR REPLACE INTO reports VALUES(?,?,?)", (key, title, stamp))
    return ""


def _ingest(db, p, full, notify, stats):
    root = Path(p["path"])
    if not root.is_dir():
        raise Blocked("invalid")
    paths = [Path(s) for s in p["imports"]]
    if any(path.is_relative_to(home()) for path in paths):
        raise Blocked("unsafe")
    streams = adapters.discover(root, paths, p["agents"])
    sources = itertools.chain(streams, ((Path(s), "Report") for s in p["reports"]))
    dirty = set()
    changed_reports = False

    def omit_report(path):
        relative = "Reports/" + _key(path)[:20] + ".md"
        db.execute("DELETE FROM files WHERE path=?", (relative,))
        return bool(db.execute("DELETE FROM reports WHERE path=?", (relative,)).rowcount)

    for i, (path, agent) in enumerate(sources, 1):
        notify(i, 0, path.name)
        key = agent + _key(path)
        try:
            stat = path.lstat()
        except FileNotFoundError:
            stats["missing"] += 1
            if agent == "Report":
                changed_reports |= omit_report(path)
                db.execute("DELETE FROM sources WHERE key=?", (key,))
            continue
        old = db.execute("SELECT size,mtime,cursor FROM sources WHERE key=?", (key,)).fetchone()
        if not full and old and (stat.st_size, stat.st_mtime_ns) == tuple(old)[:2]:
            stats["unchanged"] += 1
            continue
        if agent == "Report":
            reason = _report(db, path, stat)
            cur = {"reason": reason}
            if not reason:
                changed_reports = True
                stats["reports"] += 1
            else:
                changed_reports |= omit_report(path)
        else:
            cursor = json.loads(old["cursor"]) if old and not full else None
            events, cur = adapters.parse(path, agent, root, cursor)
            stats["skipped"] += int(cur.get("skipped", 0))
            for e in events:
                if not p["progress"] and e["role"] == "progress":
                    continue
                sid = agent + "/" + str(e["sid"])
                values = (sid, agent, e["stamp"], e["role"], e["text"])
                uid = digest(json.dumps(values, ensure_ascii=False).encode())
                if db.execute(
                    "INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?)", (*values, uid)
                ).rowcount:
                    stats["added"] += 1
                    dirty.add(sid)
            del events
        if cur.get("reason"):
            stats[cur["reason"]] += 1
        db.execute(
            "INSERT OR REPLACE INTO sources VALUES(?,?,?,?)",
            (key, stat.st_size, stat.st_mtime_ns, json.dumps(cur)),
        )
    return dirty, changed_reports


def quiet(*_):
    pass


def synchronize(project: dict, lang: str, full=False, notify=quiet) -> dict:
    start = time.perf_counter()
    validate(project)
    stats = Counter()
    folder = location(project) / "memory"
    with database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        options = fingerprint(project, lang)
        policy = digest(
            json.dumps(
                [
                    project["agents"],
                    project["progress"],
                    project["git"],
                    project["imports"],
                    project["reports"],
                ]
            ).encode()
        )
        if meta(db, "policy") not in ("", policy):
            # Discard only the app's derived snapshot when the user narrows the source list.
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                name = row[0]
                if name in ("events", "reports", "files", "sources") or re.fullmatch(
                    "ah_memory_[a-z_]+", name
                ):
                    db.execute(f"DELETE FROM {name}")
            full = True
        dirty, reports = _ingest(db, project, full, notify, stats)
        git = git_context(Path(project["path"])) if project["git"] else ""
        note = privacy.clean(project["note"])
        if project["note"].strip() and not note:
            raise Blocked("unsafe")
        if full or dirty or reports or options != meta(db, "options") or git != meta(db, "git"):
            now = utc()
            if full or lang != meta(db, "lang"):
                dirty = {r[0] for r in db.execute("SELECT DISTINCT sid FROM events")}
            notify(0, 0, "Markdown")
            emitted = set()

            def render_file(key, body):
                emitted.add(key)
                _store(db, key, body)

            memory.render(db, render_file, project["name"], lang, dirty, now, git, note)
            for (path,) in db.execute(
                "SELECT path FROM files WHERE path NOT LIKE 'Reports/%'"
            ).fetchall():
                if path == "SyncStatus.json" or path in emitted:
                    continue
                if full or lang != meta(db, "lang") or re.fullmatch(r"[A-Z_]+-\d+\.md", path):
                    db.execute("DELETE FROM files WHERE path=?", (path,))
            now = db.execute("SELECT generated FROM ah_memory_meta WHERE id=1").fetchone()[0]
            if not git:
                db.execute("DELETE FROM files WHERE path='CodeChanges/GIT.md'")
            for key, value in (
                ("options", options),
                ("policy", policy),
                ("lang", lang),
                ("git", git),
                ("snapshot", now),
            ):
                meta(db, key, value)
            _store(
                db,
                "SyncStatus.json",
                json.dumps(
                    {
                        "snapshot_utc": now,
                        "scope": "local",
                        "messages": db.execute("SELECT count(*) FROM events").fetchone()[0],
                    },
                    indent=2,
                ),
            )
        db.commit()
        # A crash between committing the database and replacing a file leaves a durable queue.
        for row in db.execute(
            "SELECT path,body,sha FROM files WHERE materialized=0 OR ?", (int(full),)
        ):
            dest = target(folder, row["path"])
            if not (
                dest.is_file()
                and dest.stat().st_size <= 8 * 1024**2
                and digest(dest.read_bytes()) == row["sha"]
            ):
                atomic(dest, zlib.decompress(row["body"]))
                stats["written"] += 1
            db.execute("UPDATE files SET materialized=1 WHERE path=?", (row["path"],))
        db.commit()
        counts = dict(db.execute("SELECT agent,count(DISTINCT sid) FROM events GROUP BY agent"))
        count, total = db.execute("SELECT count(*),coalesce(sum(size),0) FROM files").fetchone()
        snapshot = meta(db, "snapshot")
        result = dict(
            counts=counts,
            files=count,
            size=total,
            stats=dict(stats),
            seconds=round(time.perf_counter() - start, 3),
            snapshot=snapshot,
            time=utc(),
            options=options,
        )
        return result


def manifest(project, lang):
    validate(project)
    with database(project) as db:
        if (
            meta(db, "options") != fingerprint(project, lang)
            or db.execute("SELECT 1 FROM files WHERE materialized=0").fetchone()
        ):
            raise Blocked("resync")
        return dict(db.execute("SELECT path,sha FROM files ORDER BY path"))


def preview(project, relative, sha):
    file = target(location(project) / "memory", relative)
    if file.stat().st_size > 8 * 1024**2:
        raise Blocked("unsafe")
    data = file.read_bytes()
    if digest(data) != sha:
        raise Blocked("resync")
    return data.decode("utf8")


def publish(project, lang, account, reviewed, notify=quiet, full=False):
    if not reviewed or manifest(project, lang) != reviewed:
        raise Blocked("resync")
    root, binding = Path(account["root"]), account["binding"]
    with database(project) as db:
        previous = dict(db.execute("SELECT path,sha FROM remote WHERE binding=?", (binding,)))
        for i, (path, sha) in enumerate(reviewed.items(), 1):
            if full or previous.get(path) != sha:
                notify(i, len(reviewed), path)
                if privacy.unsafe(preview(project, path, sha)):
                    raise Blocked("unsafe")
        sent = drive.publish(
            root,
            binding,
            project["slug"],
            location(project) / "memory",
            reviewed,
            previous,
            notify,
            full,
        )
        db.executemany(
            "INSERT OR REPLACE INTO remote VALUES(?,?,?)",
            ((binding, k, v) for k, v in sent.items() if previous.get(k) != v),
        )
        return sum(previous.get(k) != v for k, v in sent.items())
