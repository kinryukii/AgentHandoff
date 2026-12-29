"""Only synthetic, generated project memory may enter search results."""

import os

import pytest

from agenthandoff import engine, store
from agenthandoff.find_memory import search


@pytest.fixture()
def project(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    monkeypatch.setattr(store, "home", lambda: base / "app")
    monkeypatch.setattr(engine, "home", store.home)
    source = base / "demo"
    source.mkdir()
    project = store.new_project(source, "Demo")
    report = source / "result.md"
    report.write_text("# Report\nTrial [B].* 你好\n" + ("x " * 200) + "trial", encoding="utf8")
    project.update(git=False, agents=[], reports=[str(report)])
    project["last"] = engine.synchronize(project, "en")
    return project


def test_only_generated_snapshot_is_searched(project):
    root = store.location(project)
    db = root / "state.sqlite3"
    stamp = db.stat().st_mtime_ns
    (root / "memory" / "unregistered.md").write_text("not-in-memory", encoding="utf8")
    report = next((root / "memory" / "Reports").glob("*.md"))
    hits = search(project, "trial [b].* 你好")
    assert len(hits) == 1
    hit = hits[0]
    assert hit.file == "Reports/" + report.name
    assert (
        hit.line > 0 and hit.excerpt in report.read_text(encoding="utf8").splitlines()[hit.line - 1]
    )
    assert not search(project, "not-in-memory")
    assert not search(project, "  ")
    assert not search(project, "trial", limit=0)
    assert len(search(project, "Trial", limit=1)) == 1
    assert all(len(item.excerpt) <= 222 for item in search(project, "Trial"))
    assert stamp == db.stat().st_mtime_ns
    assert not list(root.glob("*.sqlite3-*"))


def test_modified_document_and_policy_change_are_rejected(project):
    (store.location(project) / "memory" / "HANDOFF.md").write_bytes(b"unreviewed")
    with pytest.raises(store.Blocked, match="resync"):
        search(project, "unreviewed")


def test_changed_source_policy_is_not_searchable(project):
    project["reports"] = []
    with pytest.raises(store.Blocked, match="resync"):
        search(project, "trial")


def test_hardlinks_are_rejected(project, tmp_path):
    page = store.location(project) / "memory" / "HANDOFF.md"
    os.link(page, tmp_path / "alias.md")
    with pytest.raises(store.Blocked, match="unsafe"):
        search(project, "something")


def test_no_new_database_is_created(project):
    source = store.location(project).parents[2] / "new"
    source.mkdir()
    project = store.new_project(source, "New")
    with pytest.raises(store.Blocked, match="resync"):
        search(project, "reference")
    assert not store.location(project).exists()
