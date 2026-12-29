"""Synthetic, local-only evidence navigation and snapshot integrity."""

from dataclasses import replace

import pytest

from agenthandoff import engine, experience, store

SID = "f129d4a0-7446-49bb-8530-496aa292a65c"


@pytest.fixture()
def project(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    monkeypatch.setattr(store, "home", lambda: root / "app")
    monkeypatch.setattr(engine, "home", store.home)
    source = root / "demo"
    source.mkdir()
    p = store.new_project(source, "Demo")
    report = source / "report.md"
    report.write_text(
        "First line\nFailure: Trial [B].* failed.\nCorrection: change B to C\n"
        "Verification: 12 passed\nResult: report alpha\n"
        + ("abc " * 400)
        + "needle"
        + ("abc " * 400),
        encoding="utf8",
    )
    p.update(git=False, agents=[], reports=[str(report)])
    p["last"] = engine.synchronize(p, "en")
    return p


def test_analyze_tracks_session_and_does_not_claim_outcomes(tmp_path):
    alias = f"Conversations/{SID}-001.md"
    text = (
        "# Header\n## 用户 · 2025-03-01T01:11:32 JST\n    我希望看原文\n    不是，我的意思是另一项\n"
        "## 答复 · 2025-03-02T02:11:32 JST\n    我希望看原文\n    失败原因：出错\n"
        "    **决定**：停止实验\n    検証結果：未確認\n    Result: [notes](../Reports/demo.md)\n"
        "    [remote](https://example.invalid) [x](../../escape.md) [y](/local.md)\n"
        "    If tests pass we could try X.\n    ~~~\n    Decision: speculative\n    ~~~\n"
    )
    items = list(experience.analyze([(alias, text)]))
    assert all(x.session_id == SID for x in items)
    assert [x.category for x in items if x.category != "other"] == [
        "requirement",
        "correction",
        "failure",
        "decision",
        "verification",
        "result",
    ]
    assert items[2].date == "2025-03-01"
    assert items[-1].date == "2025-03-02"
    assert items[9].related == ("Reports/demo.md",)
    assert items[10].related == ()
    assert items[-1].line == 14
    assert (
        list(experience.analyze([(f"Archive/2025/04/11/{SID}-001.md", "Requirement: one")]))[0].date
        == "2025-04-11"
    )
    for unsafe in ("../other.md", "http://x.md", "a.json", str(tmp_path / "real.md")):
        with pytest.raises(store.Blocked, match="unsafe"):
            list(experience.analyze([(unsafe, "Failure: one")]))


def test_search_exact_categories_and_safe_context(project):
    root = store.location(project)
    stamp = (root / "state.sqlite3").stat().st_mtime_ns
    (root / "memory/unlisted.md").write_text("Result: notListed", encoding="utf8")
    assert not experience.search(project, "notListed")
    events = []
    hits = experience.search(project, "trial [b].*", "failure", lambda *event: events.append(event))
    assert len(hits) == 1 and events[-1][0] == events[-1][1]
    hit = hits[0]
    assert hit.file.startswith("Reports/")
    text = experience.context(project, hit)
    assert "First line" in text and "change B to C" in text and "›" in text
    assert not experience.search(project, "trial [b].*", "verification")
    assert experience.search(project, "", "correction")[0].excerpt == "Correction: change B to C"
    assert experience.search(project, "", "verification")[0].excerpt == "Verification: 12 passed"
    long = experience.search(project, "needle")[0]
    assert len(long.excerpt) <= 222
    assert "needle" in experience.context(project, long)
    assert len(experience.search(project, "", limit=2)) == 2
    assert experience.search(project, "", limit=0) == []
    for item in (
        replace(hit, file="../invalid.md"),
        replace(hit, line=-1),
        replace(hit, line=2000000),
    ):
        with pytest.raises(store.Blocked):
            experience.context(project, item)
    assert (root / "state.sqlite3").stat().st_mtime_ns == stamp
    assert not list(root.glob("*.sqlite3-*"))


def test_tamper_rejected(project):
    hit = experience.search(project, "trial [b].*")[0]
    (store.location(project) / "memory" / hit.file).write_text("Changed", encoding="utf8")
    with pytest.raises(store.Blocked, match="resync"):
        experience.context(project, hit)
    with pytest.raises(store.Blocked, match="resync"):
        experience.search(project, "Changed")


def test_changed_policy_rejected(project):
    project["reports"] = []
    with pytest.raises(store.Blocked, match="resync"):
        experience.search(project, "")


def test_cancel_and_invalid_search(project):
    def stop(*_):
        raise InterruptedError

    with pytest.raises(InterruptedError):
        experience.search(project, "x", notify=stop)
    with pytest.raises(store.Blocked):
        experience.search(project, "x" * 161)
    with pytest.raises(store.Blocked):
        experience.search(project, "", "unsupported")


def test_reference_rechecks_actual_link_and_source(project):
    hits = experience.search(project, "")
    hit = next(h for h in hits if h.related)
    name = hit.related[0]
    assert experience.reference(project, hit, name)
    with pytest.raises(store.Blocked):
        experience.reference(project, replace(hit, related=("not-listed.md",)), "not-listed.md")
    (store.location(project) / "memory" / hit.file).write_bytes(b"stale")
    with pytest.raises(store.Blocked):
        experience.reference(project, hit, name)
