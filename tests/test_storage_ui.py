"""Exercise the desktop storage path without accessing a user's Codex or Drive."""

import json
import os
import sqlite3
import time
from datetime import date, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QMessageBox

from agenthandoff import app, inventory, store
from agenthandoff import management as mg

ID = "c0ded000-1111-4222-b333-123456789abc"


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    home = tmp_path / "codex"
    work = tmp_path / "Demo"
    work.mkdir()
    monkeypatch.setattr(mg, "archive_root", lambda: tmp_path / "archive")
    monkeypatch.setattr(mg, "codex_home", lambda: home)
    monkeypatch.setattr(store, "home", lambda: tmp_path / "ui")
    monkeypatch.setattr(inventory, "runtime_roots", lambda: ())
    folder = home / "sessions/2025/04/25"
    folder.mkdir(parents=True)
    f = folder / f"rollout-2025-04-25T12-30-00-{ID}.jsonl"
    f.write_bytes(
        (
            json.dumps(dict(type="session_meta", payload=dict(id=ID, cwd=str(work))))
            + '\n{"type":"event_msg","payload":{"value":"synthetic test"}}\n'
        ).encode()
    )
    past = time.time() - 172800
    os.utime(f, (past, past))
    db = sqlite3.connect(home / "state_5.sqlite")
    db.execute("CREATE TABLE threads(id,source,cwd)")
    db.execute("INSERT INTO threads VALUES(?,?,?)", (ID, "cli", str(work)))
    db.commit()
    db.close()
    return f, dict(lang="zh", projects=[], index=0, drive={})


def quiet(*args):
    pass


def test_samples_and_pressure(isolated):
    today = date(2025, 8, 15)
    assert [mg.level(i * 100_000_000) for i in (79, 80, 89, 90, 95, 100)] == [0, 1, 1, 2, 3, 4]
    assert mg.trends(33, today) == (None, None)
    assert mg.trends(25, today + timedelta(days=7)) == (-8, None)
    assert mg.trends(21, today + timedelta(days=30)) == (None, -12)
    assert ID not in (store.home() / "storage-samples.json").read_text()


def test_rechecks_scope_after_selection(isolated):
    f, config = isolated
    s = mg.inspect(config, quiet).report.sessions[0]
    assert mg.allowed(s)
    f.write_bytes(f.read_bytes() + b'{"type":"event_msg"}\n')
    assert mg.save_selected(config, [s], quiet) == (0, 0, 1)
    assert not mg.archive_root().exists()
    assert not mg.allowed(mg.inspect(config, quiet).report.sessions[0])
    config["drive"] = {"root": str(mg.archive_root().parent)}
    with pytest.raises(store.Blocked):
        mg.vault(config)


def test_incremental_keeps_prior_versions(isolated):
    f, config = isolated
    original = f.read_bytes()
    one = mg.inspect(config, quiet)
    assert mg.save_selected(config, one.report.sessions, quiet) == (1, 0, 0)
    assert mg.inspect(config, quiet).current == {ID}
    assert mg.save_selected(config, one.report.sessions, quiet) == (0, 1, 0)
    f.write_bytes(original + b'{"type":"event_msg"}\n')
    os.utime(f, (time.time() - 200000,) * 2)
    two = mg.inspect(config, quiet)
    assert not two.current
    assert mg.save_selected(config, two.report.sessions, quiet) == (1, 0, 0)
    f.unlink()
    catalog = mg.vault(config)
    newest, older = catalog.entries()
    assert newest.digest != older.digest
    assert catalog.restore(older.key).read_bytes() == original
    assert catalog.restore(newest.key).read_bytes().startswith(original)
    assert not f.exists()


def test_running_desktop_roundtrip(isolated, monkeypatch):
    f, config = isolated
    original = f.read_bytes()
    q = QApplication.instance() or QApplication([])
    window = app.Window(config)
    window.show()
    q.processEvents()
    page = window.workspace

    def finish():
        deadline = time.monotonic() + 10
        while window.job and time.monotonic() < deadline:
            q.processEvents()
            time.sleep(0.002)
        assert window.job is None
        assert not page.busy
        q.processEvents()

    try:
        assert not store.home().exists()
        assert not mg.archive_root().exists()
        assert window.workspace_page == "project"
        page.nav["overview"].click()
        page.scan_button.click()
        finish()
        assert page.view.report.sessions[0].session_id == ID
        assert not mg.archive_root().exists()
        page.nav["archive"].click()
        page.rows.selectRow(0)
        assert page.save_button.isEnabled()
        page.filter.setText("not found")
        assert not page.save_button.isEnabled()
        page.filter.clear()
        page.rows.selectRow(0)
        monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.No)
        page.save_button.click()
        assert not mg.archive_root().exists()
        monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
        page.save_button.click()
        finish()
        assert len(page.entries) == 1
        assert page.states == ["known"]
        page.nav["recover"].click()
        page.all_button.click()
        finish()
        assert page.verdict[page.entries[0].key] == "ok"
        page.versions.selectRow(0)
        page.restore_button.click()
        finish()
        path = next(page.restored.glob("*.jsonl"))
        assert path.read_bytes() == original == f.read_bytes()
        assert path.is_relative_to(mg.archive_root() / "restore")
        assert not (store.home() / "projects").exists()
        assert not (store.home() / "preferences.json").exists()
        assert not config["drive"]
        page.nav["project"].click()
        assert window.sync_button.isEnabled()
    finally:
        if window.job:
            window.job.wait()
        window.close()
        q.processEvents()


def test_no_private_paths_in_history_samples(isolated):
    _, config = isolated
    mg.inspect(config, quiet)
    data = json.loads((store.home() / "storage-samples.json").read_text())
    assert all(type(v) is int and date.fromisoformat(k) for k, v in data.items())


def test_storage_labels_complete():
    packs = [app.strings(lang)["storage"] for lang in app.LANGS]
    assert all(p.keys() == packs[0].keys() for p in packs)
    assert all(s for p in packs for s in p.values())


def test_source_changed_at_batch_boundary(isolated):
    f, config = isolated
    sel = mg.inspect(config, quiet).report.sessions
    calls = 0

    def resume(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            f.write_bytes(f.read_bytes() + b'{"type":"event_msg"}\n')

    assert mg.save_selected(config, sel, resume) == (0, 0, 1)
    assert mg.vault(config).entries() == []


def test_cancel_after_commit_and_during_refresh(isolated):
    _, config = isolated
    sel = mg.inspect(config, quiet).report.sessions

    def cancel(i, *args):
        if i:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        mg.save_selected(config, sel, cancel)
    assert len(mg.vault(config).entries()) == 1
    n = 0

    def interrupt(*args):
        nonlocal n
        n += 1
        if n == 3:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        mg.inspect(config, interrupt)
    assert mg.inspect(config, quiet).current == {ID}
