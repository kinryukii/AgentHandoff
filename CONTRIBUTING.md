# Contributing

Use Python 3.11 or newer and an isolated environment. Install with `python -m pip install -e ".[dev]"`. Run `python -B -m pytest -q` before submitting changes. On a headless runner set QT_QPA_PLATFORM to offscreen. Native fonts are needed for screenshots.

Use synthetic fixtures and temporary directories. Never contribute real agent transcripts, workspace paths, credentials, project snapshots or build output. Keep the preview and publication operations separate. New agents must prove project membership before extracting public text, reject invisible messages and cover incomplete writes and unrelated conversations.

Keep the keys in all three locale files in sync. To reproduce the screenshots, use a Windows environment with English, Chinese and Japanese fonts and run `python tools/screenshots.py` after installation. Use `python tools/benchmark.py` to exercise indexing, append handling and idle runs. The benchmark isolates all session roots.

For the Windows portable package run `./tools/build.ps1 -PortableOnly` in PowerShell with the environment active. For an installer provide `-InnoCompiler` and the path to ISCC.exe. No signing certificate is included. Inspect the ZIP and verify SHA256SUMS before distribution.

The core design draws on the idea of a unified local timeline in [CASS](https://github.com/Dicklesworthstone/coding_agent_session_search) and portable Markdown in [handoff](https://github.com/TStansel/handoff). AgentHandoff lets the user inspect the export and start the next agent independently.
