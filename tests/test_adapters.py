"""Offline synthetic fixtures only. No user home, provider accounts, or API needed."""

import json
import os
import re
import sqlite3
from contextlib import closing

import pytest
import zstandard

from agenthandoff import adapters
from agenthandoff.privacy import clean, unsafe

STAMP = "2025-06-01T09:02:03.123+09:00"


def line(**fields):
    return (json.dumps(dict(timestamp=STAMP, **fields), ensure_ascii=False) + "\n").encode()


def meta(project, **extra):
    details = dict(id="sample-1", cwd=str(project), source="cli", base_instructions="omit this")
    details.update(extra)
    return line(type="session_meta", payload=details)


def codex(role="user", body="Public note", **kw):
    block = dict(type="input_text" if role == "user" else "output_text", text=body)
    return line(
        type="response_item", payload=dict(type="message", role=role, content=[block], **kw)
    )


def claude(project, role="user", content="Sketch the interface", **extra):
    return line(
        type=role,
        message=dict(role=role, content=content),
        sessionId="room-42",
        cwd=str(project),
        **extra,
    )


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    project = tmp_path / "Example App"
    project.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    return project


def test_whitelist_discovery(workspace):
    root = workspace.parent
    codex_dir = root / "codex" / "sessions" / "2025" / "06" / "01"
    archived = root / "codex" / "archived_sessions"
    claude_dir = root / "claude" / "projects" / re.sub(r"[^a-zA-Z0-9]", "-", str(workspace))
    for folder in (codex_dir, archived, claude_dir / "subagents", claude_dir.parent / "other"):
        folder.mkdir(parents=True)
    normal = codex_dir / "rollout-demo.jsonl"
    compressed = archived / "rollout-demo.jsonl.zst"
    normal_claude = claude_dir / "demo.jsonl"
    manual = root / "selection.md"
    for file in (
        normal,
        compressed,
        normal_claude,
        manual,
        codex_dir / "notes.jsonl",
        claude_dir / "agent-sub.jsonl",
        claude_dir / "subagents" / "private.jsonl",
        claude_dir.parent / "other" / "demo.jsonl",
        root / "auth.json",
    ):
        file.touch()
    assert set(adapters.discover(workspace, [manual, manual, root / "auth.json"])) == {
        (normal, "Codex"),
        (compressed, "Codex"),
        (normal_claude, "Claude Code"),
        (manual, "Import"),
    }
    assert list(adapters.discover(workspace, [manual], ["Import"])) == [(manual, "Import")]
    assert list(adapters.discover(workspace, [manual], [])) == []


def test_index_is_negative_only(workspace):
    home = workspace.parent / "codex"
    sessions = home / "sessions"
    sessions.mkdir(parents=True)
    hidden = "12345678-0000-4444-5555-000000000001"
    unknown = "12345678-0000-4444-5555-000000000002"
    for sid in (hidden, unknown):
        (sessions / f"rollout-{sid}.jsonl").write_bytes(meta(workspace, source="exec") + codex())
    path = home / "state_5.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE threads(id TEXT, source TEXT)")
        db.execute("INSERT INTO threads VALUES(?,?)", (hidden, '{"subagent":"example"}'))
        db.commit()
    before = path.stat().st_mtime_ns
    found = list(adapters.discover(workspace, []))
    assert found == [(sessions / f"rollout-{unknown}.jsonl", "Codex")]
    assert path.stat().st_mtime_ns == before
    assert not list(home.glob("*.sqlite-*"))
    assert adapters.parse(*found[0], workspace)[1]["reason"] == "internal"
    path.write_bytes(b"unknown SQLite layout")
    assert len(list(adapters.discover(workspace, []))) == 2


def test_codex_public_blocks_and_mirrors(workspace):
    p = workspace / "rollout-demo.jsonl"
    p.write_bytes(
        meta(workspace)
        + codex()
        + line(type="event_msg", payload={"type": "user_message", "message": "Public note"})
        + line(type="event_msg", payload={"type": "agent_message", "message": "Working"})
        + codex("assistant", "Working", phase="commentary")
        + codex("assistant", "Done", phase="final_answer")
        + codex("system")
        + codex("developer")
        + codex("assistant", channel="analysis")
        + codex("assistant", recipient="delegate")
        + codex("user", "<environment_context>")
        + line(type="response_item", payload={"type": "reasoning", "summary": "omit"})
        + line(type="event_msg", payload={"type": "tool_end", "output": "omit"})
    )
    messages, state = adapters.parse(p, "Codex", workspace)
    assert [(e["role"], e["text"]) for e in messages] == [
        ("user", "Public note"),
        ("progress", "Working"),
        ("assistant", "Done"),
    ]
    assert messages[0]["stamp"] == "2025-06-01T00:02:03.123000+00:00"
    assert state["offset"] == p.stat().st_size
    assert state["reason"] == ""
    assert "omit" not in json.dumps([messages, state])


def test_unrelated_before_content_and_subagent(workspace):
    p = workspace / "rollout-demo.jsonl"
    for header, reason in [
        (meta(workspace.parent / "Example App unrelated"), "unrelated"),
        (meta(workspace, source={"subagent": "worker"}), "internal"),
        (meta(workspace, parent_thread_id="parent"), "internal"),
        (meta(workspace, source="exec"), "internal"),
    ]:
        p.write_bytes(header + codex())
        messages, state = adapters.parse(p, "Codex", workspace)
        assert messages == []
        assert state["reason"] == reason
        assert state["offset"] == len(header)


def test_cursor_partial_append_truncate_replacement(workspace):
    p = workspace / "rollout-demo.jsonl"
    first = meta(workspace) + codex()
    second = codex("assistant", "Published")
    p.write_bytes(first + second[:17])
    batch, state = adapters.parse(p, "Codex", workspace)
    assert len(batch) == 1 and state["offset"] == len(first)
    with p.open("ab") as f:
        f.write(second[17:])
    batch, state = adapters.parse(p, "Codex", workspace, json.loads(json.dumps(state)))
    assert [e["text"] for e in batch] == ["Published"]
    assert not adapters.parse(p, "Codex", workspace, state)[0]
    p.write_bytes(meta(workspace.parent) + codex("user", "Unrelated" * 120))
    batch, skipped = adapters.parse(p, "Codex", workspace, state)
    assert not batch and skipped["reason"] == "unrelated"
    p.write_bytes(meta(workspace) + codex(body="Rebuilt"))
    assert adapters.parse(p, "Codex", workspace, state)[0][0]["text"] == "Rebuilt"


def test_archive_boundaries(workspace, monkeypatch):
    p = workspace / "rollout-demo.jsonl.zst"
    compressor = zstandard.ZstdCompressor()
    p.write_bytes(compressor.compress(meta(workspace)) + compressor.compress(codex()))
    assert adapters.parse(p, "Codex", workspace)[0][0]["text"] == "Public note"
    p.write_bytes(b"not compressed")
    assert adapters.parse(p, "Codex", workspace)[1]["reason"] == "invalid"
    monkeypatch.setattr(adapters, "MAX_STREAM", 512)
    p.write_bytes(compressor.compress(meta(workspace) + codex(body="x" * 10000)))
    assert adapters.parse(p, "Codex", workspace)[1]["reason"] == "oversize"


def test_claude_mixed_content(workspace):
    p = workspace / "demo.jsonl"
    p.write_bytes(
        claude(workspace)
        + claude(
            workspace,
            "assistant",
            [
                {"type": "thinking", "thinking": "omit"},
                {"type": "tool_use", "input": "omit"},
                {"type": "text", "text": "Visible answer"},
            ],
        )
        + claude(workspace, content=[{"type": "tool_result", "content": "omit"}])
        + claude(workspace, content="omit", isSidechain=True)
        + claude(workspace, content="omit", isMeta=True)
        + claude(workspace.parent, content="omit")
    )
    batch, _ = adapters.parse(p, "Claude Code", workspace)
    assert [e["text"] for e in batch] == ["Sketch the interface", "Visible answer"]
    with p.open("ab") as f:
        f.write(claude(workspace.parent, content="omit"))
    assert adapters.parse(p, "Claude Code", workspace.parent / "missing")[0] == []


@pytest.mark.parametrize(
    "name", ["auth.json", "secrets.json", ".env.md", "notes.txt", "private-key.jsonl"]
)
def test_blocked_import_names(workspace, name):
    p = workspace / name
    p.write_text("forbidden")
    assert adapters.parse(p, "Import", workspace)[1]["reason"] == "invalid"


def test_import_formats(workspace):
    public = {"role": "user", "content": "An example", "timestamp": STAMP}
    hidden = {"role": "system", "content": "omit", "timestamp": STAMP}
    for name, data in {
        "demo.md": "An example",
        "demo.json": json.dumps({"messages": [hidden, public]}),
        "demo.jsonl": json.dumps(hidden) + "\n" + json.dumps(public),
    }.items():
        p = workspace / name
        p.write_text(data, encoding="utf8")
        batch, state = adapters.parse(p, "Import", workspace)
        assert [row["text"] for row in batch] == ["An example"]
        assert state["reason"] == ""


def test_import_omits_nonpublic_messages(workspace):
    path = workspace / "notes.json"
    values = [
        {"role": "assistant", "content": "omit", **field}
        for field in (
            {"phase": "analysis"},
            {"recipient": "worker"},
            {"agentId": "side"},
            {"type": "tool_call"},
            {"isSidechain": True},
            {"isMeta": True},
        )
    ]
    path.write_text(json.dumps(values), encoding="utf8")
    assert adapters.parse(path, "Import", workspace)[0] == []


def test_mixed_blocks_do_not_leak_split_secrets(workspace):
    def text(s):
        return dict(type="text", text=s)

    path = workspace / "demo.jsonl"
    path.write_bytes(
        claude(workspace, content=[text("password:"), text("omit")])
        + claude(workspace, content=[text("<system-reminder>omit"), text("Visible")])
    )
    assert [e["text"] for e in adapters.parse(path, "Claude Code", workspace)[0]] == ["Visible"]


def test_hard_link_rejected(workspace):
    p = workspace / "original.md"
    p.write_text("sample")
    link = workspace / "copy.md"
    try:
        os.link(p, link)
    except OSError:
        pytest.skip("Hard links unavailable")
    assert not adapters.parse(link, "Import", workspace)[0]


@pytest.mark.parametrize(
    "payload",
    [
        "password:\nnever_publish",
        "API_KEY=never_publish",
        "Authorization: Bearer never_publish",
        "-----BEGIN PRIVATE KEY-----\nnever_publish\n-----END PRIVATE KEY-----",
        "api\u200b_key：never_publish",
        "Cookie: never_publish",
        "access-token=never_publish",
        "口令：never_publish",
        "パスワード：never_publish",
        "stderr: never_publish",
        "<system-reminder>never_publish",
        "<analysis>never_publish</analysis>",
        "# AGENTS.md instructions\nnever_publish",
        "data:image/png;base64,never_publish",
        "https://example.invalid/?token=never_publish",
        "![remote](https://example.invalid/track)",
        "<iframe src='private'>",
        "passphrase:\nnever_publish",
    ],
)
def test_secret_rejection(payload):
    assert unsafe(payload)
    assert not clean(payload)


def test_safe_output():
    for item in (
        "C:/Users/TestName/docs",
        "/home/TestName/config",
        "TestName@example.invalid",
        r"D:\TestName\source",
        "+1 222 222 2222",
    ):
        assert unsafe(item)
        masked = clean("Example " + item)
        assert "TestName" not in masked and not unsafe(masked)
    assert clean("日本語 English 中文") == "日本語 English 中文"
    assert clean("x" + " \n" * 1200 + "y").endswith("y")
