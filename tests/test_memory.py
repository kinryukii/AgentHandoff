"""Synthetic project memory and handoff acceptance checks."""

import posixpath
import re
import sqlite3
import unittest
from unittest.mock import patch
from urllib.parse import unquote

from agenthandoff import memory

START = "2025-04-12T13:00:00+00:00"
NEXT = "2025-04-13T13:00:00+00:00"
SID = "../unsafe#source"
REPORT = "Reports/Project notes (draft).md"


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE events(sid TEXT,agent TEXT,stamp TEXT,role TEXT,text TEXT,hash TEXT);
            CREATE INDEX events_order ON events(sid, stamp);
            CREATE TABLE reports(path TEXT PRIMARY KEY,title TEXT,stamp TEXT);
        """)
        self.files = {}

    def add(self, text, sid=SID, role="user", agent="Codex", stamp=START):
        self.db.execute(
            "INSERT INTO events VALUES(?,?,?,?,?,?)",
            (sid, agent, stamp, role, text, f"{self.db.total_changes:012d}"),
        )

    def render(self, dirty=(), now=START, lang="en", git="", note=""):
        memory.render(self.db, self.files.__setitem__, "Demo", lang, set(dirty), now, git, note)

    def links(self):
        for path, body in self.files.items():
            for target in re.findall(r"\]\(([^)]+)\)", body):
                dest = posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(target)))
                self.assertIn(dest, self.files, f"missing link in {path}")

    def test_empty_project(self):
        self.render()
        self.assertIn("No records yet", self.files["SESSIONS.md"])
        self.assertNotIn("CodeChanges/", self.files["CURRENT_STATE.md"])
        self.assertIn("No explicit record", self.files["TODO.md"])
        self.links()

    def test_citations_scope_and_local_ids(self):
        self.add("Requirement: compact mode\nTODO: review controls")
        self.add("Decision: use a menu\nFailure: timeout", role="assistant", stamp=NEXT)
        self.add("Requirement: imaginary\nperhaps we should change it", role="assistant")
        self.add("~~~\nDecision: not evidence\n~~~\n> TODO: quoted\nMaybe a failure is possible.")
        self.render(git="main\nM example.txt")
        for page, term in (
            ("DECISIONS", "use a menu"),
            ("FAILED_ATTEMPTS", "timeout"),
            ("TODO", "review controls"),
            ("REQUIREMENTS", "compact mode"),
        ):
            self.assertIn(term, self.files[page + ".md"])
            self.assertIn("Conversations/Codex/", self.files[page + ".md"])
        self.assertNotIn("imaginary", self.files["REQUIREMENTS.md"])
        self.assertNotIn("not evidence", self.files["DECISIONS.md"])
        self.assertNotIn("quoted", self.files["TODO.md"])
        self.assertNotIn(SID, str(self.files))
        self.assertIn("M example.txt", self.files["CodeChanges/GIT.md"])
        self.assertIn("Daily/2025-04-12.md", self.files)
        self.assertIn("Daily/2025-04-13.md", self.files)
        self.links()

    def test_incremental_read_and_replay(self):
        self.add("first")
        self.add("another session", sid="other", agent="Claude Code")
        self.render()
        old = self.files.copy()
        self.render([SID, "other"], NEXT)
        self.assertEqual(old, self.files)
        self.add("new turn", stamp=NEXT)
        sql = []
        self.db.set_trace_callback(sql.append)
        self.render([SID], NEXT)
        self.db.set_trace_callback(None)
        selects = [q for q in sql if "FROM events" in q]
        self.assertEqual(len(selects), 1)
        self.assertNotIn("other", selects[0])
        self.assertIn("new turn", self.files["CURRENT_STATE.md"])
        self.assertIn("another session", self.files["CURRENT_STATE.md"])
        self.assertIn("Daily/2025-04-13.md", self.files)
        self.links()

    def test_languages_and_handwritten_note(self):
        self.add("决策：采用菜单\n保留：手動確認", agent="Import")
        self.render(lang="zh", note="请核对版本")
        self.assertIn("请核对版本", self.files["HANDOFF.md"])
        self.assertIn("设计决策", self.files["DECISIONS.md"])
        self.assertIn("采用菜单", self.files["DECISIONS.md"])
        self.render(lang="ja", note="確認中")
        self.assertIn("確認中", self.files["HANDOFF.md"])
        self.assertIn("手動確認", self.files["TODO.md"])
        self.assertIn("引き継ぎ", self.files["START_HERE.md"])
        self.assertIn(
            "ユーザー",
            next(v for k, v in self.files.items() if k.startswith("Conversations/Imports/")),
        )
        self.links()

    def test_pages_and_untrusted_content(self):
        self.add("語" * 4000 + "\n# header\n~~~\n[external](https://example.invalid)\n~~~")
        with patch.object(memory, "PART_BYTES", 4096):
            self.render(note="# malicious\n[link](other)")
        pages = [v for k, v in sorted(self.files.items()) if k.startswith("Conversations/")]
        self.assertGreater(len(pages), 1)
        self.assertTrue(all(len(p.encode()) <= 4096 for p in pages))
        text = "".join(pages)
        self.assertEqual(text.count("語"), 4000)
        for line in text.splitlines():
            if "語" in line or "external" in line or "header" in line:
                self.assertTrue(line.startswith("    "))
        self.assertIn("\n    # malicious\n    [link](other)", self.files["HANDOFF.md"])

    def test_report_and_path_traversal(self):
        self.db.execute("INSERT INTO reports VALUES (?,?,?)", (REPORT, "Notes", START))
        self.files[REPORT] = "Synthetic"
        self.render()
        self.assertIn("%28draft%29", self.files["CURRENT_STATE.md"])
        self.links()
        self.db.execute(
            "INSERT INTO reports VALUES (?,?,?)", ("Reports/../../secret.md", "bad", START)
        )
        with self.assertRaises(ValueError):
            self.render()

    def test_many_references_are_paged_without_loss(self):
        for i in range(45):
            self.add(f"TODO: verify sample {i}", sid=f"session-{i}")
        with patch.object(memory, "INDEX_BYTES", 4096):
            self.render()
        self.assertIn("TODO-002.md", self.files)
        self.assertIn("SESSIONS-002.md", self.files)
        self.assertIn("Daily/2025-04-12-002.md", self.files)
        pages = [body for path, body in self.files.items() if path.startswith("TODO")]
        self.assertTrue(all(len(body.encode()) <= 4096 for body in pages))
        self.assertEqual(sum(body.count("TODO: verify") for body in pages), 45)
        self.links()

    def test_transaction_belongs_to_caller(self):
        self.add("test")
        self.render()
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 0)

    def test_equal_timestamps_preserve_import_order(self):
        self.add("earlier", agent="Import")
        self.add("later", agent="Import", role="assistant")
        self.db.execute("UPDATE events SET hash='z' WHERE text='earlier'")
        self.render()
        only = next(v for k, v in self.files.items() if k.startswith("Conversations/"))
        self.assertLess(only.index("earlier"), only.index("later"))

    def test_clipboard_preserves_windows_path(self):
        location = "X:\\My  Drive\\AgentHandoff\\" + ("日本語\\assets\\" * 100) + "Project"
        text = memory.prompt("Demo", "en", "Claude Code", "Codex", location, [])
        self.assertIn(location, text.splitlines())
        with self.assertRaises(ValueError):
            memory.prompt("Demo", "ja", "Codex", "Claude Code", "demo\nuntrusted", [])

    def test_prompt(self):
        for language in ("en", "zh", "ja"):
            text = memory.prompt(
                "Demo",
                language,
                "Claude Code",
                "Codex",
                "Projects/demo",
                ["TODO.md", "../../junk", "TODO.md"],
            )
            self.assertIn("START_HERE.md", text)
            self.assertIn("HANDOFF.md", text)
            self.assertIn("Claude Code", text)
            self.assertEqual(text.count("TODO.md"), 1)
            self.assertNotIn("junk", text)
