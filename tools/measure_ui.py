"""Launch synthetic profiles with no data files. Report elapsed time, peak RSS and idle CPU."""

import ctypes
import sys
import time

started = time.perf_counter()
from benchmark import peak
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication
from screenshots import example

from agenthandoff.app import Window, configure_platform

configure_platform()
app = QApplication([])
app.setStyle("Fusion")
w = Window(example("en"))
w.setAttribute(Qt.WA_DontShowOnScreen)
w.show()
app.processEvents()
print("startup seconds", round(time.perf_counter() - started, 3), "peak MiB", peak())
t = time.process_time()
wall = time.perf_counter()
QTimer.singleShot(3000, app.quit)
app.exec()
print(
    "idle CPU as % of one core",
    round(100 * (time.process_time() - t) / (time.perf_counter() - wall), 2),
)
if sys.platform == "win32":
    fields = (ctypes.c_uint64 * 10)()
    fields[0] = ctypes.sizeof(fields)
    assert ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.c_void_p(-1), ctypes.byref(fields), ctypes.sizeof(fields)
    )
    print(
        "working set MiB",
        round(fields[2] / 1024**2, 1),
        "private commit MiB",
        round(fields[9] / 1024**2, 1),
    )
