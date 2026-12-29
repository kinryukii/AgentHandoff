"""AgentHandoff desktop. Opening the app does not scan or publish anything."""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QLocale, QLockFile, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import __version__, engine, store
from .design import Banner, colors, icon, logo, style
from .dialogs import Actions, box, combo, label
from .workspace import Workspace

LANGS = {"en": "English", "zh": "简体中文", "ja": "日本語"}


def strings(lang):
    return json.loads(
        (Path(__file__).parent / "locales" / f"{lang}.json").read_text(encoding="utf8")
    )


def readable(n):
    for suffix in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or suffix == "GiB":
            return f"{n:.1f} {suffix}" if suffix != "B" else f"{n} B"
        n /= 1024


class Job(QThread):
    progress = Signal(int, int, str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.result = None
        self.error = ""
        self.tick = 0

    def report(self, n, total, title):
        if self.isInterruptionRequested():
            raise InterruptedError
        now = time.monotonic()
        if now - self.tick > 0.09 or n == total:
            self.tick = now
            self.progress.emit(n, total, title)

    def run(self):
        try:
            self.result = self.fn(self.report)
        except InterruptedError:
            self.error = "stopped"
        except store.Blocked as ex:
            self.error = str(ex)
        except Exception:
            self.error = "error"


class Window(QMainWindow, Actions):
    def __init__(self, config):
        super().__init__()
        self.config = config
        system = QLocale.system().name().split("_")[0]
        self.lang = config.get("lang", system)
        if self.lang not in LANGS:
            self.lang = "en"
        self.dark = bool(config.get("dark", False))
        self.job = None
        self.quitting = False
        self.setWindowTitle("AgentHandoff")
        self.setWindowIcon(QIcon(logo()))
        self.resize(1020, 712)
        self.setMinimumSize(805, 675)
        self.refresh(persist=False)

    @property
    def project(self):
        projects = self.config["projects"]
        return projects[self.config["index"]] if projects else None

    def select(self, index):
        if index >= 0:
            self.config["index"] = index
            self.refresh()

    def language(self, index):
        if index >= 0:
            self.lang = list(LANGS)[index]
            self.refresh()

    def theme(self):
        self.dark = not self.dark
        self.refresh()

    def refresh(self, message="", persist=True):
        if persist:
            self.config.update(dark=self.dark, lang=self.lang)
            store.save(self.config)
        self.c = c = colors(self.dark)
        self.t = t = strings(self.lang)
        p = self.project
        last = p.get("last", {}) if p else {}
        self.fresh = bool(p and last and last.get("options") == engine.fingerprint(p, self.lang))
        app = QApplication.instance()
        app.setFont(
            QFont(
                {"en": "Segoe UI", "zh": "Microsoft YaHei UI", "ja": "Yu Gothic UI"}[self.lang], 10
            )
        )
        palette = app.style().standardPalette()
        for name, key in [
            ("Text", "ink"),
            ("WindowText", "ink"),
            ("ButtonText", "ink"),
            ("Base", "card"),
            ("Window", "bg"),
            ("Button", "bg"),
            ("Highlight", "accent"),
        ]:
            palette.setColor(getattr(QPalette.ColorRole, name), QColor(c[key]))
        app.setPalette(palette)
        self.setStyleSheet(style(c))
        root = QWidget()
        shell = box(QVBoxLayout(root), 0, 0)
        header = QFrame()
        header.setObjectName("top")
        top = box(QHBoxLayout(header), 0, 10)
        top.setContentsMargins(30, 15, 26, 15)
        mark = label("")
        graphic = logo(72)
        graphic.setDevicePixelRatio(2)
        mark.setPixmap(graphic)
        top.addWidget(mark)
        top.addWidget(label("AgentHandoff", "brand"))
        top.addStretch()
        self.lang_box = combo(list(LANGS.values()), list(LANGS).index(self.lang))
        self.lang_box.setItemIcon(self.lang_box.currentIndex(), icon("globe", c["sub"]))
        self.lang_box.currentIndexChanged.connect(self.language)
        top.addWidget(self.lang_box)
        top.addWidget(
            self.button("", "sun" if self.dark else "moon", self.theme, "flat", tooltip="theme")
        )
        self.preferences = self.button("", "settings", self.settings, "flat", tooltip="settings")
        self.preferences.setEnabled(bool(p))
        top.addWidget(self.preferences)
        shell.addWidget(header)

        project_page = QWidget()
        page = box(QVBoxLayout(project_page), 0, 15)
        page.setContentsMargins(32, 19, 32, 15)
        tools = box(QHBoxLayout(), 0, 9)
        self.selector = combo(
            [q["name"] for q in self.config["projects"]] or [t["empty"]], self.config["index"]
        )
        for i in range(self.selector.count()):
            self.selector.setItemIcon(i, icon("folder", c["accent"]))
        self.selector.setMinimumWidth(260)
        self.selector.setMaximumWidth(390)
        self.selector.setEnabled(bool(p))
        self.selector.currentIndexChanged.connect(self.select)
        if p:
            self.selector.setToolTip(p["path"])
        tools.addWidget(self.selector)
        tools.addWidget(self.button("add", "plus", self.add, "flat"))
        tools.addStretch()
        if p:
            tools.addWidget(self.button("import", "upload", self.imports))
        page.addLayout(tools)

        self.hero = Banner(self.dark)
        self.hero.setMinimumHeight(186)
        body = box(QVBoxLayout(self.hero), 0, 6)
        body.setContentsMargins(27, 19, 20, 19)
        state = "ok" if self.fresh else "state"
        self.status_text = label("●   " + t["local"], state)
        body.addWidget(self.status_text)
        self.title = label(t["ready" if self.fresh else "new" if p else "start"], "title")
        body.addWidget(self.title)
        caption = (
            t["welcome"] if not p else t["changed"] if last and not self.fresh else t["localtip"]
        )
        if self.fresh:
            caption = (
                t["last"]
                + "   "
                + datetime.fromisoformat(last["time"]).astimezone().strftime("%Y-%m-%d   %H:%M:%S")
            )
        self.caption = label(caption, "muted", True)
        self.caption.setMaximumWidth(465)
        body.addWidget(self.caption)
        self.bar = QProgressBar()
        self.bar.setMaximumWidth(380)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.hide()
        body.addWidget(self.bar)
        body.addStretch()
        buttons = box(QHBoxLayout(), 0, 10)
        self.sync_button = self.button(
            "sync" if p else "add",
            "sync" if p else "plus",
            self.sync_or_cancel if p else self.add,
            "primary",
        )
        self.sync_button.setMinimumWidth(135)
        buttons.addWidget(self.sync_button)
        self.next_button = self.button("handoff", "next", self.handoff)
        self.next_button.setEnabled(self.fresh)
        if p:
            buttons.addWidget(self.next_button)
        buttons.addStretch()
        body.addLayout(buttons)
        page.addWidget(self.hero, 4)

        def card():
            frame = QFrame()
            frame.setObjectName("card")
            return frame

        counts = last.get("counts", {})
        stats = card()
        metrics = box(QHBoxLayout(stats), 0, 0)
        metrics.setContentsMargins(7, 13, 7, 13)
        for i, (key, val) in enumerate(
            [
                ("sessions", sum(counts.values())),
                ("files", last.get("files", 0)),
                ("size", readable(last.get("size", 0))),
                ("updates", last.get("stats", {}).get("added", 0)),
            ]
        ):
            if i:
                separator = QFrame()
                separator.setObjectName("divider")
                separator.setFixedSize(1, 34)
                metrics.addWidget(separator)
            cell = box(QVBoxLayout(), 0, 2)
            cell.setContentsMargins(21, 0, 0, 0)
            cell.addWidget(label(t[key], "muted"))
            cell.addWidget(label(str(val) if last else "—", "metric"))
            metrics.addLayout(cell, 1)
        page.addWidget(stats)

        panes = box(QHBoxLayout(), 0, 16)
        source_card = card()
        source_rows = box(QVBoxLayout(source_card), 19, 8)
        source_rows.addWidget(label(t["sources"], "section"))
        source_rows.addSpacing(3)
        for agent, glyph, color in (
            ("Codex", "code", c["ok"]),
            ("Claude Code", "spark", "#e78451"),
            ("Import", "file", c["accent"]),
        ):
            line = box(QHBoxLayout(), 0, 10)
            badge = label("")
            badge.setPixmap(icon(glyph, color, 19).pixmap(19, 19))
            line.addWidget(badge)
            line.addWidget(label(t["imports"] if agent == "Import" else agent))
            line.addStretch()
            number = str(counts.get(agent, 0)) if last else "—"
            line.addWidget(label(t["off"] if p and agent not in p["agents"] else number, "muted"))
            source_rows.addLayout(line)
        panes.addWidget(source_card, 1)
        cloud_card = card()
        cloud = box(QVBoxLayout(cloud_card), 19, 9)
        cloud_top = box(QHBoxLayout(), 0, 8)
        cloud_logo = label("")
        cloud_logo.setPixmap(icon("cloud", c["accent"], 21).pixmap(21, 21))
        cloud_top.addWidget(cloud_logo)
        cloud_top.addWidget(label("Google Drive", "section"))
        cloud_top.addStretch()
        account = self.config.get("drive")
        cloud_top.addWidget(
            label(t["connected" if account else "disconnected"], "ok" if account else "muted")
        )
        cloud.addLayout(cloud_top)
        published = (
            self.fresh and account and p.get("sent") == [account["binding"], last["snapshot"]]
        )
        cloud.addWidget(
            label(
                t[
                    "written"
                    if published
                    else "drivePending"
                    if account and self.fresh
                    else "cloudtip"
                ],
                "muted",
                True,
            )
        )
        cloud.addStretch()
        actions = box(QHBoxLayout(), 0, 9)
        link = self.button(
            "connect" if not account else "",
            "link",
            self.bind_drive,
            "small" if not account else "",
            tooltip="connect",
        )
        link.setEnabled(bool(p))
        actions.addWidget(link)
        if account:
            review = self.button("preview", "upload", lambda: self.review(True), "small")
            review.setEnabled(self.fresh)
            actions.addWidget(review)
        actions.addStretch()
        cloud.addLayout(actions)
        panes.addWidget(cloud_card, 1)
        page.addLayout(panes, 3)

        self.message = label(message or (self.describe(last) if last else t["localtip"]), "muted")
        self.message.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.message.setToolTip(self.message.text())
        page.addWidget(self.message)
        foot = box(QHBoxLayout(), 0, 5)
        for key, glyph, fn, enabled in [
            ("memory", "book", self.review, self.fresh),
            ("folder", "folder", self.open_folder, bool(last)),
            ("log", "clock", self.activity, bool(p)),
            ("full", "sync", lambda: self.start("working", full=True), bool(p)),
        ]:
            b = self.button(key, glyph, fn, "flat")
            b.setEnabled(enabled)
            foot.addWidget(b)
        foot.addStretch()
        foot.addWidget(label("v" + __version__, "muted"))
        page.addLayout(foot)
        self.workspace = Workspace(self, project_page, header, Job)
        shell.addWidget(self.workspace, 1)
        self.setCentralWidget(root)

    def describe(self, entry):
        if "status" in entry:
            return self.t[entry["status"]]
        stats = entry["stats"]
        skipped = sum(
            stats.get(key, 0) for key in ("skipped", "invalid", "redacted", "oversize", "missing")
        )
        return self.t["summary"].format(
            added=stats.get("added", 0),
            written=stats.get("written", 0),
            skipped=skipped,
            seconds=entry["seconds"],
        )

    def open_folder(self):
        folder = store.location(self.project) / "memory"
        if not folder.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self.warn("error")

    def sync_or_cancel(self):
        if self.job:
            self.job.requestInterruption()
            self.sync_button.setEnabled(False)
        else:
            self.start("working")

    def start(self, action, files=None, full=False):
        if self.job:
            return
        self.action = action
        p, lang, account = self.project, self.lang, self.config["drive"]

        def worker(notify):
            if action == "working":
                return engine.synchronize(p, lang, full, notify)
            return engine.publish(p, lang, account, files, notify, full)

        self.job = Job(worker)
        for widget in self.centralWidget().findChildren(QWidget):
            if widget.inherits("QPushButton") or widget.inherits("QComboBox"):
                widget.setEnabled(widget is self.sync_button)
        self.sync_button.setText(self.t["cancel"])
        self.sync_button.setIcon(icon("stop", "#ffffff"))
        self.title.setText(self.t[action])
        self.caption.setText("")
        self.bar.setRange(0, 0)
        self.bar.show()
        self.job.progress.connect(self.moved)
        self.job.finished.connect(self.finished)
        self.job.start()

    def moved(self, i, total, text):
        self.caption.setText((f"{i} / {total}   " if total else f"{i}   ") + text[-42:])
        self.bar.setRange(0, total)
        self.bar.setValue(i)

    def finished(self):
        worker, self.job = self.job, None
        worker.wait()
        worker.deleteLater()
        p = self.project
        error = worker.error
        if self.action == "publishing" and error == "error":
            error = "driveError"
        if error:
            event = {"time": engine.utc(), "status": error}
        elif self.action == "working":
            event = p["last"] = worker.result
        else:
            p["sent"] = [self.config["drive"]["binding"], p["last"]["snapshot"]]
            event = {"time": engine.utc(), "status": "written"}
        p["history"] = [*p.get("history", [])[-49:], event]
        message = self.describe(event)
        if not error and self.action == "working" and not event["counts"]:
            message = self.t["emptySync"]
        self.refresh(message)
        if self.quitting:
            self.close()
        elif error and error != "stopped":
            self.warn(error)

    def closeEvent(self, event):
        if self.job:
            self.quitting = True
            self.job.requestInterruption()
            event.ignore()
        else:
            event.accept()


def configure_platform():
    # Use the measured low-memory Windows font engine. Keep explicit Qt overrides.
    if sys.platform == "win32":
        os.environ.setdefault("QT_QPA_PLATFORM", "windows:fontengine=freetype")


def main():
    configure_platform()
    app = QApplication(sys.argv)
    app.setApplicationName("AgentHandoff")
    app.setStyle("Fusion")
    if "--smoke-test" in sys.argv:
        import zstandard

        if (
            zstandard.ZstdDecompressor().decompress(zstandard.ZstdCompressor().compress(b"demo"))
            != b"demo"
        ):
            return 1
        for lang in LANGS:
            window = Window({"lang": lang, "index": 0, "projects": [], "drive": {}})
            window.setAttribute(Qt.WA_DontShowOnScreen)
            window.show()
            app.processEvents()
            for page in window.workspace.nav:
                window.workspace.nav[page].click()
                app.processEvents()
                assert window.workspace_page == page and window.grab().width() > 700
            window.close()
        return 0
    t = strings(
        QLocale.system().name().split("_")[0]
        if QLocale.system().name().split("_")[0] in LANGS
        else "en"
    )
    folder = store.home()
    try:
        store.check_path(folder)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = QLockFile(str(folder / "instance.lock"))
        if not lock.tryLock(0):
            QMessageBox.information(None, "AgentHandoff", t["running"])
            return 1
        window = Window(store.load())
    except Exception:
        QMessageBox.critical(None, "AgentHandoff", t["error"])
        return 1
    window.show()
    return app.exec()
