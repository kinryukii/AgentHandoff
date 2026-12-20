# 0.1.0 preview validation

These are single-machine development measurements on Windows 11 x64 with Python 3.12 and Qt 6.12.1. They describe the synthetic workloads below. Actual repositories, antivirus software, fonts, disk latency and provider formats vary.

## Five passes

1. **Indexing.** The first benchmark recalculated every output size from disk even when the source metadata was unchanged. Storing the UTF-8 byte count with the output hash reduced the median of three idle checks from 437 ms to 54 ms in the same sandbox. Adding one event refreshed eight related files.
2. **Memory.** The importer walks candidates lazily, caps line and event sizes, and only materializes changed sessions. SQLite stores compressed, recoverable output with a bounded page cache. The native benchmark for 120 sessions and 2,400 messages peaked at about 31 MiB. A standalone test with 500 sessions and 20,000 messages exercised pagination and cached rendering.
3. **Interface.** All three languages were rendered with the Windows desktop backend in both light and dark themes. The selector arrows, high-DPI brand icon, escaped ampersands and translated buttons were checked. Dialog tests exercise the real worker and a synthetic project.
4. **Safety.** Tests cover an unrelated project, redirects, hard links, hidden messages, multiline credentials, file tampering after preview, a missing Drive project folder, interrupted writes, conflicting edits and a report changing to sensitive content. New selection rules affect the current manifest. Previous files can remain on disk and in Drive.
5. **Windows runtime and distribution.** With the same hidden synthetic window the measured working set fell from 151.5 MiB to 84.7 MiB using Qt's FreeType backend. Private commit at the final sample was 47.7 MiB. Startup to a laid-out hidden window took 1.34 seconds. A three-second idle sample recorded no measurable CPU time. This is a source launch, not a guarantee about installer or cold-start latency. Explicit QT_QPA_PLATFORM settings take precedence.

## Reproduction

Install the development dependencies as shown in CONTRIBUTING.md. Run the following commands from the checkout.

    python tools/benchmark.py
    python tools/measure_ui.py
    python -B -m pytest -q

The benchmark measures time in seconds, CPU seconds, peak process working set in MiB and event counters. Run the UI measurement on Windows with a working desktop. The examples and screenshots contain only synthetic project information. Drive delivery tests use disposable local directories. The client does not establish remote upload completion.
