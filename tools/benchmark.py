"""Repeatable local workload. Does not access the user's agent folders or Drive."""

import ctypes
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from agenthandoff import engine, store


def peak():
    if sys.platform != "win32":
        import resource

        return round(
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            / (1024**2 if sys.platform == "darwin" else 1024),
            1,
        )
    fields = (ctypes.c_uint64 * 12)()
    fields[0] = ctypes.sizeof(fields)
    ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.c_void_p(-1), ctypes.byref(fields), ctypes.sizeof(fields)
    )
    return round(fields[1] / 1024**2, 1)


def fixture(base, count=120):
    repo = base / "Atlas"
    repo.mkdir()
    logs = base / "codex" / "sessions"
    logs.mkdir(parents=True)
    for i in range(count):
        path = logs / f"rollout-{i}.jsonl"
        with path.open("w", encoding="utf8") as f:
            f.write(
                json.dumps(dict(type="session_meta", payload=dict(id=f"sample-{i}", cwd=str(repo))))
                + "\n"
            )
            for n in range(20):
                f.write(
                    json.dumps(
                        dict(
                            timestamp=f"2026-01-01T00:00:{n:02d}Z",
                            type="event_msg",
                            payload=dict(
                                type="user_message" if n % 2 == 0 else "agent_message",
                                message=f"Test plan {i}.{n} for the navigation demo. Check keyboard focus and scrolling.",
                            ),
                        )
                    )
                    + "\n"
                )
    return repo, path


def main():
    with tempfile.TemporaryDirectory() as d:
        base = Path(d).resolve()
        repo, path = fixture(base)
        with (
            patch.object(store, "home", return_value=base / "app"),
            patch.object(engine, "home", return_value=base / "app"),
            patch.dict(
                os.environ, CODEX_HOME=str(base / "codex"), CLAUDE_CONFIG_DIR=str(base / "claude")
            ),
        ):
            p = store.new_project(repo, "Atlas")
            for mode in ["first", "idle", "append", "idle", "idle"]:
                if mode == "append":
                    with path.open("a", encoding="utf8") as f:
                        f.write(
                            json.dumps(
                                dict(
                                    timestamp="2026-01-01T00:01:00Z",
                                    type="event_msg",
                                    payload=dict(
                                        type="user_message",
                                        message="TODO: Check the desktop layout.",
                                    ),
                                )
                            )
                            + "\n"
                        )
                t = time.process_time()
                s = engine.synchronize(p, "en")
                print(mode, s["seconds"], round(time.process_time() - t, 3), peak(), s["stats"])
                assert s["counts"]["Codex"] == 120
                if mode == "idle":
                    assert not s["stats"].get("written")
                if mode == "append":
                    assert s["stats"]["added"] == 1


if __name__ == "__main__":
    main()
