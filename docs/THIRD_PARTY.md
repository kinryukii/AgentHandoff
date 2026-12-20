# Binary distribution notices

AgentHandoff's application code uses the MIT license in LICENSE. The Windows packages include other projects under their own licenses. The source repository keeps notices in docs/licenses, and the package keeps them in licenses next to the application.

* [Python](https://www.python.org/downloads/source/) and standard library. See Python.txt for the PSF license and additional notices.
* [Qt](https://download.qt.io/archive/qt/), [Qt for Python](https://download.qt.io/official_releases/QtForPython/) and Shiboken. Copyright The Qt Company Ltd and contributors. This build uses the LGPLv3 option for the dynamically loaded Qt components. See LGPL-3.0-only.txt and GPL-3.0-only.txt. These libraries may be replaced with compatible modified versions. You may reverse engineer the application to debug modifications to the libraries. Rebuild using the source package versions in the release and tools/build.ps1. The application does not sign or lock its DLLs. [Qt notices](https://doc.qt.io/qt-6/licenses-used-in-qt.html) and [Qt for Python notices](https://doc.qt.io/qtforpython-6/licenses.html).
* [python-zstandard](https://github.com/indygreg/python-zstandard) and [Zstandard](https://github.com/facebook/zstd). See zstandard.txt and libzstd.txt.
* [PyInstaller](https://github.com/pyinstaller/pyinstaller) bootloader. See pyinstaller.txt for the distribution exception.

Release archives use a directory layout. Keep the executable, libraries and licenses together. For exact upstream sources, select the version reported by the installed package or in the release workflow's dependency log.
