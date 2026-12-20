"""Drive contract tests on disposable, synthetic directories only."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from agenthandoff import drive


def digest(data):
    return hashlib.sha256(data).hexdigest()


def put(local, name, text):
    path = local / name
    path.parent.mkdir(exist_ok=True, parents=True)
    data = text.encode()
    path.write_bytes(data)
    return digest(data)


@pytest.fixture
def roots(tmp_path):
    root = tmp_path.resolve() / "My Drive"
    local = tmp_path.resolve() / "local"
    root.mkdir()
    local.mkdir()
    return root, local


def upload(root, local, binding, files, previous=None, *, slug="demo", full=False, progress=None):
    return drive.publish(
        root, binding, slug, local, files, previous or {}, progress or (lambda *args: None), full
    )


def test_detect_only_proposes_candidates(roots, monkeypatch):
    root, _ = roots
    jp = root.parent / "マイドライブ"
    jp.mkdir()
    monkeypatch.setattr(drive, "_mounts", lambda: [root.parent])
    assert set(drive.detect()) == {root, jp}
    assert not list(root.iterdir())
    assert not list(jp.iterdir())


def test_missing_project_folder_requires_explicit_full_check(roots):
    root, local = roots
    binding = drive.bind(root)
    files = {"START_HERE.md": put(local, "START_HERE.md", "test")}
    previous = upload(root, local, binding, files)
    folder = root / "AgentHandoff" / "Projects" / "demo"
    folder.rename(folder.with_name("moved"))
    with pytest.raises(OSError):
        upload(root, local, binding, files, previous)
    upload(root, local, binding, files, previous, full=True)
    assert (folder / "START_HERE.md").read_text() == "test"


def test_bind_and_confirm(roots):
    root, local = roots
    with pytest.raises(FileNotFoundError):
        drive.bind(root / "unmounted")
    base = root / "AgentHandoff"
    base.mkdir()
    (base / "foreign").write_text("original")
    with pytest.raises(drive.DriveError, match="mismatch"):
        drive.bind(root)
    assert [f.name for f in base.iterdir()] == ["foreign"]
    binding = drive.bind(local)
    assert drive.bind(local) == binding
    with pytest.raises(drive.DriveError, match="mismatch"):
        upload(local, root, "f" * 32, {})
    assert not list((local / "AgentHandoff/Projects").iterdir())


def test_publish_retry_noop_and_repair(roots):
    root, local = roots
    binding = drive.bind(root)
    base = root / "AgentHandoff"
    dest = base / "Projects/demo"
    name = "Daily/example.md"
    snapshot = {
        "START_HERE.md": put(local, "START_HERE.md", "start"),
        name: put(local, name, "first"),
    }
    calls = []

    def interrupt(i, total, path):
        calls.append((i, total, path))
        if i == 2:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        upload(root, local, binding, snapshot, progress=interrupt)
    assert calls == [(1, 2, name), (2, 2, "START_HERE.md")]
    stamp = (dest / name).stat().st_mtime_ns
    assert not (dest / "START_HERE.md").exists()
    receipt = upload(root, local, binding, snapshot)
    assert receipt == snapshot
    assert (dest / name).stat().st_mtime_ns == stamp
    index = base / "PROJECT_INDEX.md"
    stamp = index.stat().st_mtime_ns
    (dest / name).unlink()
    assert (
        upload(
            root,
            local,
            binding,
            snapshot,
            receipt,
            progress=lambda *args: pytest.fail("not incremental"),
        )
        == receipt
    )
    assert not (dest / name).exists()
    upload(root, local, binding, snapshot, receipt, full=True)
    assert (dest / name).read_text() == "first"
    assert index.stat().st_mtime_ns == stamp
    assert index.read_text(encoding="utf-8").count("Projects/demo/START_HERE.md") == 1
    newer = {name: put(local, name, "second")}
    saved = upload(root, local, binding, newer, receipt)
    assert saved == {**snapshot, **newer}
    assert (dest / "START_HERE.md").is_file()
    assert (dest / name).read_text() == "second"


def test_account_switch_and_foreign_edits(roots):
    root, local = roots
    binding = drive.bind(root)
    base = root / "AgentHandoff"
    dest = base / "Projects/demo"
    name = "HANDOFF.md"
    files = {name: put(local, name, "reviewed")}
    receipt = upload(root, local, binding, files)
    put(dest, name, "other editor")
    with pytest.raises(drive.DriveError, match="conflict"):
        upload(root, local, binding, files, receipt, full=True)
    newer = {name: put(local, name, "new version")}
    with pytest.raises(drive.DriveError, match="conflict"):
        upload(root, local, binding, newer, receipt)
    assert (dest / name).read_text() == "other editor"

    def switch(*_):
        (base / "DRIVE_TARGET.json").write_text("{}")

    with pytest.raises(drive.DriveError, match="mismatch"):
        upload(root, local, binding, newer, receipt, progress=switch)
    assert (dest / name).read_text() == "other editor"


def test_multilingual_index_uses_the_approved_heading(roots):
    root, local = roots
    binding = drive.bind(root)
    heading = "# プロジェクトメモリ · \x60研究ノート\x60\n\nApproved"
    files = {"START_HERE.md": put(local, "START_HERE.md", heading)}
    receipt = upload(root, local, binding, files)
    upload(root, local, binding, files, receipt)
    index = (root / "AgentHandoff/PROJECT_INDEX.md").read_text(encoding="utf-8")
    assert index.count("研究ノート") == 1
    assert index.count("Projects/demo/START_HERE.md") == 1


def test_review_hash_and_unmanaged_directory(roots):
    root, local = roots
    binding = drive.bind(root)
    name = "Reports/report.md"
    files = {name: put(local, name, "reviewed")}
    put(local, name, "unreviewed")
    with pytest.raises(drive.DriveError, match="changed"):
        upload(root, local, binding, files)
    dest = root / "AgentHandoff/Projects"
    assert not list(dest.rglob("*.md"))
    (dest / "foreign").mkdir()
    with pytest.raises(drive.DriveError, match="mismatch"):
        upload(root, local, binding, files, slug="foreign")
    assert not list((dest / "foreign").iterdir())


@pytest.mark.parametrize(
    "name",
    [
        "../a.md",
        "dir/../a.md",
        "X:/a.md",
        "NUL.md",
        "/tmp/a.md",
        "dir\\escape.md",
        "a//b.md",
        ".private.json",
        "file.md:stream.md",
        "audio.wav",
        "a./file.md",
        "PROJECT_TARGET.json",
        "cache/CON .md",
        "other\u202e.md",
    ],
)
def test_unsafe_manifest(roots, name):
    root, local = roots
    binding = drive.bind(root)
    with pytest.raises(drive.DriveError, match="unsafe"):
        upload(root, local, binding, {name: digest(b"test")})
    assert not list((root / "AgentHandoff/Projects").iterdir())


def test_slug_collision_and_recursive_sync(roots):
    root, local = roots
    binding = drive.bind(root)
    with pytest.raises(drive.DriveError, match="unsafe"):
        upload(root, local, binding, {}, slug="../outside")
    with pytest.raises(drive.DriveError, match="unsafe"):
        upload(root, local, binding, {"a.md": digest(b"x"), "A.MD": digest(b"y")})
    with pytest.raises(drive.DriveError, match="unsafe"):
        upload(root, root / "AgentHandoff", binding, {})


@pytest.mark.parametrize(("links", "attrs"), [(2, 0), (1, 1024)])
def test_redirected_source(roots, monkeypatch, links, attrs):
    root, local = roots
    binding = drive.bind(root)
    name = "alias.md"
    original = put(local, name, "sensitive")
    lstat = Path.lstat

    def redirected(path):
        info = lstat(path)
        if path == local / name:
            return SimpleNamespace(st_nlink=links, st_file_attributes=attrs, st_mode=info.st_mode)
        return info

    monkeypatch.setattr(Path, "lstat", redirected)
    with pytest.raises(drive.DriveError, match="unsafe"):
        upload(root, local, binding, {name: original})
    assert not list((root / "AgentHandoff/Projects").rglob("*.md"))


def test_unchanged_files_do_not_require_payload_reads(roots, monkeypatch):
    root, local = roots
    binding = drive.bind(root)
    files = {f"Daily/{i}.md": put(local, f"Daily/{i}.md", f"entry {i}") for i in range(3)}
    receipt = upload(root, local, binding, files)
    old_open = Path.open

    def tracked_open(path, *args, **kwargs):
        if path.parent.name == "Daily":
            pytest.fail("unchanged file was opened")
        return old_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", tracked_open)
    assert upload(root, local, binding, files, receipt) == receipt


def test_atomic_write_failure(roots, monkeypatch):
    root, local = roots
    binding = drive.bind(root)
    name = "START_HERE.md"
    old = {name: put(local, name, "old")}
    upload(root, local, binding, old)
    new = {name: put(local, name, "new")}

    def fail(*_):
        raise OSError("offline")

    monkeypatch.setattr(drive.os, "replace", fail)
    with pytest.raises(OSError, match="offline"):
        upload(root, local, binding, new, old)
    dest = root / "AgentHandoff/Projects/demo"
    assert (dest / name).read_text() == "old"
    assert not list(dest.rglob(".ah-*"))
