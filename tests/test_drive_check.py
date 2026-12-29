"""Use only temporary project and desktop folders, never cloud credentials."""

import os
from pathlib import Path

import pytest

from agenthandoff import drive, engine, store
from agenthandoff.drive_check import Check, check


@pytest.fixture()
def sample(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    monkeypatch.setattr(store, "home", lambda: base / "app")
    monkeypatch.setattr(engine, "home", store.home)
    source = base / "demo"
    source.mkdir()
    project = store.new_project(source, "Demo")
    project.update(git=False, agents=[])
    project["last"] = engine.synchronize(project, "en")
    drive_root = base / "desktop"
    drive_root.mkdir()
    account = {"root": str(drive_root), "binding": drive.bind(drive_root)}
    folder = drive_root / "AgentHandoff" / "Projects" / project["slug"]
    files = engine.manifest(project, "en")
    return project, account, folder, files


def test_read_only_matches_changes_and_missing_files(sample):
    project, account, folder, files = sample
    count = len(files)
    assert check(project, account, engine.quiet) == Check(0, 0, 0, count)
    assert not folder.exists()
    engine.publish(project, "en", account, files)
    calls = []
    assert check(project, account, lambda *args: calls.append(args)) == Check(count, 0, 0, 0)
    assert calls == [(i, count, "") for i in range(1, count + 1)]
    (folder / "HANDOFF.md").unlink()
    (folder / "CURRENT_STATE.md").write_bytes(b"manual edit")
    (folder / "other.md").write_bytes(b"unrelated")
    db = store.location(project) / "state.sqlite3"
    snapshot = db.read_bytes()
    assert check(project, account, engine.quiet) == Check(count - 2, 1, 1, 0)
    assert not (folder / "HANDOFF.md").exists()
    assert (folder / "CURRENT_STATE.md").read_bytes() == b"manual edit"
    assert db.read_bytes() == snapshot
    assert not list(db.parent.glob("*.sqlite3-*"))


def test_pending_requires_matching_receipt_even_if_copy_is_current(sample):
    project, account, folder, files = sample
    engine.publish(project, "en", account, files)
    with store.database(project) as db:
        db.execute("DELETE FROM remote WHERE path='HANDOFF.md'")
        db.execute("UPDATE files SET sha=? WHERE path='START_HERE.md'", ("f" * 64,))
    assert check(project, account, engine.quiet) == Check(len(files) - 2, 0, 0, 2)
    (folder / "START_HERE.md").write_bytes(b"third version")
    assert check(project, account, engine.quiet) == Check(len(files) - 2, 1, 0, 1)


def test_wrong_mount_and_detachment_during_check(sample):
    project, account, folder, files = sample
    engine.publish(project, "en", account, files)
    with pytest.raises(drive.DriveError, match="mismatch"):
        check(project, dict(account, binding="invalid"), engine.quiet)

    def detach(*_):
        folder.rename(folder.with_name("detached"))

    with pytest.raises(FileNotFoundError):
        check(project, account, detach)
    assert not folder.exists()


def test_cancel_without_touching_receipt(sample):
    project, account, _, files = sample
    engine.publish(project, "en", account, files)

    def cancel(*_):
        raise InterruptedError

    with pytest.raises(InterruptedError):
        check(project, account, cancel)
    assert check(project, account, engine.quiet) == Check(len(files), 0, 0, 0)


def test_reject_hardlinks_and_unsafe_manifest_paths(sample):
    project, account, folder, files = sample
    engine.publish(project, "en", account, files)
    os.link(folder / "HANDOFF.md", Path(account["root"]) / "alias.md")
    with pytest.raises(drive.DriveError, match="unsafe"):
        check(project, account, engine.quiet)
    with store.database(project) as db:
        db.execute("UPDATE files SET path='../unexpected.md' WHERE path='HANDOFF.md'")
    with pytest.raises(drive.DriveError, match="unsafe"):
        check(project, account, engine.quiet)
