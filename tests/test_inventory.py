"""Synthetic inventory fixtures only. No installed databases or transcripts."""

from __future__ import annotations

import os
import sqlite3
import time
from contextlib import closing

import pytest

from agenthandoff import inventory

SID = "00000000-0000-4000-a000-000000000000"


def rollout(home, sid=SID, archived=False, compressed=False):
    folder = home / ("archived_sessions" if archived else "sessions/2025/01/01")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"rollout-2025-01-01T10-20-30-{sid}.jsonl"
    if compressed:
        path = path.with_suffix(".jsonl.zst")
    path.write_bytes(b"not a transcript")
    previous = time.time() - 48 * 3600
    os.utime(path, (previous, previous))
    return path


def state(home, path, source="vscode", archived=0, forked=None):
    with closing(sqlite3.connect(home / "state_5.sqlite")) as db:
        db.execute(
            "CREATE TABLE threads(id TEXT, source TEXT, cwd TEXT, archived INTEGER,"
            "forked_from_id TEXT, rollout_path TEXT, title TEXT)"
        )
        db.execute(
            "INSERT INTO threads VALUES(?,?,?,?,?,?,?)",
            (
                SID,
                source,
                str(home / "Example"),
                archived,
                forked,
                str(path).removesuffix(".zst"),
                "unrelated",
            ),
        )
        db.commit()


def test_split_scope_and_classify_without_reading_content(tmp_path, monkeypatch):
    home = tmp_path / "home"
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "bin").write_bytes(b"x" * 14)
    path = rollout(home, archived=True, compressed=True)
    state(home, path, archived=1, forked="parent")
    for suffix in ["", "-wal", "-shm", "-journal"]:
        (home / ("thread_history_1.sqlite" + suffix)).write_bytes(b"x" * 10)
    (home / "log.sqlite-wal").write_bytes(b"x" * 25)
    (home / "extra").write_bytes(b"x" * 33)
    (home / "sessions").mkdir()
    (home / "sessions/archive.jsonl").write_bytes(b"x" * 10)
    before = {p: p.stat().st_mtime_ns for p in home.rglob("*")}
    monkeypatch.setattr(inventory, "_physical", lambda p, s: s.st_size // 2)
    original = inventory.sqlite3.connect
    queries = []

    def readonly(lookup, **kwargs):
        assert lookup.endswith("state_5.sqlite?mode=ro&immutable=1")
        db = original(lookup, **kwargs)
        db.set_trace_callback(queries.append)
        return db

    monkeypatch.setattr(inventory.sqlite3, "connect", readonly)
    report = inventory.scan(home, extra_roots=(home, home / "sessions", runtime, runtime))
    assert report.errors == 0
    assert len(report.sessions) == 1
    session = report.sessions[0]
    assert session.kind == "main" and session.archived and session.branch and session.compressed
    assert session.project == "Example" and not session.protected
    assert (
        session.path == path and session.session_id == SID and session.size == path.stat().st_size
    )
    assert session.physical == report.sessions_bytes == path.stat().st_size // 2
    assert report.history_bytes == 20
    assert report.other_db_bytes == (home / "state_5.sqlite").stat().st_size // 2 + 12
    assert report.runtime_bytes == 7 and report.other_bytes == 21
    assert report.total == sum(
        (
            report.sessions_bytes,
            report.history_bytes,
            report.other_db_bytes,
            report.runtime_bytes,
            report.other_bytes,
        )
    )
    assert report.logical == sum(p.stat().st_size for p in tmp_path.rglob("*") if p.is_file())
    assert before == {p: p.stat().st_mtime_ns for p in home.rglob("*")}
    assert queries and not any("title" in query.lower() for query in queries)


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        ('{"subagent":"guardian"}', "approval"),
        ('{"subagent":{"thread_spawn":{}}}', "agent"),
        ("unknown", "unknown"),
    ],
)
def test_protected_sources(tmp_path, source, kind):
    path = rollout(tmp_path)
    state(tmp_path, path, source)
    (session,) = inventory.scan(tmp_path).sessions
    assert session.protected and session.kind == kind


def test_recent_duplicate_unmapped_or_mismatched(tmp_path):
    path = rollout(tmp_path)
    assert inventory.scan(tmp_path).sessions[0].protected
    state(tmp_path, path)
    assert not inventory.scan(tmp_path).sessions[0].protected
    os.utime(path)
    assert inventory.scan(tmp_path).sessions[0].protected
    rollout(tmp_path)
    rollout(tmp_path, compressed=True)
    items = inventory.scan(tmp_path).sessions
    assert len(items) == 2 and all(s.protected for s in items)
    path.unlink()
    with closing(sqlite3.connect(tmp_path / "state_5.sqlite")) as db:
        db.execute("UPDATE threads SET rollout_path='other'")
        db.commit()
    assert inventory.scan(tmp_path).sessions[0].protected


def test_newest_unreadable_state_does_not_enable_fallback(tmp_path):
    state(tmp_path, rollout(tmp_path))
    (tmp_path / "state_10.sqlite").write_bytes(b"not sqlite")
    report = inventory.scan(tmp_path)
    assert report.errors == 1 and report.sessions[0].protected
    assert not list(tmp_path.glob("*.sqlite-*"))


def test_multiply_linked_files_count_once_and_never_eligible(tmp_path):
    path = rollout(tmp_path / "home")
    state(tmp_path / "home", path)
    try:
        os.link(path, tmp_path / "copy")
    except OSError:
        pytest.skip("Hard links unavailable")
    report = inventory.scan(tmp_path / "home", extra_roots=(tmp_path,))
    assert report.runtime_bytes == 0 and report.sessions[0].protected


def test_redirected_directories_and_ancestors(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    rollout(tmp_path / "outside")
    linked = home / "link"
    try:
        linked.symlink_to(tmp_path / "outside", target_is_directory=True)
    except OSError:
        if os.name != "nt":
            pytest.skip("Directory symlinks unavailable")
        import _winapi

        _winapi.CreateJunction(str(tmp_path / "outside"), str(linked))
    assert inventory.scan(home).logical == 0
    assert inventory.scan(linked / "sessions").errors == 1


def test_missing_folder(tmp_path):
    report = inventory.scan(tmp_path / "missing")
    assert report.total == 0 and report.errors == 1


def test_runtime_candidates_use_namespaced_roots_only(tmp_path, monkeypatch):
    local = tmp_path / "AppData/Local"
    cache = tmp_path / ".cache/codex-runtimes"
    runtime = local / "OpenAI/Codex"
    package = local / "Packages/OpenAI.Codex_0123456789abc"
    app = tmp_path / "WindowsApps/package"
    for root in (
        cache,
        runtime,
        package,
        app,
        local / "Codex",
        local / "Packages/OpenAI.Codex_foo",
    ):
        root.mkdir(parents=True)
    monkeypatch.setattr(inventory, "_windows_app_paths", lambda family: [app])
    assert inventory._discover(tmp_path, windows=True) == (cache, runtime, package, app)
    assert inventory._discover(tmp_path, windows=False) == (cache,)
