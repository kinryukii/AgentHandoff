"""Native folder selection and explicit, plain-text review surfaces."""

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QCursor, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
)

from . import drive, engine, memory, store
from .design import icon


def label(text, kind="", wrap=False):
    widget = QLabel()
    widget.setObjectName(kind)
    widget.setTextFormat(Qt.PlainText)
    widget.setText(text)
    widget.setWordWrap(wrap)
    return widget


def box(layout, margin=0, spacing=10):
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return layout


class Picker(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        arrow = icon("back", self.palette().text().color().name(), 14)
        arrow.paint(p, self.width() - 23, (self.height() - 14) // 2, 14, 14)
        p.end()


def combo(values, current=0):
    widget = Picker()
    widget.addItems(values)
    widget.setCurrentIndex(current)
    widget.setMinimumHeight(37)
    return widget


class Actions:
    def button(self, key, glyph, callback, kind="", *, tooltip=None):
        b = QPushButton(self.t[key].replace("&", "&&") if key else "")
        b.setObjectName(kind)
        if glyph:
            color = (
                "#ffffff" if kind == "primary" else self.c["accent" if kind == "small" else "sub"]
            )
            b.setIcon(icon(glyph, color))
            b.setIconSize(QSize(18, 18))
        b.setCursor(QCursor(Qt.PointingHandCursor))
        if tooltip:
            b.setToolTip(self.t[tooltip])
            b.setAccessibleName(self.t[tooltip])
        b.clicked.connect(lambda checked=False: callback())
        return b

    def dialog(self, title, width=530):
        d = QDialog(self)
        d.finished.connect(d.deleteLater)
        d.setWindowTitle(self.t[title])
        d.setMinimumWidth(width)
        d.setMinimumHeight(160)
        layout = box(QVBoxLayout(d), 22, 14)
        layout.addWidget(label(self.t[title], "brand"))
        return d, layout

    def warn(self, key):
        QMessageBox.warning(self, "AgentHandoff", self.t.get(key, self.t["error"]))

    def add(self):
        folder = QFileDialog.getExistingDirectory(self, self.t["choose"])
        if not folder:
            return
        name, ok = QInputDialog.getText(
            self, self.t["add"], self.t["project"], text=Path(folder).name
        )
        if not ok:
            return
        try:
            project = store.new_project(Path(folder), name)
        except (store.Blocked, OSError):
            return self.warn("invalid")
        projects = self.config["projects"]
        for i, p in enumerate(projects):
            if p["slug"] == project["slug"]:
                return self.select(i)
        projects.append(project)
        self.select(len(projects) - 1)
        self.settings()

    def settings(self):
        d, layout = self.dialog("settings", 555)
        p = self.project
        layout.addWidget(label(self.t["options"], "muted", True))
        row = QHBoxLayout()
        sources = {}
        for key in ("Codex", "Claude Code", "Import"):
            sources[key] = QCheckBox(self.t["imports"] if key == "Import" else key)
            sources[key].setChecked(key in p["agents"])
            row.addWidget(sources[key])
        layout.addLayout(row)
        opts = {}
        for key in ("git", "progress"):
            opts[key] = QCheckBox(self.t[key])
            opts[key].setChecked(p[key])
            layout.addWidget(opts[key])
        layout.addWidget(label(self.t["note"], "section"))
        memo = QPlainTextEdit(p["note"])
        memo.setPlaceholderText(self.t["notes"])
        memo.setMaximumHeight(100)
        layout.addWidget(memo)
        file_list = QListWidget()
        file_list.setMaximumHeight(92)
        selected = [(k, v) for k in ("imports", "reports") for v in p[k]]

        def refresh():
            file_list.clear()
            file_list.addItems([self.t[k] + "   " + Path(v).name for k, v in selected])

        def remove():
            if file_list.currentRow() >= 0:
                selected.pop(file_list.currentRow())
                refresh()

        def choose(what):
            paths = self.choose_files(what, d)
            for s in paths:
                if (what, s) not in selected:
                    selected.append((what, s))
            refresh()

        refresh()
        layout.addWidget(file_list)
        actions = QHBoxLayout()
        actions.addWidget(self.button("import", "plus", lambda: choose("imports")))
        actions.addWidget(self.button("reports", "file", lambda: choose("reports")))
        actions.addWidget(self.button("remove", None, remove, "flat"))
        layout.addLayout(actions)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self.button("cancel", None, d.reject))
        row.addWidget(self.button("save", "check", d.accept, "primary"))
        layout.addLayout(row)
        if d.exec():
            from .privacy import clean

            raw = memo.toPlainText().strip()
            note = clean(raw)
            if raw and not note:
                return self.warn("unsafe")
            p["note"] = note
            p["agents"] = [key for key, control in sources.items() if control.isChecked()]
            for k in ("imports", "reports"):
                p[k] = [v for key, v in selected if key == k]
            p.update({k: v.isChecked() for k, v in opts.items()})
            self.refresh()

    def choose_files(self, key, parent):
        return QFileDialog.getOpenFileNames(
            parent,
            self.t["sourcehelp"] if key == "imports" else self.t["reports"],
            "",
            "*.md *.json *.jsonl" if key == "imports" else "*.md",
        )[0]

    def imports(self):
        paths = self.choose_files("imports", self)
        if paths:
            p = self.project
            p["imports"] = list(dict.fromkeys(p["imports"] + paths))
            if "Import" not in p["agents"]:
                p["agents"].append("Import")
            self.refresh(self.t["added"])

    def bind_drive(self):
        d, layout = self.dialog("connect")
        layout.addWidget(label(self.t["bind"], "muted", True))
        choices = combo(list(map(str, drive.detect())))
        layout.addWidget(choices)
        row = QHBoxLayout()

        def browse():
            path = QFileDialog.getExistingDirectory(d, self.t["connect"])
            if path:
                choices.addItem(path)
                choices.setCurrentIndex(choices.count() - 1)

        row.addWidget(self.button("open", "folder", browse))
        row.addStretch()
        row.addWidget(self.button("cancel", None, d.reject))
        row.addWidget(self.button("save", "link", d.accept, "primary"))
        layout.addLayout(row)
        if d.exec() and choices.currentText():
            root = Path(choices.currentText())
            if (
                root == root.parent
                or root == Path.home()
                or root.is_relative_to(store.home())
                or any(root.is_relative_to(Path(p["path"])) for p in self.config["projects"])
            ):
                return self.warn("unsafe")
            try:
                self.config["drive"] = dict(root=str(root), binding=drive.bind(root))
                self.refresh()
            except (ValueError, OSError):
                self.warn("driveError")

    def review(self, send=False):
        try:
            files = engine.manifest(self.project, self.lang)
        except store.Blocked:
            return self.warn("resync")
        d, layout = self.dialog("preview" if send else "memory", 700)
        d.resize(880, 620)
        if send:
            layout.addWidget(label(self.t["review"], "muted", True))
            layout.addWidget(
                label(
                    str(
                        Path(self.config["drive"]["root"])
                        / "AgentHandoff"
                        / "Projects"
                        / self.project["slug"]
                    ),
                    "state",
                    True,
                )
            )
        split = QSplitter()
        listing = QListWidget()
        listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        listing.setTextElideMode(Qt.ElideMiddle)
        editor = QPlainTextEdit()
        editor.setReadOnly(True)
        editor.setUndoRedoEnabled(False)
        split.addWidget(listing)
        split.addWidget(editor)
        split.setSizes([225, 550])
        layout.addWidget(split)
        row = QHBoxLayout()
        footer = label("", "muted")
        row.addWidget(footer)
        row.addStretch()
        again = QCheckBox(self.t["again"])
        if send:
            row.addWidget(again)
        row.addWidget(self.button("close", None, d.reject))
        accept = self.button("send", "upload", d.accept, "primary")
        if send:
            row.addWidget(accept)
        layout.addLayout(row)

        def show(relative):
            if not relative:
                return
            try:
                editor.setPlainText(engine.preview(self.project, relative, files[relative]))
                footer.setText(f"{listing.currentRow() + 1} / {len(files)}")
            except (OSError, store.Blocked, UnicodeError):
                editor.setPlainText(self.t["resync"])
                accept.setEnabled(False)

        listing.currentTextChanged.connect(show)
        ordering = sorted(files, key=lambda s: (s != "START_HERE.md", "/" in s, s))
        listing.addItems(ordering)
        listing.setCurrentRow(0)
        if d.exec() and send:
            self.start("publishing", files, again.isChecked())

    def handoff(self):
        p = self.project
        d, layout = self.dialog("handoff", 600)
        options = ["Claude Code", "Codex", "DeepSeek", "Antigravity", "ChatGPT"]
        orig, dest = combo(options), combo(options, 1)
        drive_config = self.config.get("drive")
        available = drive_config and p.get("sent") == [
            drive_config["binding"],
            p["last"]["snapshot"],
        ]
        source = combo([self.t["device"]] + (["Google Drive"] if available else []))
        fields = QGridLayout()
        for i, (key, control) in enumerate([("from", orig), ("to", dest), ("destination", source)]):
            fields.addWidget(label(self.t[key], "muted"), 0, i)
            fields.addWidget(control, 1, i)
        layout.addLayout(fields)
        layout.addWidget(label(self.t["included"], "section"))
        grid = QGridLayout()
        choices = {}
        for i, name in enumerate(
            ("CURRENT_STATE", "SESSIONS", "REQUIREMENTS", "DECISIONS", "FAILED_ATTEMPTS", "TODO")
        ):
            control = QCheckBox(memory.TITLES[self.lang][name])
            control.setChecked(name != "SESSIONS")
            grid.addWidget(control, i // 2, i % 2)
            choices[name + ".md"] = control
        layout.addLayout(grid)
        note = QPlainTextEdit()
        note.setMinimumHeight(165)
        layout.addWidget(note)

        def rebuild():
            loc = (
                "Google Drive / AgentHandoff / Projects / " + p["slug"]
                if source.currentIndex()
                else str(store.location(p) / "memory")
            )
            note.setPlainText(
                memory.prompt(
                    p["name"],
                    self.lang,
                    orig.currentText(),
                    dest.currentText(),
                    loc,
                    [k for k, v in choices.items() if v.isChecked()],
                )
            )

        for control in (orig, dest, source):
            control.currentIndexChanged.connect(rebuild)
        for control in choices.values():
            control.toggled.connect(rebuild)
        rebuild()
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self.button("cancel", None, d.reject))
        row.addWidget(self.button("copy", "copy", d.accept, "primary"))
        layout.addLayout(row)
        if d.exec():
            QApplication.clipboard().setText(note.toPlainText())
            self.message.setText(self.t["copied"])

    def activity(self):
        d, layout = self.dialog("log", 670)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setMinimumHeight(340)
        text.setPlainText(
            "\n\n".join(
                entry["time"] + "   " + self.describe(entry)
                for entry in reversed(self.project.get("history", []))
            )
            or self.t["noActivity"]
        )
        layout.addWidget(text)
        layout.addWidget(self.button("close", None, d.accept))
        d.exec()
