"""Only synthetic Codex homes and temporary Windows files participate."""

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import replace

import pytest

from agenthandoff import inventory, store
from agenthandoff import maintenance as mt
from agenthandoff import management as mg

ID = "c0dec000-1111-4222-b333-123456789abc"


def quiet(*args):
    pass


@pytest.fixture
def demo(tmp_path, monkeypatch):
    home = tmp_path / "codex"
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(mg, "codex_home", lambda: home)
    monkeypatch.setattr(mg, "archive_root", lambda: tmp_path / "archive")
    monkeypatch.setattr(store, "home", lambda: tmp_path / "ui")
    monkeypatch.setattr(inventory, "runtime_roots", lambda: ())
    folder = home / "sessions/2025/07/26"
    folder.mkdir(parents=True)
    f = folder / f"rollout-2025-07-26T10-05-01-{ID}.jsonl"
    payload = json.dumps(
        {"type": "session_meta", "payload": {"id": ID, "cwd": str(work), "source": "cli"}}
    )
    raw = (payload + "\n" + ('{"type":"event_msg","payload":{"value":"demo"}}\n' * 7000)).encode()
    f.write_bytes(raw)
    past = time.time() - 40 * 86400
    os.utime(f, (past, past))
    db = sqlite3.connect(home / "state_5.sqlite")
    db.execute("create table threads(id,source,cwd)")
    db.execute("insert into threads values(?,?,?)", (ID, "cli", str(work)))
    db.commit()
    db.close()
    config = {"projects": [], "drive": {}}
    return f, config, raw


def archived(demo):
    f, config, _ = demo
    v = mg.vault(config, str(f.parents[5] / "work"))
    entry = v.save(f)
    seen = mg.inspect(config, quiet)
    assert seen.current == {ID}
    return v, entry, seen


def test_decisions_are_metadata_only(demo, monkeypatch):
    f, cfg, _ = demo
    view = mg.inspect(cfg, quiet)
    assert mt.plan(cfg, view, quiet)[0].reason == "unverified"
    v, entry, view = archived(demo)
    monkeypatch.setattr(mt, "_ntfs", lambda p: True)
    monkeypatch.setattr(mt, "_prove", lambda *a: pytest.fail("read archive during plan"))
    original = type(f).open

    def no_raw(path, *a, **kw):
        assert path != f and path.suffix != ".zst"
        return original(path, *a, **kw)

    monkeypatch.setattr(type(f), "open", no_raw)
    item = mt.plan(cfg, view, quiet)[0]
    assert item.eligible and item.reason == "ready" and item.version == entry.key
    assert item.estimate > 0 and item.bytes == view.report.sessions[0].physical
    assert not (v.root / "maintenance").exists()
    s = item.session
    for reason, attrs in [
        ("protected", dict(protected=True)),
        ("protected", dict(branch=True)),
        ("protected", dict(kind="agent")),
        ("recent", dict(mtime=time.time() - 2 * 86400)),
        ("small", dict(size=100)),
        ("compressed", dict(compressed=True)),
    ]:
        view.report.sessions = [replace(s, **attrs)]
        candidate = mt.plan(cfg, view, quiet)[0]
        assert candidate.reason == reason and not candidate.eligible
    view.report.sessions = [s]
    view.report.errors = 1
    assert not mt.plan(cfg, view, quiet)[0].eligible
    view.report.errors = 0
    monkeypatch.setattr(mt, "_ntfs", lambda p: False)
    assert mt.plan(cfg, view, quiet)[0].reason == "unsupported"


@pytest.fixture
def simulation(demo, monkeypatch):
    f, cfg, raw = demo
    v, entry, view = archived(demo)
    monkeypatch.setattr(mt, "_ntfs", lambda p: True)
    item = mt.plan(cfg, view, quiet)[0]
    assert item.eligible
    toggles = []

    @contextmanager
    def opening(path):
        with path.open("rb") as stream:
            yield stream, stream

    def mode(handle):
        return (3000, 2) if toggles and toggles[-1] else (len(raw), 0)

    monkeypatch.setattr(mt, "_exclusive", opening)
    monkeypatch.setattr(mt, "_state", mode)
    monkeypatch.setattr(mt, "_toggle", lambda handle, enable: toggles.append(enable))
    return item, toggles, v, entry


def test_refuses_drift_and_forged_version(demo, simulation):
    f, cfg, raw = demo
    item, toggles, _, _ = simulation
    assert mt.apply(cfg, [replace(item, version="bad")], quiet).skipped == 1
    assert mt.apply(cfg, [item], quiet, undo=True).skipped == 1
    f.write_bytes(raw + b"{}\n")
    assert mt.apply(cfg, [item], quiet).skipped == 1
    assert not toggles


def test_digest_blocks_equal_length_modification(demo, simulation):
    f, cfg, raw = demo
    item, toggles, _, _ = simulation
    mtime = f.stat().st_mtime_ns
    f.write_bytes(raw.replace(b'"demo"', b'"edit"'))
    os.utime(f, ns=(mtime, mtime))
    result = mt.apply(cfg, [item], quiet)
    assert not result.changed and not toggles


def test_requires_a_byte_exact_restore(demo, simulation, monkeypatch):
    _, cfg, _ = demo
    item, toggles, v, entry = simulation
    monkeypatch.setattr(type(v), "_check", lambda self, e, out: out.write(b"wrong"))
    assert mt.apply(cfg, [item], quiet).failed == 1
    assert not toggles
    assert sorted(p.name for p in v.root.iterdir()) == ["objects", "vault.sqlite"]


def test_interrupt_does_not_touch_source(demo, simulation):
    _, cfg, _ = demo
    item, toggles, _, _ = simulation

    def cancel(*a):
        raise InterruptedError()

    with pytest.raises(InterruptedError):
        mt.apply(cfg, [item], cancel)
    assert not toggles


def test_unprofitable_or_failed_change_reverted(demo, simulation, monkeypatch):
    f, cfg, raw = demo
    item, toggles, _, _ = simulation
    with monkeypatch.context() as m:
        m.setattr(mt, "_state", lambda _: (len(raw), 2 if toggles and toggles[-1] else 0))
        assert mt.apply(cfg, [item], quiet).skipped == 1
        assert toggles == [True, False]

    def fail(*a):
        raise OSError()

    monkeypatch.setattr(store, "atomic", fail)
    assert mt.apply(cfg, [item], quiet).failed == 1
    assert toggles == [True, False, True, False]
    assert f.read_bytes() == raw


def test_duplicate_selection_is_applied_once(demo, simulation):
    _, cfg, raw = demo
    item, toggles, v, entry = simulation
    assert mt.apply(cfg, [item, item], quiet) == mt.Result(1, 1, 0, len(raw) - 3000)
    assert toggles == [True]
    assert mt._receipt(v, entry.key).read_bytes() == entry.key.encode()


@pytest.mark.skipif(os.name != "nt", reason="Windows NTFS only")
def test_real_ntfs_roundtrip_and_locked_source(demo):
    f, cfg, raw = demo
    if not mt._ntfs(f) or f.stat().st_file_attributes & mt._COMPRESSED:
        pytest.skip("requires initially uncompressed NTFS temp folder")
    v, entry, view = archived(demo)
    before = f.stat()
    old_index = v.db.read_bytes()
    item = mt.plan(cfg, view, quiet)[0]
    assert item.eligible
    with f.open("rb"):
        blocked = mt.apply(cfg, [item], quiet)
    assert blocked.failed == 1 and not blocked.changed
    assert not f.stat().st_file_attributes & mt._COMPRESSED
    done = mt.apply(cfg, [item], quiet)
    assert done.changed == 1 and done.released > 0
    assert f.stat().st_file_attributes & mt._COMPRESSED
    assert f.read_bytes() == raw and v.current(f)
    undo = mt.plan(cfg, mg.inspect(cfg, quiet), quiet)[0]
    assert undo.reason == "undo" and not undo.eligible
    reversed_result = mt.apply(cfg, [undo], quiet, undo=True)
    assert not list(mt.automatic(cfg, mt.plan(cfg, mg.inspect(cfg, quiet), quiet)))
    assert reversed_result.changed == 1 and reversed_result.released == -done.released
    assert not f.stat().st_file_attributes & mt._COMPRESSED
    assert f.read_bytes() == raw and f.stat().st_mtime_ns == before.st_mtime_ns
    assert v.current(f) and v.verify(entry.key)
    assert v.db.read_bytes() == old_index


def test_unknown_maintenance_receipt_is_never_replaced(demo, simulation):
    _, cfg, _ = demo
    item, toggles, v, entry = simulation
    mark = mt._receipt(v, entry.key)
    mark.parent.mkdir()
    mark.write_bytes(b"unrecognized marker")
    assert mt.apply(cfg, [item], quiet).skipped == 1
    assert not toggles and mark.read_bytes() == b"unrecognized marker"


def test_postcompression_failure_resets_original_mode(demo, simulation, monkeypatch):
    f, cfg, raw = demo
    item, toggles, v, entry = simulation
    original = mt._check_source

    def fail_once(*args):
        original(*args)
        if toggles == [True]:
            raise store.Blocked("changed")

    monkeypatch.setattr(mt, "_check_source", fail_once)
    assert mt.apply(cfg, [item], quiet).failed == 1
    assert toggles == [True, False] and f.read_bytes() == raw
    assert not mt._receipt(v, entry.key).exists()
