import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPlainTextEdit

from agenthandoff import app, engine, store


@pytest.fixture(scope="module")
def qt():
    q = QApplication.instance() or QApplication([])
    q.setStyle("Fusion")
    return q


@pytest.fixture
def ui(qt, tmp_path, monkeypatch):
    for m in (store, engine):
        monkeypatch.setattr(m, "home", lambda: tmp_path / "app")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    folder = tmp_path / "project"
    folder.mkdir()
    p = store.new_project(folder, "Demo")
    p["git"] = False
    example = tmp_path / "example.md"
    example.write_text("TODO: Run tests", encoding="utf8")
    p["imports"] = [str(example)]
    window = app.Window(dict(lang="en", dark=False, projects=[p], index=0, drive={}))
    window.show()
    qt.processEvents()
    yield window
    if window.job:
        window.job.requestInterruption()
        window.job.wait()
    window.close()
    qt.processEvents()


def test_languages_and_theme(qt, ui):
    assert app.strings("en").keys() == app.strings("zh").keys() == app.strings("ja").keys()
    for index in [1, 2, 0]:
        ui.lang_box.setCurrentIndex(index)
        qt.processEvents()
        assert ui.lang == list(app.LANGS)[index]
        assert ui.sync_button.text() == ui.t["sync"]
        ui.theme()
        qt.processEvents()
        assert store.load()["dark"] == ui.dark
        assert not ui.next_button.isEnabled()


def test_buttons_and_local_preview(qt, ui, monkeypatch, tmp_path):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(True))
    ui.sync_button.click()
    deadline = time.monotonic() + 25
    while ui.job and time.monotonic() < deadline:
        qt.processEvents()
        time.sleep(0.01)
    assert not warnings and not ui.job and ui.next_button.isEnabled()
    assert ui.project["last"]["counts"] == {"Import": 1}
    assert not ui.config["drive"]
    visited = []

    def inspect():
        d = qt.activeModalWidget()
        if isinstance(d, QDialog):
            text = d.findChild(QPlainTextEdit)
            visited.append(text.toPlainText() if text else "")
            d.reject()

    for fn in (ui.review, ui.handoff, ui.settings, ui.activity):
        QTimer.singleShot(10, inspect)
        fn()
    assert len(visited) == 4
    assert "Demo" in visited[0] and "HANDOFF.md" in visited[1]
    assert "example.md" not in visited[-1]
    assert "Run tests" not in visited[-1]
    assert not warnings


def test_no_implicit_publication(ui, qt, monkeypatch):
    monkeypatch.setattr(engine, "publish", lambda *a: pytest.fail("unexpected publication"))
    ui.config["drive"] = {"binding": "demo", "root": "example"}
    ui.refresh()
    ui.sync_button.click()
    deadline = time.monotonic() + 25
    while ui.job and time.monotonic() < deadline:
        qt.processEvents()
        time.sleep(0.01)
    assert "sent" not in ui.project
    assert ui.project["last"]["files"] > 0
