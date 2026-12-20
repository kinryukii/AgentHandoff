"""Synthetic end-to-end tests. All data, Git, settings and delivery roots are temporary."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agenthandoff import drive, engine, store


def event(index, text, kind="user_message", **extra):
    return dict(
        type="event_msg",
        timestamp=f"2025-04-02T00:00:{index:02}Z",
        payload=dict(type=kind, message=text, **extra),
    )


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.base / "Project"
        self.repo.mkdir()
        self.dest = self.base / "My Drive"
        self.dest.mkdir()
        self.local = self.base / "app"
        self.sessions = self.base / "codex" / "sessions"
        self.sessions.mkdir(parents=True)
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "CODEX_HOME": str(self.sessions.parent),
                    "CLAUDE_CONFIG_DIR": str(self.base / "claude"),
                    "HOME": str(self.base),
                    "USERPROFILE": str(self.base),
                    "XDG_CONFIG_HOME": str(self.base / "config"),
                },
            )
        )
        self.enterContext(patch.object(store, "home", return_value=self.local))
        self.enterContext(patch.object(engine, "home", return_value=self.local))
        self.enterContext(
            patch.object(drive, "detect", side_effect=AssertionError("unexpected scan"))
        )
        self.p = store.new_project(self.repo, "Demo")
        self.memory = store.location(self.p) / "memory"

    def session(self, *rows, name="rollout-demo.jsonl", root=None):
        path = self.sessions / name
        meta = dict(type="session_meta", payload=dict(cwd=str(root or self.repo), id="example"))
        path.write_text("".join(json.dumps(item) + "\n" for item in (meta, *rows)), encoding="utf8")
        return path

    def contents(self):
        manifest = engine.manifest(self.p, "en")
        return "\n".join(engine.preview(self.p, k, sha) for k, sha in manifest.items())

    def bind(self):
        return {"root": str(self.dest), "binding": drive.bind(self.dest)}

    def test_empty_then_recheck_is_stable(self):
        with self.assertRaises(store.Blocked):
            engine.manifest(self.p, "en")
        first = engine.synchronize(self.p, "en")
        self.assertEqual(first["counts"], {})
        self.assertTrue((self.memory / "START_HERE.md").is_file())
        self.assertEqual(list(self.dest.iterdir()), [])
        for full in (False, True):
            with patch.object(engine, "utc", return_value="2030-01-01T00:00:00+00:00"):
                result = engine.synchronize(self.p, "en", full=full)
            self.assertEqual(result["snapshot"], first["snapshot"])
            self.assertEqual(result["stats"].get("written", 0), 0)

    def test_replaced_project_cannot_reuse_a_review(self):
        engine.synchronize(self.p, "en")
        self.repo.rename(self.repo.with_name("old-project"))
        self.repo.mkdir()
        with self.assertRaises(store.Blocked):
            engine.manifest(self.p, "en")
        with self.assertRaises(store.Blocked):
            engine.synchronize(self.p, "en")

    def test_append_duplicate_and_unrelated_sources(self):
        record = event(1, "Requirement: test the menu")
        path = self.session(record, record)
        self.session(event(1, "other conversation"), name="rollout-other.jsonl", root=self.base)
        result = engine.synchronize(self.p, "en")
        self.assertEqual(result["counts"], {"Codex": 1})
        self.assertEqual(result["stats"]["added"], 1)
        self.assertNotIn("other conversation", self.contents())
        with path.open("a", encoding="utf8") as f:
            f.write(json.dumps(event(2, "Decision: show an icon", "agent_message")) + "\n")
        next_run = engine.synchronize(self.p, "en")
        self.assertEqual(next_run["stats"]["added"], 1)
        self.assertIn("show an icon", (self.memory / "DECISIONS.md").read_text("utf8"))
        self.assertEqual(engine.synchronize(self.p, "en", full=True)["stats"].get("written", 0), 0)

    def test_reports_and_imports(self):
        exported = self.base / "export.json"
        exported.write_text(
            json.dumps(
                {
                    "messages": [
                        {"role": "user", "content": "sample export"},
                        {"role": "system", "content": "discard this input"},
                        {"role": "assistant", "content": "discard that answer", "hidden": True},
                    ]
                }
            ),
            encoding="utf8",
        )
        good = self.base / "review.md"
        good.write_text("# Report title\n[untrusted](other.md)", encoding="utf8")
        rejected = self.base / "credentials.md"
        rejected.write_text("password:\nreject-this-value", encoding="utf8")
        oversized = self.base / "oversized.md"
        oversized.write_bytes(b"x" * (128 * 1024 + 1))
        self.p.update(
            imports=[str(exported)], reports=[str(p) for p in (good, rejected, oversized)]
        )
        result = engine.synchronize(self.p, "en")
        self.assertEqual(result["counts"], {"Import": 1})
        self.assertEqual(result["stats"]["reports"], 1)
        snapshot = self.contents()
        self.assertIn("sample export", snapshot)
        self.assertIn("    [untrusted](other.md)", snapshot)
        self.assertNotIn("discard", snapshot)
        self.assertNotIn("reject-this-value", snapshot)
        self.assertNotIn("oversized", snapshot)
        self.assertEqual(len(list((self.memory / "Reports").glob("*.md"))), 1)

    def test_changed_or_missing_report_drops_from_review_then_recovers(self):
        report = self.base / "summary.md"
        report.write_text("safe report text", encoding="utf8")
        self.p["reports"] = [str(report)]
        engine.synchronize(self.p, "en")
        original = engine.manifest(self.p, "en")
        name = next(k for k in original if k.startswith("Reports/"))
        account = self.bind()
        engine.publish(self.p, "en", account, original)
        remote = self.dest / "AgentHandoff" / "Projects" / self.p["slug"] / name
        report.write_text("password:\nnew-private-placeholder", encoding="utf8")
        engine.synchronize(self.p, "en")
        fresh = engine.manifest(self.p, "en")
        self.assertNotIn(name, fresh)
        self.assertNotIn(name, self.contents())
        self.assertNotIn("new-private-placeholder", self.contents())
        engine.publish(self.p, "en", account, fresh)
        self.assertIn("safe report text", remote.read_text("utf8"))
        report.write_text("updated public text", encoding="utf8")
        engine.synchronize(self.p, "en")
        self.assertIn("updated public text", self.contents())
        # A brief unmount can restore a file with identical size and mtime.
        parked = report.rename(self.base / "unmounted.md")
        engine.synchronize(self.p, "en")
        self.assertNotIn(name, engine.manifest(self.p, "en"))
        parked.rename(report)
        engine.synchronize(self.p, "en")
        self.assertIn(name, engine.manifest(self.p, "en"))
        self.assertIn("updated public text", self.contents())

    def test_interrupted_ingestion_rolls_back(self):
        self.session(event(1, "Review request"))

        def interrupt(i, n, item):
            if item == "Markdown":
                raise InterruptedError

        with self.assertRaises(InterruptedError):
            engine.synchronize(self.p, "en", notify=interrupt)
        with store.database(self.p) as db:
            for table in ("events", "sources", "files"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
        self.assertEqual(engine.synchronize(self.p, "en")["stats"]["added"], 1)

    def test_interrupted_write_recovers_from_queue(self):
        self.session(event(1, "Review request"))
        with patch.object(engine, "atomic", side_effect=OSError("simulated full disk")):
            with self.assertRaises(OSError):
                engine.synchronize(self.p, "en")
        with self.assertRaises(store.Blocked):
            engine.manifest(self.p, "en")
        result = engine.synchronize(self.p, "en")
        self.assertEqual(result["stats"].get("added", 0), 0)
        self.assertEqual(result["stats"]["written"], result["files"])
        self.assertIn("Review request", self.contents())

    def test_review_publish_and_policy_change(self):
        self.session(
            event(1, "first request"),
            event(2, "progress marker", "agent_message", phase="commentary"),
        )
        manual = self.base / "manual.md"
        manual.write_text("imported history", encoding="utf8")
        self.p["imports"] = [str(manual)]
        engine.synchronize(self.p, "en")
        self.assertFalse((self.dest / "AgentHandoff").exists())
        account = self.bind()
        remote = self.dest / "AgentHandoff" / "Projects" / self.p["slug"]
        original = engine.manifest(self.p, "en")
        with self.assertRaises(store.Blocked):
            engine.publish(self.p, "en", account, {})
        self.assertFalse(remote.exists())
        self.assertEqual(engine.publish(self.p, "en", account, original), len(original))
        self.assertTrue((remote / "START_HERE.md").exists())
        self.assertEqual(engine.publish(self.p, "en", account, original), 0)
        old_copy = next((remote / "Conversations" / "Imports").glob("*.md"))
        self.p.update(agents=["Codex"], progress=False)
        with self.assertRaises(store.Blocked):
            engine.publish(self.p, "en", account, original)
        engine.synchronize(self.p, "en")
        with self.assertRaises(store.Blocked):
            engine.publish(self.p, "en", account, original)
        fresh = engine.manifest(self.p, "en")
        self.assertFalse(any(name.startswith("Conversations/Imports/") for name in fresh))
        text = self.contents()
        self.assertIn("first request", text)
        self.assertNotIn("imported history", text)
        self.assertNotIn("progress marker", text)
        engine.publish(self.p, "en", account, fresh)
        self.assertTrue(old_copy.exists(), "narrowing the filter must not delete remote history")

    def test_tamper_and_secret_note_blocked(self):
        self.p["note"] = "password:\nexample-placeholder"
        with self.assertRaises(store.Blocked):
            engine.synchronize(self.p, "en")
        self.p["note"] = "check layout"
        engine.synchronize(self.p, "en")
        original = engine.manifest(self.p, "en")
        account = self.bind()
        (self.memory / "HANDOFF.md").write_text("modified after preview", encoding="utf8")
        with self.assertRaises(store.Blocked):
            engine.publish(self.p, "en", account, original)
        self.assertFalse(any((self.dest / "AgentHandoff" / "Projects").iterdir()))

    @unittest.skipUnless(shutil.which("git"), "requires git")
    def test_git_uses_metadata_only(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

        def git(*args):
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(self.repo),
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=synthetic@example.invalid",
                    *args,
                ],
                env=env,
                check=True,
                capture_output=True,
            )

        git("init", "-q")
        source = self.repo / "example.py"
        source.write_text("private_source_value = True\n", encoding="utf8")
        git("add", "example.py")
        git("commit", "-qm", "Initial example")
        source.write_text("private_source_value = False\n", encoding="utf8")
        (self.repo / "credentials.pem").write_text("placeholder", encoding="utf8")
        engine.synchronize(self.p, "en")
        output = (self.memory / "CodeChanges" / "GIT.md").read_text("utf8")
        self.assertIn("Initial example", output)
        self.assertIn("example.py", output)
        self.assertNotIn("private_source_value", output)
        self.assertNotIn("credentials.pem", output)
        self.p["git"] = False
        engine.synchronize(self.p, "en")
        self.assertNotIn("CodeChanges/GIT.md", engine.manifest(self.p, "en"))
