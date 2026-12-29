# Changelog

[English guide](README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [Roadmap](ROADMAP.md)

Dates below refer to source commits. Windows packages are listed separately on [GitHub Releases](https://github.com/kinryukii/AgentHandoff/releases).

## Unreleased

### Documentation

- Rewrote the English, Simplified Chinese and Japanese guides around a first handoff, finding a past decision, checking Drive delivery and recovering records.
- Clarified which features require the source build and how a filtered project backup differs from a raw local archive.
- Added a [roadmap](ROADMAP.md) for automatic recognition and management. **Planned. Development has not started.** This documentation update changes no application behavior.

## 0.3.0

[Source commit · 2026-12-29](https://github.com/kinryukii/AgentHandoff/commit/af28018686eb92a4c0f3b8314536ac30e1446b45)

### Evidence

- Search generated project memory by text, session ID, date and category. Recheck the source before viewing nearby lines and following related references.
- Use categories as leads when investigating decisions, failed attempts and open work. Confirm conclusions in the linked conversation.

### Versioned project backups

- Save reviewed project memory after sending it to the bound Drive desktop folder. Each version includes generated conversation pages and reuses unchanged Zstandard-compressed objects.
- Stop on stale previews, conflicts or missing content. Verify saved versions and restore a copy to a separate local folder.
- Keep unfiltered local archives out of delivery. Desktop verification covers local files only. Google Drive reports server upload status.

### Windows storage maintenance

- Show protected files and estimated savings. Test recovery and recheck each original before reversible NTFS compression of eligible main JSONL sessions idle for at least 30 days.
- Add opt-in hourly checks and separately authorized automatic compression at 9.5 GB while the app is running. Skip manually reversed versions. Maintenance never deletes files, uploads data or creates raw archives.

## 0.2.0

[Source commit · 2026-12-29](https://github.com/kinryukii/AgentHandoff/commit/f48d2a5abc6caf342b9521b6be9773b950b81486)

- Add a three-language storage dashboard with a metadata-only Codex inventory, daily samples and capacity warnings.
- Support explicit, local-only versioned session backups, Zstandard reuse, content deduplication, verification and isolated recovery.
- Search generated project Markdown with file and line references, and check Drive desktop copies against receipts without publishing.
- Keep project synchronization, history, bindings and privacy filters separate from local originals.

## 0.1.0 Beta

[Windows preview · 2026-12-20](https://github.com/kinryukii/AgentHandoff/releases/tag/v0.1.0)

- Add a Windows desktop interface in English, Simplified Chinese and Japanese with light and dark themes.
- Index local Codex and Claude Code sessions per project. Import selected conversation exports and Markdown reports.
- Create source-linked Markdown notes, a handoff and an editable clipboard prompt.
- Preview and deliver selected project snapshots to a bound Google Drive desktop folder.
- Include regression tests for incremental processing, source isolation and interruption recovery.

This preview uses labeled excerpts and user notes. It makes no model calls. Native readers for DeepSeek and Antigravity are not included. Use supported manual export formats.
