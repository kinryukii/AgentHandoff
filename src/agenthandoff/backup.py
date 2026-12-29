"""Version only the last reviewed, delivered and still materialized project snapshot."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import drive_check, engine, find_memory, store, versions


@dataclass(frozen=True)
class Proposal:
    slug: str
    snapshot: str
    binding: str
    digest: str
    parent: str | None
    count: int
    size: int


def history(project, account):
    store.location(project)  # validate the persistent slug without requiring live sources
    return versions.Versions(account, project["slug"], project_memory=True)


def _payload(project, lang, account, notify):
    store.validate(project)
    last = project.get("last", {})
    binding = account["binding"]
    if (
        not last.get("snapshot")
        or project.get("sent") != [binding, last["snapshot"]]
        or engine.fingerprint(project, lang) != last.get("options")
    ):
        raise store.Blocked("resync")
    files, receipts = drive_check._snapshot(project, binding)
    if len(files) != last.get("files") or any(receipts.get(k) != v for k, v in files.items()):
        raise store.Blocked("resync")
    if len(files) > 20000:
        raise store.Blocked("oversize")
    local = store.location(project) / "memory"
    contents = {}
    size = 0
    for i, (name, digest) in enumerate(sorted(files.items()), 1):
        notify(i, len(files), "")
        path = store.target(local, name)
        text = find_memory._read(path, digest)
        contents[name] = text.encode("utf8")
        size += len(contents[name])
        if size > 1024**3:
            raise store.Blocked("oversize")
    versions.validate(contents, project_memory=True)
    return contents


def _proposal(project, account, files, parent):
    import json

    identifier = store.digest(
        json.dumps({k: store.digest(v) for k, v in files.items()}, sort_keys=True).encode()
    )
    return Proposal(
        project["slug"],
        project["last"]["snapshot"],
        account["binding"],
        identifier,
        parent,
        len(files),
        sum(map(len, files.values())),
    )


def preview(project, lang, account, notify):
    contents = _payload(project, lang, account, notify)
    existing = history(project, account).list()
    return _proposal(project, account, contents, existing[0].key if existing else None)


def publish(project, lang, account, proposal, notify):
    files = _payload(project, lang, account, notify)
    if proposal != _proposal(project, account, files, proposal.parent):
        raise store.Blocked("changed")
    remote = history(project, account)
    return remote.publish(files, notify, expected_head=proposal.parent)


def restore(project, account, key, folder: Path, notify):
    if any(
        folder.is_relative_to(place) or place.is_relative_to(folder)
        for place in [Path(project["path"]), store.home() / "projects", Path(account["root"])]
    ):
        raise store.Blocked("unsafe")
    return history(project, account).restore(key, folder, notify)
