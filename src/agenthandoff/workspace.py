"""Desktop workspace. No inventory, archive, or Drive operations at launch."""

from __future__ import annotations

from collections import Counter
from datetime import datetime

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import backup, drive_check, experience, maintenance, store
from . import management as mg
from .design import icon
from .dialogs import box, combo, label

PAGES = (
    ("project", "book"),
    ("overview", "spark"),
    ("archive", "folder"),
    ("upkeep", "settings"),
    ("recover", "clock"),
    ("search", "file"),
    ("drive", "cloud"),
    ("versions", "copy"),
)


def amount(n):
    if n is None:
        return "—"
    if abs(n) >= 10**9:
        return f"{n / 10**9:.2f} GB"
    if abs(n) >= 10**6:
        return f"{n / 10**6:.1f} MB"
    if abs(n) >= 10**3:
        return f"{n / 1000:.1f} kB"
    return f"{n} B"


def table(headers, stretch=0):
    w = QTableWidget(0, len(headers))
    w.setHorizontalHeaderLabels(headers)
    w.setSelectionBehavior(QAbstractItemView.SelectRows)
    w.setEditTriggers(QAbstractItemView.NoEditTriggers)
    w.setAlternatingRowColors(False)
    w.setShowGrid(False)
    w.setWordWrap(False)
    w.verticalHeader().hide()
    w.verticalHeader().setDefaultSectionSize(35)
    w.horizontalHeader().setMinimumSectionSize(54)
    w.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    return w


def fill(w, rows):
    w.setUpdatesEnabled(False)
    try:
        w.clearSelection()
        w.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                item = QTableWidgetItem(str(text))
                w.setItem(i, j, item)
    finally:
        w.setUpdatesEnabled(True)


def selected(w):
    return [i.row() for i in w.selectionModel().selectedRows() if not w.isRowHidden(i.row())]


class Workspace(QWidget):
    def __init__(self, win, project, header, job_class):
        super().__init__()
        self.win = win
        self.header = header
        self.worker = job_class
        self.t = t = win.t["storage"]
        self.view = getattr(win, "inventory_view", None)
        self.entries = []
        self.verdict = {}
        self.pages = {}
        self.nav = {}
        self.busy = False
        c = win.c
        self.setStyleSheet(f"""
        QFrame#rail {{background:{c["card"]};border-right:1px solid {c["line"]};}}
        QPushButton#nav {{text-align:left;padding:10px 10px;border:none;background:transparent;color:{c["sub"]};}}
        QPushButton#nav:hover {{background:{c["hover"]};}}
        QPushButton#nav:checked {{background:{c["tint"]};color:{c["accent"]};font-weight:650;}}
        QTableWidget {{background:{c["card"]};color:{c["ink"]};border:1px solid {c["line"]};border-radius:10px;outline:0;}}
        QHeaderView::section {{background:{c["tint"]};color:{c["sub"]};padding:7px 1px;border:none;}}
        QTableWidget::item {{padding:3px 5px;border-bottom:1px solid {c["line"]};}}
        QTableWidget::item:selected {{background:{c["tint"]};color:{c["accent"]};}}
        """)
        outer = box(QHBoxLayout(self), 0, 0)
        self.rail = QFrame()
        self.rail.setObjectName("rail")
        side = box(QVBoxLayout(self.rail), 10, 6)
        side.addSpacing(10)
        self.stack = QStackedWidget()
        self.pages["project"] = project
        self.stack.addWidget(project)
        panel = QWidget()
        self.panel = box(QVBoxLayout(panel), 0, 9)
        self.panel.setContentsMargins(25, 18, 25, 16)
        self.deck = QStackedWidget()
        self.panel.addWidget(self.deck, 1)
        for key, glyph in PAGES:
            b = QPushButton("  " + t[key])
            b.setCheckable(True)
            b.setObjectName("nav")
            b.setIcon(icon(glyph, c["accent"]))
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(t[key])
            b.clicked.connect(lambda checked=False, k=key: self.show_page(k))
            self.nav[key] = b
            side.addWidget(b)
            if key == "project":
                side.addSpacing(10)
                continue
            p = QWidget()
            self.deck.addWidget(p)
            self.pages[key] = p
            layout = box(QVBoxLayout(p), 0, 12)
            top = box(QHBoxLayout())
            top.addWidget(label(t[key], "title"))
            top.addStretch()
            layout.addLayout(top)
            getattr(self, "build_" + key)(layout, top)
        side.addStretch()
        self.stack.addWidget(panel)
        outer.addWidget(self.rail)
        right = box(QVBoxLayout(), 0, 0)
        right.addWidget(self.stack, 1)
        outer.addLayout(right, 1)
        self.activity = QWidget()
        strip = box(QVBoxLayout(self.activity), 0, 4)
        strip.setContentsMargins(25, 0, 25, 10)
        right.addWidget(self.activity)
        line = box(QHBoxLayout())
        self.message = label("", "muted", True)
        line.addWidget(self.message, 1)
        self.stop = self.button("stop", self.interrupt)
        self.stop.hide()
        line.addWidget(self.stop)
        strip.addLayout(line)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        self.progress.hide()
        strip.addWidget(self.progress)
        if self.view:
            self.display(self.view)
        self.show_page(getattr(win, "workspace_page", "project"))
        if not hasattr(win, "space_timer"):
            win.space_timer = QTimer(win)
            win.space_timer.timeout.connect(lambda: win.workspace.scheduled())
            win.space_timer.start(3600000)

    def resizeEvent(self, event):
        compact = event.size().width() < 940
        for k, b in self.nav.items():
            b.setText("" if compact else "  " + self.t[k])
        self.rail.setFixedWidth(62 if compact else 156)
        super().resizeEvent(event)

    def button(self, key, fn, primary=False):
        b = QPushButton(self.t[key])
        b.setObjectName("primary" if primary else "")
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(fn)
        return b

    def show_page(self, key):
        self.win.workspace_page = key
        self.activity.setVisible(key != "project")
        self.message.clear()
        for k, b in self.nav.items():
            b.setChecked(k == key)
        self.stack.setCurrentIndex(0 if key == "project" else 1)
        if key != "project":
            self.deck.setCurrentWidget(self.pages[key])

    def interrupt(self):
        if self.busy:
            self.win.job.requestInterruption()
            self.stop.setEnabled(False)

    def run(self, fn, done):
        if self.win.job:
            return
        self.busy = True
        self.activity.show()
        self.done = done
        self.header.setEnabled(False)
        self.rail.setEnabled(False)
        self.deck.setEnabled(False)
        self.pages["project"].setEnabled(False)
        self.message.setText(self.t["wait"])
        self.progress.setRange(0, 0)
        self.progress.show()
        self.stop.setEnabled(True)
        self.stop.show()
        job = self.win.job = self.worker(fn)
        job.progress.connect(self.moved)
        job.finished.connect(self.finished)
        job.start()

    def moved(self, i, total, _):
        self.progress.setRange(0, total)
        self.progress.setValue(i)
        if total:
            self.message.setText(f"{self.t['wait']}  {i} / {total}")

    def finished(self):
        job, self.win.job = self.win.job, None
        job.wait()
        job.deleteLater()
        self.busy = False
        self.header.setEnabled(True)
        self.rail.setEnabled(True)
        self.deck.setEnabled(True)
        self.pages["project"].setEnabled(True)
        self.progress.hide()
        self.stop.hide()
        self.message.clear()
        if self.win.quitting:
            self.win.close()
            return
        archiving = getattr(self, "archiving", False)
        self.archiving = False
        callback, self.done = self.done, None
        if job.error:
            if archiving:
                # Cancel at a file boundary. Never hide versions committed before it.
                try:
                    catalog = mg.vault(self.win.config).entries()
                except Exception:
                    catalog = None
                self.list_entries(catalog)
                self.view.catalog = catalog
                self.view.current.clear()
                self.show_sessions()
                self.totals.setText(self.t["stale"])
            key = {"stopped": "stopped", "resync": "stale"}.get(job.error, "fail")
            if self.win.workspace_page == "versions":
                key = {
                    "resync": "backupStale",
                    "changed": "conflicted",
                    "conflict": "conflicted",
                    "mismatch": "conflicted",
                    "damaged": "badBackup",
                }.get(job.error, key)
            self.message.setText(self.t[key])
        else:
            callback(job.result)
        if self.win.workspace_page == "project" and not self.busy:
            if self.message.text():
                self.win.message.setText(self.message.text())
                self.win.message.setToolTip(self.message.text())
            self.activity.hide()

    def build_overview(self, layout, top):
        t = self.t
        self.scan_button = self.button("action", self.scan, True)
        top.addWidget(self.scan_button)
        self.state = label(t["idle"], "state", True)
        layout.addWidget(self.state)
        self.metrics = {}
        row = box(QHBoxLayout())
        for k in ("budget", "margin", "volume"):
            frame = QFrame()
            frame.setObjectName("card")
            block = box(QVBoxLayout(frame), 16, 4)
            block.addWidget(label(t[k], "muted"))
            self.metrics[k] = label("—", "metric")
            block.addWidget(self.metrics[k])
            row.addWidget(frame, 1)
        layout.addLayout(row)
        self.usage = QProgressBar()
        self.usage.setRange(0, 1000)
        self.usage.setTextVisible(False)
        self.usage.setFixedHeight(9)
        self.usage.setValue(0)
        layout.addWidget(self.usage)
        frame = QFrame()
        frame.setObjectName("card")
        block = box(QVBoxLayout(frame), 16, 8)
        for k in ("rollouts", "history", "runtime", "others", "growth"):
            line = box(QHBoxLayout())
            line.addWidget(label(t[k]))
            line.addStretch()
            self.metrics[k] = label("—", "state")
            line.addWidget(self.metrics[k])
            block.addLayout(line)
        layout.addWidget(frame)
        self.breakdown = label(t["intro"], "muted", True)
        layout.addWidget(self.breakdown)
        self.totals = label("", "state", True)
        layout.addWidget(self.totals)
        layout.addStretch()
        layout.addWidget(label(t["scope"], "muted", True))
        layout.addWidget(self.button("archive", lambda: self.show_page("archive")))

    def scan(self):
        self.run(lambda tell: mg.inspect(self.win.config, tell), self.display)

    def display(self, view):
        self.space.clearSelection()
        self.candidates = []
        fill(self.space, [])
        self.gain.setText(self.t["intro"])
        self.win.inventory_view = self.view = view
        t = self.t
        r = view.report
        self.state.setText(t[("safe", "watch", "high", "near", "over")[mg.level(r.total)]])
        if r.errors or view.sample_error:
            self.state.setText(t["warn"] + f"  ({r.errors})")
        self.usage.setValue(min(1000, r.total * 1000 // mg.BUDGET))
        fields = dict(
            budget=r.total,
            margin=max(0, mg.BUDGET - r.total),
            volume=view.free,
            rollouts=r.sessions_bytes,
            history=r.history_bytes,
            runtime=r.runtime_bytes,
            others=r.other_bytes + r.other_db_bytes,
        )
        for key, val in fields.items():
            self.metrics[key].setText(amount(val))
        self.metrics["growth"].setText(
            "  /  ".join(
                t["sample"] if v is None else ("+" if v > 0 else "") + amount(v)
                for v in view.growth
            )
        )
        counts = Counter(s.kind for s in r.sessions)
        bits = [f"{t[k]} {counts[k]}" for k in ("main", "agent", "approval", "unknown")]
        bits.extend(
            [
                f"Zstd {sum(s.compressed for s in r.sessions)}",
                f"{t['archived']} {sum(s.archived for s in r.sessions)}",
                f"{t['branch']} {sum(s.branch for s in r.sessions)}",
            ]
        )
        self.breakdown.setText(f"{t['rollouts']}  {len(r.sessions)}   ·   " + "   ·   ".join(bits))
        self.verdict.clear()
        self.list_entries(view.catalog)
        self.show_sessions()
        counts = Counter(self.states)
        self.totals.setText(
            t["unavailable"]
            if view.catalog is None
            else "    ·    ".join(
                f"{t[k]} {counts[k]}" for k in ("eligible", "prior", "known", "protect")
            )
        )

    def build_archive(self, layout, top):
        t = self.t
        top.addWidget(self.button("action", self.scan))
        self.save_button = self.button("save", self.save, True)
        self.save_button.setEnabled(False)
        top.addWidget(self.save_button)
        layout.addWidget(label(t["policy"], "muted", True))
        line = box(QHBoxLayout())
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(t["filter"])
        line.addWidget(self.filter, 1)
        self.scope = combo([t[k] for k in ("any", "eligible", "protect", "known", "prior")])
        line.addWidget(self.scope)
        self.count = label("—", "state")
        line.addWidget(self.count)
        layout.addLayout(line)
        self.rows = table([t[k] for k in ("name", "key", "type", "time", "size", "status")])
        for j, w in enumerate((110, 124, 84, 138, 90, 112)):
            self.rows.setColumnWidth(j, w)
        self.rows.itemSelectionChanged.connect(self.update_save)
        self.filter.textChanged.connect(self.refine)
        self.scope.currentIndexChanged.connect(self.refine)
        layout.addWidget(self.rows, 1)
        self.row_info = label(t["verifyHint"], "muted", True)
        self.row_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.row_info)

    def show_sessions(self):
        t = self.t
        known = {e.session_id for e in self.entries}
        self.states = []
        rows = []
        for s in self.view.report.sessions:
            state = (
                "protect"
                if not mg.allowed(s)
                else "known"
                if s.session_id in self.view.current
                else "prior"
                if s.session_id in known
                else "eligible"
            )
            self.states.append(state)
            rows.append(
                (
                    s.project or "—",
                    s.session_id,
                    t[s.kind],
                    datetime.fromtimestamp(s.mtime).strftime("%y-%m-%d %H:%M"),
                    amount(s.physical),
                    t[state],
                )
            )
        fill(self.rows, rows)
        self.refine()

    def refine(self, *_):
        if not self.view:
            return
        self.rows.clearSelection()
        q = self.filter.text().strip().casefold()
        state = ("any", "eligible", "protect", "known", "prior")[self.scope.currentIndex()]
        count = 0
        for i, s in enumerate(self.view.report.sessions):
            show = (state == "any" or state == self.states[i]) and q in (
                s.cwd + " " + s.session_id
            ).casefold()
            self.rows.setRowHidden(i, not show)
            count += show
        self.count.setText(self.t["visible"].format(count, len(self.states)))
        self.update_save()

    def update_save(self):
        indices = selected(self.rows)
        if len(indices) == 1 and self.view and indices[0] < len(self.view.report.sessions):
            s = self.view.report.sessions[indices[0]]
            self.row_info.setText(f"{s.session_id}   ·   {s.path.suffix}   ·   {s.cwd[:130]}")
        else:
            self.row_info.setText(self.t["verifyHint"])
        self.save_button.setEnabled(
            bool(indices)
            and self.view.catalog is not None
            and all(self.states[i] in ("eligible", "prior") for i in indices)
        )

    def save(self):
        selected_rows = [self.view.report.sessions[i] for i in selected(self.rows)]
        if not selected_rows or not all(mg.allowed(s) for s in selected_rows):
            return
        t = self.t
        if (
            QMessageBox.question(
                self,
                "AgentHandoff",
                t["confirm"].format(len(selected_rows), mg.archive_root()),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return

        def batch(tell):
            result = mg.save_selected(self.win.config, selected_rows, tell)
            return result, mg.inspect(self.win.config, tell)

        def saved(result):
            counts, view = result
            self.display(view)
            self.message.setText(t["saved"].format(*counts))

        self.archiving = True
        self.run(batch, saved)

    def build_recover(self, layout, top):
        t = self.t
        top.addWidget(self.button("refresh", self.load_entries))
        self.summary = label(str(mg.archive_root()), "state", True)
        layout.addWidget(self.summary)
        self.versions = table([t[k] for k in ("key", "date", "raw", "size", "status")])
        self.versions.setColumnWidth(1, 165)
        self.versions.setColumnWidth(4, 120)
        self.versions.itemSelectionChanged.connect(self.update_recovery)
        layout.addWidget(self.versions, 1)
        layout.addWidget(label(t["note"], "muted", True))
        line = box(QHBoxLayout())
        self.all_button = self.button("all", lambda: self.verify(True))
        self.verify_button = self.button("verify", lambda: self.verify(False))
        self.restore_button = self.button("restore", self.restore, True)
        self.reveal = self.button("open", self.open_restore)
        self.reveal.hide()
        for b in (self.all_button, self.verify_button, self.reveal, self.restore_button):
            line.addWidget(b)
        layout.addLayout(line)
        self.update_recovery()

    def update_recovery(self):
        n = len(selected(self.versions))
        self.all_button.setEnabled(bool(self.entries))
        self.verify_button.setEnabled(n > 0)
        self.restore_button.setEnabled(n == 1)

    def load_entries(self):
        self.verdict.clear()
        self.list_entries(None)

        def loaded(catalog):
            self.list_entries(catalog)
            if self.view:
                self.view.catalog = catalog
                self.show_sessions()

        self.run(lambda tell: mg.vault(self.win.config).entries(), loaded)

    def list_entries(self, entries):
        t = self.t
        self.entries = entries or []
        objects = {e.digest: e.stored for e in self.entries}
        self.summary.setText(
            t["unavailable"]
            if entries is None
            else t["objects"].format(len(self.entries), len(objects), amount(sum(objects.values())))
            + "   ·   "
            + str(mg.archive_root())
        )
        fill(
            self.versions,
            [
                (
                    e.session_id,
                    datetime.fromisoformat(e.created).astimezone().strftime("%Y-%m-%d %H:%M"),
                    amount(e.size),
                    amount(e.stored),
                    t[self.verdict[e.key]] if e.key in self.verdict else "—",
                )
                for e in self.entries
            ],
        )
        self.update_recovery()

    def verify(self, all_items):
        entries = self.entries if all_items else [self.entries[i] for i in selected(self.versions)]

        def done(passed):
            for e in entries:
                self.verdict[e.key] = "ok" if e.key in passed else "bad"
            self.list_entries(self.entries)
            self.message.setText(self.t["checked"].format(len(passed), len(entries) - len(passed)))

        for e in entries:
            self.verdict.pop(e.key, None)
        self.list_entries(self.entries)
        self.run(lambda tell: mg.verify_entries(self.win.config, entries, tell), done)

    def restore(self):
        entry = self.entries[selected(self.versions)[0]]
        self.reveal.hide()
        self.verdict.pop(entry.key, None)
        self.list_entries(self.entries)

        def done(path):
            self.restored = path.parent
            self.reveal.show()
            self.verdict[entry.key] = "ok"
            self.list_entries(self.entries)
            self.message.setText(self.t["restored"] + " · " + str(path.parent))

        self.run(lambda tell: mg.vault(self.win.config).restore(entry.key), done)

    def open_restore(self):
        try:
            store.check_path(self.restored)
            if self.restored.is_dir() and QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self.restored))
            ):
                return
        except (OSError, store.Blocked):
            pass
        self.message.setText(self.t["fail"])

    def build_search(self, layout, top):
        t = self.t
        self.found = []
        layout.addWidget(label(t["lookup"] if self.win.fresh else t["noProject"], "muted", True))
        line = box(QHBoxLayout())
        self.query = QLineEdit()
        self.query.setPlaceholderText(t["query"])
        self.query.setMaxLength(160)
        self.query.returnPressed.connect(self.search)
        self.query.setEnabled(self.win.fresh)
        line.addWidget(self.query, 1)
        self.kind = combo([t["everything" if k == "all" else k] for k in experience.CATEGORIES])
        line.addWidget(self.kind)
        self.go = self.button("go", self.search, True)
        self.go.setEnabled(self.win.fresh)
        line.addWidget(self.go)
        layout.addLayout(line)
        self.results = table([t[k] for k in ("category", "source", "line", "excerpt")], 3)
        self.results.setColumnWidth(0, 105)
        self.results.setColumnWidth(1, 196)
        self.results.setColumnWidth(2, 62)
        self.results.setSelectionMode(QAbstractItemView.SingleSelection)
        self.results.itemSelectionChanged.connect(self.show_hit)
        layout.addWidget(self.results, 1)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(145)
        layout.addWidget(self.detail)
        self.more = self.button("context", self.context)
        self.more.setEnabled(False)
        self.links = combo([])
        self.links.setMaximumWidth(375)
        self.ref_button = self.button("related", self.read_reference)
        self.links.hide()
        self.ref_button.hide()
        tools = box(QHBoxLayout())
        tools.addWidget(self.more, 1)
        tools.addWidget(self.links)
        tools.addWidget(self.ref_button)
        layout.addLayout(tools)

    def show_hit(self):
        rows = selected(self.results)
        self.more.setEnabled(bool(rows))
        self.links.clear()
        related = self.found[rows[0]].related if rows else ()
        self.links.addItems(list(related))
        self.links.setVisible(bool(related))
        self.ref_button.setVisible(bool(related))
        if rows:
            h = self.found[rows[0]]
            title = f"{h.file}   ·   {h.line}   ·   {h.date}"
            links = "\n" + self.t["related"] + "   " + " · ".join(h.related) if h.related else ""
            self.detail.setPlainText(title + "\n" + h.excerpt + links)
        else:
            self.detail.clear()

    def read_reference(self):
        rows = selected(self.results)
        if not rows:
            return
        hit = self.found[rows[0]]
        name = self.links.currentText()
        self.run(
            lambda tell: experience.reference(self.win.project, hit, name),
            lambda text: self.detail.setPlainText(name + "\n" + text),
        )

    def context(self):
        rows = selected(self.results)
        if rows:
            h = self.found[rows[0]]
            self.run(
                lambda tell: experience.context(self.win.project, h),
                lambda text: self.detail.setPlainText(f"{h.file}   ·   {h.line}\n" + text),
            )

    def search(self):
        if not self.win.fresh:
            return
        q = self.query.text().strip()
        kind = experience.CATEGORIES[self.kind.currentIndex()]
        self.detail.clear()
        fill(self.results, [])

        def done(hits):
            self.found = hits
            fill(self.results, [(self.t[h.category], h.file, h.line, h.excerpt) for h in hits])
            self.message.setText(self.t["hits"].format(len(hits)))
            if hits:
                self.results.selectRow(0)

        self.run(lambda tell: experience.search(self.win.project, q, kind, tell), done)

    def build_versions(self, layout, top):
        t = self.t
        self.snapshots = []
        self.account = self.win.config.get("drive")
        self.backup_button = self.button("createBackup", self.prepare_backup, True)
        self.reload_button = self.button("listVersions", self.load_snapshots)
        self.reload_button.setEnabled(bool(self.win.project and self.account))
        self.backup_button.setEnabled(bool(self.win.fresh and self.account))
        top.addWidget(self.reload_button)
        top.addWidget(self.backup_button)
        layout.addWidget(label(t["versionIntro"], "muted", True))
        self.status = label(
            t["pendingVersions"] if self.reload_button.isEnabled() else t["noProject"],
            "state",
            True,
        )
        layout.addWidget(self.status)
        self.backups = table(
            [t[k] for k in ("version", "snapshot", "countFiles", "raw", "status")], 1
        )
        self.backups.setColumnWidth(0, 146)
        self.backups.setColumnWidth(4, 122)
        self.backups.setSelectionMode(QAbstractItemView.SingleSelection)
        self.backups.itemSelectionChanged.connect(self.snapshot_buttons)
        layout.addWidget(self.backups, 1)
        layout.addWidget(label(t["versionHint"], "muted", True))
        bottom = box(QHBoxLayout())
        self.folder_button = self.button("open", self.open_backup)
        self.folder_button.hide()
        bottom.addWidget(self.folder_button)
        bottom.addStretch()
        self.verify_backup = self.button("verify", self.verify_version)
        self.recover_backup = self.button("restore", self.restore_version, True)
        bottom.addWidget(self.verify_backup)
        bottom.addWidget(self.recover_backup)
        layout.addLayout(bottom)
        self.snapshot_buttons()

    def snapshot_buttons(self):
        for b in (self.verify_backup, self.recover_backup):
            b.setEnabled(len(selected(self.backups)) == 1)

    def show_snapshots(self, items):
        self.snapshots = items
        self.status.setText(
            self.win.project["name"] + "   ·   " + self.t["version"] + f"   {len(items)}"
        )
        fill(
            self.backups,
            [
                (
                    s.key[:14],
                    datetime.fromisoformat(s.created).astimezone().strftime("%Y-%m-%d %H:%M"),
                    s.files,
                    amount(s.size),
                    "—",
                )
                for s in items
            ],
        )
        if items:
            self.backups.selectRow(0)
        self.snapshot_buttons()

    def load_snapshots(self):
        self.folder_button.hide()
        self.show_snapshots([])
        self.run(
            lambda tell: backup.history(self.win.project, self.account).list(), self.show_snapshots
        )

    def prepare_backup(self):
        p, lang, a = self.win.project, self.win.lang, self.account
        self.run(lambda tell: backup.preview(p, lang, a, tell), self.confirm_backup)

    def confirm_backup(self, proposal):
        p, lang, a = self.win.project, self.win.lang, self.account
        if (
            QMessageBox.question(
                self,
                "AgentHandoff",
                self.t["backupAsk"].format(proposal.count, amount(proposal.size))
                + "\n"
                + a["root"],
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return

        def write(tell):
            item = backup.publish(p, lang, a, proposal, tell)
            return item, backup.history(p, a).list()

        def done(result):
            item, items = result
            self.show_snapshots(items)
            self.message.setText(
                self.t["backupSame"]
                if item.key == proposal.parent
                else self.t["backupOK"].format(item.files)
            )

        self.run(write, done)

    def verify_version(self):
        row = selected(self.backups)[0]
        snap = self.snapshots[row]
        self.backups.item(row, 4).setText("—")

        def done(ok):
            self.backups.item(row, 4).setText(self.t["ok" if ok else "bad"])
            self.message.setText(
                self.t["backupOK"].format(snap.files) if ok else self.t["badBackup"]
            )

        self.run(
            lambda tell: backup.history(self.win.project, self.account).verify(snap.key, tell), done
        )

    def restore_version(self):
        row = selected(self.backups)[0]
        snap = self.snapshots[row]
        self.backups.item(row, 4).setText("—")
        self.folder_button.hide()

        def done(path):
            self.backup_path = path
            self.folder_button.show()
            self.backups.item(row, 4).setText(self.t["ok"])
            self.message.setText(self.t["restored"] + " · " + str(path))

        def restore(tell):
            root = mg.vault(self.win.config).root / "project-restore"
            return backup.restore(self.win.project, self.account, snap.key, root, tell)

        self.run(restore, done)

    def open_backup(self):
        try:
            store.check_path(self.backup_path)
            if self.backup_path.is_dir() and QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self.backup_path))
            ):
                return
        except (OSError, store.Blocked):
            pass
        self.message.setText(self.t["fail"])

    def build_upkeep(self, layout, top):
        t = self.t
        self.candidates = []
        self.planner = self.button("plan", self.plan_space, True)
        top.addWidget(self.planner)
        layout.addWidget(label(t["maintIntro"], "muted", True))
        self.gain = label(t["intro"], "state", True)
        layout.addWidget(self.gain)
        self.reasons = (
            "allStatus",
            "ready",
            "undo",
            "unverified",
            "compressed",
            "recent",
            "protected",
            "small",
            "unsupported",
        )
        line = box(QHBoxLayout())
        self.reason = combo([t[k] for k in self.reasons])
        self.reason.currentIndexChanged.connect(self.refine_plan)
        line.addWidget(self.reason)
        line.addStretch()
        self.uncompress = self.button("undo", lambda: self.change_space(True))
        self.compress = self.button("compress", lambda: self.change_space(False), True)
        line.addWidget(self.uncompress)
        line.addWidget(self.compress)
        layout.addLayout(line)
        self.space = table([t[k] for k in ("name", "key", "size", "estimate", "status")])
        self.space.setColumnWidth(1, 158)
        self.space.setColumnWidth(4, 140)
        self.space.itemSelectionChanged.connect(self.space_select)
        layout.addWidget(self.space, 1)
        self.space_select()
        self.auto = QCheckBox(t["autoCheck"])
        self.auto_pack = QCheckBox(t["autoPack"])
        self.auto.setChecked(self.win.config.get("hourly_check") is True)
        self.auto_pack.setChecked(
            self.auto.isChecked() and self.win.config.get("hourly_compression") is True
        )
        self.auto_pack.setEnabled(self.auto.isChecked())
        for b in (self.auto, self.auto_pack):
            layout.addWidget(b)
            b.clicked.connect(self.set_schedule)

    def set_schedule(self):
        cfg = self.win.config
        if not self.auto.isChecked():
            self.auto_pack.setChecked(False)
        if self.auto_pack.isChecked() and not cfg.get("hourly_compression"):
            if (
                QMessageBox.question(
                    self,
                    "AgentHandoff",
                    self.t["autoAsk"],
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                self.auto_pack.setChecked(False)
        updated = {
            **cfg,
            "hourly_check": self.auto.isChecked(),
            "hourly_compression": self.auto_pack.isChecked(),
        }
        try:
            store.save(updated)
            cfg.update(updated)
        except (OSError, store.Blocked):
            self.auto.setChecked(cfg.get("hourly_check") is True)
            self.auto_pack.setChecked(cfg.get("hourly_compression") is True)
            self.message.setText(self.t["fail"])
        self.auto_pack.setEnabled(self.auto.isChecked())

    def scheduled(self):
        if (
            not self.auto.isChecked()
            or self.win.job
            or self.win.quitting
            or QApplication.activeModalWidget()
            or not self.win.isVisible()
        ):
            return
        self.plan_space(automatic=True)

    def plan_space(self, checked=False, *, automatic=False):
        cfg = self.win.config
        auto_pack = automatic and self.auto.isChecked() and self.auto_pack.isChecked()

        def job(tell):
            view = mg.inspect(cfg, tell)
            rows = maintenance.plan(cfg, view, tell)
            result = None
            if auto_pack and mg.level(view.report.total) >= 3 and not view.report.errors:
                ready = list(maintenance.automatic(cfg, rows))
                if ready:
                    result = maintenance.apply(cfg, ready, tell)
                    view = mg.inspect(cfg, tell)
                    rows = maintenance.plan(cfg, view, tell)
            return view, rows, result

        def finished(result):
            self.show_plan(result)
            if (
                automatic
                and not result[2]
                and (result[0].report.errors or mg.level(result[0].report.total))
            ):
                self.message.setText(self.state.text() + " · " + amount(result[0].report.total))

        self.run(job, finished)

    def show_plan(self, result):
        view, rows, changes = result
        self.display(view)
        self.candidates = sorted(rows, key=lambda r: (not r.eligible, r.reason != "undo", -r.bytes))
        ready = [r for r in rows if r.eligible]
        t = self.t
        self.gain.setText(
            t["maintSummary"].format(
                len(ready),
                amount(sum(r.estimate for r in ready)),
                sum(r.reason == "undo" for r in rows),
            )
        )
        if view.report.errors or view.catalog is None:
            self.gain.setText(t["warn"] if view.report.errors else t["unavailable"])
        fill(
            self.space,
            [
                (
                    r.session.project or "—",
                    r.session.session_id,
                    amount(r.bytes),
                    amount(r.estimate) if r.eligible else "—",
                    t[r.reason],
                )
                for r in self.candidates
            ],
        )
        self.refine_plan()
        if changes:
            self.message.setText(
                t["doneMaint"].format(
                    changes.changed, changes.skipped, changes.failed, amount(changes.released)
                )
            )

    def refine_plan(self, *_):
        self.space.clearSelection()
        reason = self.reasons[self.reason.currentIndex()]
        for i, r in enumerate(self.candidates):
            self.space.setRowHidden(i, reason != "allStatus" and r.reason != reason)
        self.space_select()

    def space_select(self):
        rows = [self.candidates[i] for i in selected(self.space)]
        self.compress.setEnabled(bool(rows) and all(r.eligible for r in rows))
        self.uncompress.setEnabled(bool(rows) and all(r.reason == "undo" for r in rows))

    def change_space(self, undo):
        rows = [self.candidates[i] for i in selected(self.space)]
        if not rows or not all(r.reason == ("undo" if undo else "ready") for r in rows):
            return
        if (
            QMessageBox.question(
                self,
                "AgentHandoff",
                self.t["maintAsk"].format(len(rows)),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        cfg = self.win.config

        def apply(tell):
            result = maintenance.apply(cfg, rows, tell, undo=undo)
            view = mg.inspect(cfg, tell)
            return view, maintenance.plan(cfg, view, tell), result

        self.run(apply, self.show_plan)

    def build_drive(self, layout, top):
        t = self.t
        self.check_button = self.button("check", self.check, True)
        ready = bool(self.win.fresh and self.win.config.get("drive"))
        self.check_button.setEnabled(ready)
        top.addWidget(self.check_button)
        layout.addWidget(
            label(self.win.project["name"] if ready else t["noProject"], "state", True)
        )
        layout.addWidget(label(t["bound"], "muted", True))
        frame = QFrame()
        frame.setObjectName("card")
        block = box(QVBoxLayout(frame), 20, 16)
        self.comparison = []
        for key in ("matches", "conflict", "missing", "pending"):
            row = box(QHBoxLayout())
            row.addWidget(label(t[key]))
            row.addStretch()
            val = label("—", "metric")
            self.comparison.append(val)
            row.addWidget(val)
            block.addLayout(row)
        layout.addWidget(frame)
        layout.addStretch()

    def check(self):
        for val in self.comparison:
            val.setText("—")

        def done(result):
            for val, n in zip(
                self.comparison, (result.matched, result.changed, result.missing, result.pending)
            ):
                val.setText(str(n))

        self.run(
            lambda tell: drive_check.check(self.win.project, self.win.config["drive"], tell), done
        )
