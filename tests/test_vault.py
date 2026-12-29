import hashlib
import json
import os
import sqlite3
from types import SimpleNamespace

import pytest
import zstandard as zstd

from agenthandoff import vault
from agenthandoff.store import Blocked
from agenthandoff.vault import Vault

SID = "12345678-1234-1234-abcd-1234567890ab"
FILENAME = f"rollout-2025-01-02T03-04-05-{SID}.jsonl"
META = json.dumps({"type": "session_meta", "payload": {"id": SID}}).encode() + b"\n"
EVENT = b'{"type":"event_msg","payload":{"text":"local original message"}}\r\n'
RAW = META + EVENT


@pytest.fixture
def local(tmp_path):
    home = tmp_path / "codex"
    source = home / "sessions" / "2025" / "01" / "02" / FILENAME
    source.parent.mkdir(parents=True)
    source.write_bytes(RAW)
    return Vault(tmp_path / "local-vault", home), source


def test_vault_history_preserves_originals_and_reverts(local):
    archive, source = local
    assert archive.entries() == []
    assert archive.stats() == {"versions": 0, "objects": 0, "bytes": 0}
    assert not archive.root.exists()
    first = archive.save(source)
    assert source.read_bytes() == RAW
    assert first.session_id == SID
    assert first.size == len(RAW)
    assert first.digest == hashlib.sha256(RAW).hexdigest()
    assert archive.verify(first.key)
    assert archive.save(source) == first
    assert b"local original message" not in archive.db.read_bytes()
    source.write_bytes(RAW + EVENT)
    second = archive.save(source)
    source.write_bytes(RAW)
    third = archive.save(source)
    assert first.key != third.key and first.digest == third.digest
    assert archive.entries() == [third, second, first]
    assert archive.stats() == {
        "versions": 3,
        "objects": 2,
        "bytes": first.stored + second.stored,
    }
    source.unlink()
    restored = archive.restore(first.key)
    again = archive.restore(first.key)
    assert restored != again and restored.name == FILENAME
    assert restored.is_relative_to(archive.root / "restore")
    assert restored.read_bytes() == again.read_bytes() == RAW
    assert archive.restore(second.key).read_bytes() == RAW + EVENT
    assert not source.exists()


def test_vault_reuses_concatenated_zstd_and_deduplicates_by_plaintext(local):
    archive, source = local
    old = archive.home / "archived_sessions" / (FILENAME + ".zst")
    old.parent.mkdir()
    packed = zstd.compress(META) + zstd.compress(EVENT)
    old.write_bytes(packed)
    entry = archive.save(old)
    assert (archive.objects / (entry.digest + ".zst")).read_bytes() == packed
    assert archive.save(source) == entry
    assert archive.stats()["objects"] == 1
    restored = archive.restore(entry.key)
    assert restored.name == FILENAME and restored.read_bytes() == RAW


@pytest.mark.parametrize(
    "wrong",
    [
        b"",
        EVENT,
        b"{",
        META + b"[]",
        RAW + b"\xff",
        RAW + b'{"type":"event_msg","n":NaN}',
        META.replace(SID.encode(), b"oops"),
        zstd.compress(RAW)[:-1],
        zstd.compress(RAW) + zstd.compress(EVENT)[:-1],
    ],
)
def test_vault_fail_closed_invalid_input(local, wrong):
    archive, source = local
    if wrong.startswith(zstd.FRAME_HEADER):
        source = source.with_suffix(".jsonl.zst")
    source.write_bytes(wrong)
    with pytest.raises(Blocked):
        archive.save(source)
    assert archive.entries() == []
    assert not list(archive.root.rglob("*.part"))
    assert source.read_bytes() == wrong


def test_vault_rejects_non_session_and_linked_paths(local, tmp_path):
    archive, source = local
    with pytest.raises(Blocked):
        Vault(archive.home / "sessions" / "vault", archive.home)
    for bad in (
        tmp_path / FILENAME,
        archive.home / FILENAME,
        source.with_name("auth.json"),
        source.parent / ".." / "02" / FILENAME,
    ):
        bad.write_bytes(RAW)
        with pytest.raises(Blocked):
            archive.save(bad)
    os.link(source, tmp_path / "duplicate")
    with pytest.raises(Blocked):
        archive.save(source)
    assert not archive.root.exists()


def test_vault_tamper_and_traversal_block_restore(local):
    archive, source = local
    entry = archive.save(source)
    obj = archive.objects / (entry.digest + ".zst")
    obj.write_bytes(b"!" * entry.stored)
    with pytest.raises(Blocked):
        archive.verify(entry.key)
    with pytest.raises(Blocked):
        archive.restore(entry.key)
    with pytest.raises(Blocked):
        archive.save(source)
    assert obj.read_bytes() == b"!" * entry.stored
    assert not list(archive.root.rglob("*.part"))
    assert not list(archive.root.rglob("*.jsonl"))
    with sqlite3.connect(archive.db) as db:
        db.execute("UPDATE versions SET filename='../elsewhere.jsonl'")
    db.close()
    with pytest.raises(Blocked):
        archive.restore(entry.key)
    assert not (archive.root / "elsewhere.jsonl").exists()


def test_vault_space_and_interruption(local, monkeypatch):
    archive, source = local
    with monkeypatch.context() as patch:
        patch.setattr(vault.shutil, "disk_usage", lambda folder: SimpleNamespace(free=0))
        with pytest.raises(Blocked, match="space"):
            archive.save(source)
    assert archive.entries() == []
    original = vault._inspect

    def interrupted(*args, **kwargs):
        result = original(*args, **kwargs)
        source.write_bytes(RAW + EVENT)
        return result

    monkeypatch.setattr(vault, "_inspect", interrupted)
    with pytest.raises(Blocked, match="changed"):
        archive.save(source)
    assert archive.entries() == []
    assert not list(archive.root.rglob("*.part"))


def test_vault_incremental_hints_survive_restart(local):
    archive, source = local
    assert not archive.current(source)
    entry = archive.save(source)
    reopened = Vault(archive.root, archive.home)
    assert reopened.current(source)
    source.write_bytes(RAW + EVENT)
    assert not reopened.current(source)
    assert archive.verify(entry.key)
    new = reopened.save(source)
    assert archive.current(source)
    (archive.objects / (new.digest + ".zst")).unlink()
    assert not archive.current(source)


@pytest.mark.parametrize("compressed", [False, True])
def test_vault_authorized_workspace_checked_before_capture(local, tmp_path, compressed):
    archive, source = local
    workspace = str(tmp_path / "Demo")
    record = {"type": "session_meta", "payload": {"id": SID, "cwd": workspace}}
    data = json.dumps(record).encode() + b"\n" + EVENT
    if compressed:
        source = source.with_suffix(".jsonl.zst")
        source.write_bytes(zstd.compress(data))
    else:
        source.write_bytes(data)
    blocked = Vault(archive.root, archive.home, allowed_cwd=workspace + "-other")
    with pytest.raises(Blocked, match="unsafe"):
        blocked.save(source)
    assert not archive.root.exists()
    allowed = Vault(archive.root, archive.home, allowed_cwd=workspace)
    entry = allowed.save(source)
    assert allowed.current(source)
    assert not blocked.current(source)
    assert allowed.restore(entry.key).read_bytes() == data


def test_vault_crash_between_object_and_index_allows_retry(local, monkeypatch):
    archive, source = local
    first = archive.save(source)
    source.write_bytes(RAW + EVENT)

    def simulate_crash(*_):
        raise OSError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(archive, "_receipt", simulate_crash)
        with pytest.raises(OSError):
            archive.save(source)
    assert archive.entries() == [first]
    assert archive.verify(first.key)
    assert not archive.current(source)
    assert not list(archive.root.rglob("*.part"))
    second = archive.save(source)
    assert archive.entries() == [second, first]
    assert len(list(archive.objects.glob("*.zst"))) == 2
    assert archive.restore(second.key).read_bytes() == RAW + EVENT


def test_vault_refuses_links_on_recovery(local, tmp_path):
    archive, source = local
    entry = archive.save(source)
    obj = archive.objects / (entry.digest + ".zst")
    os.link(obj, tmp_path / "outside")
    assert not archive.current(source)
    with pytest.raises(Blocked, match="unsafe"):
        archive.restore(entry.key)
    assert not list(archive.root.rglob("*.part"))
