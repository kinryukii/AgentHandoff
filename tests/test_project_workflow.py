"""End-to-end interaction with temporary Codex, desktop-drive and restore locations."""

import os
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from agenthandoff import app, backup, drive, engine, inventory, maintenance, store
from agenthandoff import management as mg

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    monkeypatch.setattr(store, "home", lambda: root / "app")
    monkeypatch.setattr(engine, "home", store.home)
    monkeypatch.setattr(mg, "archive_root", lambda: root / "local")
    monkeypatch.setattr(mg, "codex_home", lambda: root / "codex")
    monkeypatch.setattr(inventory, "runtime_roots", lambda: ())
    (root / "codex").mkdir()
    work = root / "Demo"
    work.mkdir()
    p = store.new_project(work, "Demo")
    log = work / "input.md"
    log.write_text("Correction: try sample two\nVerification: two tests passed\n", encoding="utf8")
    p.update(git=False, agents=["Import"], imports=[str(log)])
    p["last"] = engine.synchronize(p, "en")
    target = root / "desktop"
    target.mkdir()
    a = dict(root=str(target), binding=drive.bind(target))
    m = engine.manifest(p, "en")
    assert any(k.startswith("Conversations/") for k in m)
    engine.publish(p, "en", a, m)
    p["sent"] = [a["binding"], p["last"]["snapshot"]]
    return p, a, m


def test_backup_requires_active_snapshot_and_matching_receipt(setup):
    p, a, manifest = setup
    proposal = backup.preview(p, "en", a, engine.quiet)
    assert proposal.count == len(manifest)
    assert not backup.history(p, a).root.exists()
    with store.database(p) as db:
        db.execute("delete from remote where path='START_HERE.md'")
    with pytest.raises(store.Blocked):
        backup.publish(p, "en", a, proposal, engine.quiet)
    assert not backup.history(p, a).root.exists()


def test_ui_roundtrip_and_scheduler(setup, monkeypatch):
    p, a, files = setup
    q = QApplication.instance() or QApplication([])
    w = app.Window(dict(projects=[p], index=0, lang="en", drive=a))
    w.show()
    q.processEvents()
    page = w.workspace

    def wait():
        end = time.monotonic() + 20
        while w.job and time.monotonic() < end:
            q.processEvents()
            time.sleep(0.002)
        q.processEvents()
        assert w.job is None
        assert not page.busy

    try:
        page.nav["search"].click()
        page.query.setText("sample two")
        page.go.click()
        wait()
        assert page.found and page.more.isEnabled()
        page.more.click()
        wait()
        assert "sample two" in page.detail.toPlainText()
        page.nav["versions"].click()
        page.reload_button.click()
        wait()
        assert not page.snapshots
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.No)
        page.backup_button.click()
        wait()
        assert not backup.history(p, a).root.exists()
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)
        for _ in range(2):
            page.backup_button.click()
            wait()
            assert len(page.snapshots) == 1, page.message.text()
        assert page.message.text() == page.t["backupSame"]
        page.verify_backup.click()
        wait()
        assert page.backups.item(0, 4).text() == page.t["ok"]
        page.recover_backup.click()
        wait()
        assert page.backup_path.is_relative_to(mg.archive_root())
        assert {
            s.relative_to(page.backup_path).as_posix(): store.digest(s.read_bytes())
            for s in page.backup_path.rglob("*")
            if s.is_file()
        } == files
        page.nav["upkeep"].click()
        assert not page.auto.isChecked() and not page.auto_pack.isEnabled()
        page.scheduled()
        assert not w.job
        page.planner.click()
        wait()
        assert not page.compress.isEnabled()
        page.auto.click()
        monkeypatch.setattr(maintenance, "apply", lambda *a: pytest.fail("unrequested mutation"))
        page.scheduled()
        wait()
        assert store.load()["hourly_check"] and not store.load()["hourly_compression"]
        page.auto_pack.click()
        assert store.load()["hourly_compression"]
        page.auto.click()
        assert not store.load()["hourly_compression"]
        page.nav["project"].click()
        assert w.sync_button.isEnabled() and w.next_button.isEnabled()
    finally:
        if w.job:
            w.job.wait()
        w.close()
        q.processEvents()


def test_recover_after_losing_both_live_copies(setup, tmp_path):
    p, a, files = setup
    ticket = backup.preview(p, "en", a, engine.quiet)
    snap = backup.publish(p, "en", a, ticket, engine.quiet)
    work = Path(p["path"])
    remote = Path(a["root"]) / "AgentHandoff" / "Projects" / p["slug"]
    assert work.is_relative_to(tmp_path) and remote.is_relative_to(tmp_path)
    remote.rename(tmp_path / "retired")
    work.rename(tmp_path / "missing")
    assert backup.history(p, a).list()[0].key == snap.key
    dst = backup.restore(p, a, snap.key, tmp_path / "isolated", engine.quiet)
    assert {
        s.relative_to(dst).as_posix(): store.digest(s.read_bytes())
        for s in dst.rglob("*")
        if s.is_file()
    } == files
    with pytest.raises((store.Blocked, OSError)):
        backup.publish(p, "en", a, ticket, engine.quiet)


def test_background_cancel_and_theme_change(setup):
    p, a, _ = setup
    q = QApplication.instance() or QApplication([])
    win = app.Window(dict(projects=[p], index=0, lang="en", drive=a, hourly_check=True))
    win.show()
    q.processEvents()
    try:
        timer = win.space_timer
        win.theme()
        q.processEvents()
        assert win.space_timer is timer
        page = win.workspace
        page.scheduled()
        assert page.busy and page.activity.isVisible() and page.stop.isVisible()
        page.stop.click()
        until = time.monotonic() + 15
        while win.job and time.monotonic() < until:
            q.processEvents()
            time.sleep(0.002)
        assert not win.job and not page.activity.isVisible()
        assert win.sync_button.isEnabled()
    finally:
        if win.job:
            win.job.wait()
        win.close()
        q.processEvents()
