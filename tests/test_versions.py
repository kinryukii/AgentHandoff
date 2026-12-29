"""Synthetic desktop destinations only. Never read a real profile or account."""

import json
import os

import pytest

from agenthandoff import drive, store
from agenthandoff.versions import Versions

DOCS = {
    "Conversations/a.md": b"Consider a bounded queue.",
    "Conversations/b.md": b"Consider a bounded queue.",
    "Experience/retry.md": b"Test a retry after an interrupted write.",
    "INDEX.md": b"# Conversations\n\n[Discussion](Conversations/a.md)\n",
}


def quiet(*args):
    pass


@pytest.fixture
def backend(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    root = tmp_path / "My Drive"
    root.mkdir()
    account = {"root": str(root), "binding": drive.bind(root)}
    base = root / "AgentHandoff"
    drive._target(base, account["binding"], "demo", create=True)
    return Versions(account, "demo")


def files(folder):
    return {
        p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    }


def test_incremental_isolated_history(backend, tmp_path):
    v = backend
    base = v.root.parents[1]
    original = files(base)
    assert v.list() == [] and not v.root.exists()
    first = v.publish(DOCS, quiet)
    assert first.files == len(DOCS) and first.size == sum(map(len, DOCS.values()))
    assert v.verify(first.key, quiet)
    saved = files(v.root)
    assert len(list((v.root / "objects").glob("*.zst"))) == 3
    assert v.publish(dict(reversed(DOCS.items())), quiet) == first
    assert saved == files(v.root)
    edited = {**DOCS, "Conversations/a.md": b"Keep the queue bounded."}
    del edited["Conversations/b.md"]
    second = v.publish(edited, quiet)
    assert first != second
    assert len(list((v.root / "objects").glob("*.zst"))) == 4
    assert v.list() == [second, first]
    assert {n: b for n, b in files(base).items() if not n.startswith("Backups/")} == original
    folder = tmp_path / "restore"
    assert files(v.restore(first.key, folder, quiet)) == DOCS
    assert files(v.restore(second.key, folder, quiet)) == edited
    assert files(v.restore(first.key, folder, quiet)) == DOCS
    assert len(list(folder.iterdir())) == 3
    with pytest.raises(store.Blocked):
        v.restore(first.key, base / "bad", quiet)
    with pytest.raises(store.Blocked):
        v.restore(first.key, tmp_path / "codex" / "sessions", quiet)


@pytest.mark.parametrize(
    "path",
    [
        "../bad.md",
        "Experience/../bad.md",
        "Experience/NUL.md",
        "Conversations/bad.log",
        "Conversations/test:escape.md",
        "Conversations/A.md",
        "reports/code.md",
        "Conversations/a.md\\bad.md",
    ],
)
def test_reject_unsafe_paths_before_writes(backend, path):
    with pytest.raises((store.Blocked, OSError)):
        backend.publish({**DOCS, path: b"x"}, quiet)
    assert not backend.root.exists()


@pytest.mark.parametrize(
    "data",
    [
        b"\xff",
        b"password: test only",
        b"Run a test\nstderr: private raw log",
        b'{"type":"session_meta"}',
        b"a@example.invalid",
        b"",
    ],
)
def test_reject_unsafe_text_before_writes(backend, data):
    with pytest.raises(store.Blocked):
        backend.publish({**DOCS, "Experience/test.md": data}, quiet)
    assert not backend.root.exists()


def test_foreign_tree_and_wrong_binding(backend):
    v = backend
    v.root.mkdir(parents=True)
    existing = v.root / "other"
    existing.write_text("foreign")
    with pytest.raises(OSError):
        v.publish(DOCS, quiet)
    assert existing.read_text() == "foreign"
    assert list(v.root.iterdir()) == [existing]
    with pytest.raises(drive.DriveError):
        Versions({"root": str(v.root.parents[2]), "binding": "0" * 32}, "demo").publish(DOCS, quiet)


def test_changed_binding_between_objects(backend):
    v = backend

    def change(i, *_):
        if i == 2:
            (v.root.parents[1] / "DRIVE_TARGET.json").write_bytes(drive._marker("a" * 32))

    with pytest.raises(drive.DriveError):
        v.publish(DOCS, change)
    assert not list((v.root / "versions").iterdir())


def test_interruption_never_creates_partial_commit(backend, tmp_path):
    v = backend

    def cancel(i, *_):
        if i == 2:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        v.publish(DOCS, cancel)
    assert v.list() == []
    assert len(list((v.root / "objects").iterdir())) == 1
    first = v.publish(DOCS, quiet)
    with pytest.raises(InterruptedError):
        v.restore(first.key, tmp_path / "local", cancel)
    assert not list((tmp_path / "local").iterdir())
    assert v.verify(first.key, quiet)


@pytest.mark.parametrize("remove", [False, True])
def test_no_replacement_of_tampered_object(backend, tmp_path, remove):
    v = backend
    a = v.publish(DOCS, quiet)
    obj = next((v.root / "objects").iterdir())
    if remove:
        obj.unlink()
    else:
        obj.write_bytes(obj.read_bytes() + b"trailing")
    damaged = files(v.root)
    with pytest.raises((OSError, store.Blocked)):
        v.verify(a.key, quiet)
    with pytest.raises((OSError, store.Blocked)):
        v.restore(a.key, tmp_path / "restored", quiet)
    with pytest.raises((OSError, store.Blocked)):
        v.publish(DOCS, quiet)
    assert files(v.root) == damaged
    assert not list((tmp_path / "restored").iterdir())


def test_tampered_manifest(backend):
    v = backend
    v.publish(DOCS, quiet)
    path = next((v.root / "versions").iterdir())
    data = json.loads(path.read_bytes())
    data["files"]["../escape.md"] = data["files"].pop("INDEX.md")
    path.write_text(json.dumps(data))
    with pytest.raises(store.Blocked):
        v.list()
    with pytest.raises(store.Blocked):
        v.publish(DOCS, quiet)


def test_no_competing_commit(backend):
    v = backend
    original = v.publish(DOCS, quiet)
    accepted = []

    def race(i, *_):
        if i == 1:
            accepted.append(v.publish({**DOCS, "INDEX.md": b"interleaved"}, quiet))

    with pytest.raises(store.Blocked, match="conflict"):
        v.publish({**DOCS, "INDEX.md": b"stale"}, race)
    assert v.list() == [accepted[0], original]
    assert all(v.verify(s.key, quiet) for s in v.list())


def test_missing_middle_commit(backend):
    v = backend
    v.publish(DOCS, quiet)
    v.publish({**DOCS, "INDEX.md": b"new"}, quiet)
    (v.root / "versions" / "00000001.json").unlink()
    with pytest.raises(store.Blocked, match="conflict"):
        v.list()


def test_linked_object(backend, tmp_path):
    v = backend
    a = v.publish(DOCS, quiet)
    obj = next((v.root / "objects").iterdir())
    os.link(obj, tmp_path / "external")
    with pytest.raises(drive.DriveError, match="unsafe"):
        v.verify(a.key, quiet)
    with pytest.raises(drive.DriveError, match="unsafe"):
        v.publish(DOCS, quiet)


def test_invalid_slugs(tmp_path):
    with pytest.raises(drive.DriveError):
        Versions(dict(root=str(tmp_path), binding="a" * 32), "../unsafe")


PROJECT = {
    "START_HERE.md": b"# Start\n\n[Sessions](SESSIONS.md)\n",
    "SESSIONS.md": b"# Sessions",
    "01_CONVERSATIONS/2025/07/会話.md": "手順を確認".encode(),
    "04_REPORTS/探索/结果.md": b"# Results\n",
    "05_EXPERIMENTS/2025-07/summary.md": b"Attempt number one",
    "07_CODE_CHANGES/branch/main.md": b"Refine integration test",
    "00_INDEX/SYNC_STATUS.json": '{"件数":5,"status":"complete"}'.encode(),
}


def expanded(backend):
    return Versions(
        {"root": str(backend.root.parents[2]), "binding": backend._binding},
        "demo",
        project_memory=True,
    )


def test_project_history_and_nested_unicode_roundtrip(backend, tmp_path):
    from agenthandoff.versions import validate

    validate(PROJECT, project_memory=True)
    assert not backend.root.exists()
    with pytest.raises(store.Blocked):
        backend.publish(PROJECT, quiet)
    v = expanded(backend)
    legacy = backend.publish(DOCS, quiet)
    head = v.publish(PROJECT, quiet, expected_head=legacy.key)
    assert v.verify(head.key, quiet)
    assert v.publish(PROJECT, quiet, expected_head=head.key) == head
    assert [s.key for s in v.list()] == [head.key, legacy.key]
    assert files(v.restore(head.key, tmp_path / "test", quiet)) == PROJECT
    assert files(v.restore(legacy.key, tmp_path / "test", quiet)) == DOCS
    with pytest.raises(store.Blocked):
        backend.restore(head.key, tmp_path / "test", quiet)


def test_generic_project_layout(backend, tmp_path):
    v = expanded(backend)
    names = {
        "START_HERE.md": b"Hello",
        "Conversations/Codex/session-001.md": b"Focus on the queue",
        "Reports/features.md": b"Summary",
        "CodeChanges/GIT.md": b"Reviewed changes",
    }
    head = v.publish(names, quiet, expected_head="")
    assert files(v.restore(head.key, tmp_path / "test", quiet)) == names


@pytest.mark.parametrize(
    "name",
    [
        "Reports/data.csv",
        "Conversations/../other/x.md",
        "bad.path/../../outside.md",
        "Experience/config.json",
        "Reports/.git/private.md",
        "Logs/review.md",
        "/absolute.md",
        "reports/..\\passwords.md",
        "CodeChanges/_raw/logs.json",
        "Conversations/COM1.md",
        "Conversations/credentials.json",
        "Reports/hidden.jsonl.zst.md",
        "foo/\uff0e\uff0e/p.md",
        "01_conversations/extra.md",
        "00_INDEX//empty.md",
        "00_INDEX/start.txt",
        "Reports/readme.md:extra.json",
        "Conversations/aux.md",
    ],
)
def test_unsafe_project_paths_rejected_without_writes(backend, name):
    v = expanded(backend)
    with pytest.raises((store.Blocked, OSError)):
        v.publish({**PROJECT, name: b"{}"}, quiet)
    assert not v.root.exists()


@pytest.mark.parametrize(
    "data",
    [
        b"{",
        "{}".encode() + b"\n{}",
        rb'{"name":"a\u0040example.invalid"}',
        rb'{"\u0070assword":"test"}',
        rb'{"foo":"\u0000"}',
        rb'{"foo":"a@example.invalid","foo":"b"}',
        b'{"n":NaN}',
    ],
)
def test_project_json_privacy(backend, data):
    v = expanded(backend)
    with pytest.raises(store.Blocked):
        v.publish({**PROJECT, "Reports/check.json": data}, quiet)
    assert not v.root.exists()


@pytest.mark.parametrize("missing", ["01_CONVERSATIONS/2025/07/会話.md", "START_HERE.md"])
def test_missing_required_documents(backend, missing):
    v = expanded(backend)
    docs = PROJECT.copy()
    del docs[missing]
    with pytest.raises(store.Blocked):
        v.publish(docs, quiet)
    assert not v.root.exists()


def test_preview_head_is_required_when_supplied(backend):
    v = expanded(backend)
    with pytest.raises(store.Blocked, match="conflict"):
        v.publish(PROJECT, quiet, expected_head="a" * 64)
    assert not v.root.exists()
    first = v.publish(PROJECT, quiet, expected_head=None)
    second = v.publish({**PROJECT, "START_HERE.md": b"newer"}, quiet, expected_head=first.key)
    saved = files(v.root)
    for head in (first.key, None, ""):
        with pytest.raises(store.Blocked, match="conflict"):
            v.publish({**PROJECT, "START_HERE.md": b"stale"}, quiet, expected_head=head)
        assert files(v.root) == saved
    assert v.list() == [second, first]


def test_large_deep_project_manifest(backend):
    from agenthandoff.versions import validate

    v = expanded(backend)
    docs = PROJECT.copy()
    docs.update(
        {
            f"Reports/teams/topics/trials/results/2025/07/item-{i:04d}.md": b"Repeated note"
            for i in range(1601)
        }
    )
    validate(docs, project_memory=True)
    snap = v.publish(docs, quiet, expected_head=None)
    assert snap.files == len(docs)
    assert v.list() == [snap]
    assert v.publish(docs, quiet, expected_head=snap.key) == snap
    assert len(list((v.root / "objects").glob("*.zst"))) == len(set(docs.values()))
