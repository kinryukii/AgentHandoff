"""Generate repository artwork from the actual widgets with a synthetic, offline profile."""

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

from agenthandoff.app import LANGS, Window, configure_platform
from agenthandoff.design import logo
from agenthandoff.engine import fingerprint


def make_icon():
    icons = []
    header = bytearray(struct.pack("<HHH", 0, 1, 6))
    offset = 6 + 6 * 16
    for size in (16, 24, 32, 48, 64, 256):
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        assert logo(size).save(buf, "PNG")
        data = bytes(buf.data())
        header.extend(
            struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        )
        icons.append(data)
        offset += len(data)
    Path("assets").mkdir(exist_ok=True)
    Path("assets/app.ico").write_bytes(header + b"".join(icons))


def example(lang, dark=False):
    p = dict(
        name="Atlas Studio",
        path="example",
        slug="project-0000000000000000",
        imports=[],
        reports=[],
        note="",
        git=True,
        progress=True,
        agents=["Codex", "Claude Code", "Import"],
    )
    p["last"] = dict(
        counts={"Codex": 24, "Claude Code": 16, "Import": 2},
        files=87,
        size=2550021,
        stats={"added": 12, "written": 7, "skipped": 2},
        seconds=0.37,
        time="2026-03-18T14:32:18",
        snapshot="demo",
        options=fingerprint(p, lang),
    )
    return dict(
        lang=lang, projects=[p], index=0, dark=dark, drive={"root": "demo", "binding": "demo"}
    )


if __name__ == "__main__":
    configure_platform()
    app = QApplication([])
    if not QFontDatabase.families():
        raise SystemExit("This platform plugin has no fonts. Select the native platform.")
    app.setStyle("Fusion")
    make_icon()
    folder = Path("docs/screenshots")
    folder.mkdir(parents=True, exist_ok=True)
    for lang in LANGS:
        for dark in (False, True):
            w = Window(example(lang, dark))
            w.setAttribute(Qt.WA_DontShowOnScreen)
            w.show()
            app.processEvents()
            assert w.grab().save(str(folder / f"home-{lang}{'-dark' if dark else ''}.png"))
            print(lang, dark, w.size(), w.minimumSizeHint())
            w.close()
    w = Window(dict(lang="en", projects=[], index=0, drive={}))
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.show()
    app.processEvents()
    w.grab().save(str(folder / "welcome.png"))
