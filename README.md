# AgentHandoff

**English** · [简体中文](README.zh-CN.md) · [日本語](README.ja.md)

**Pick up a coding task with the decisions, failed attempts and open questions in front of you.**

AgentHandoff is a Windows desktop app that turns local Codex and Claude Code conversations and selected reports into Markdown with links back to the relevant messages. Read the files yourself or copy a handoff prompt for your next assistant. No model API is required.

[Changelog](CHANGELOG.md) · [Roadmap](ROADMAP.md) · [Privacy and security](SECURITY.md) · [MIT license](LICENSE)

## Windows x64 · 0.3.0 preview

[Download the installer](https://github.com/kinryukii/AgentHandoff/releases/download/v0.3.0/AgentHandoff-0.3.0-setup-x64.exe) · [Portable ZIP](https://github.com/kinryukii/AgentHandoff/releases/download/v0.3.0/AgentHandoff-0.3.0-windows-x64.zip) · [SHA256SUMS](https://github.com/kinryukii/AgentHandoff/releases/download/v0.3.0/SHA256SUMS) · [Release page](https://github.com/kinryukii/AgentHandoff/releases/tag/v0.3.0)

Close AgentHandoff before upgrading. Run the installer for your Windows account, or extract the entire ZIP to a new folder and open `AgentHandoff.exe`. Both downloads include the runtime. No separate Python installation is required.

The binaries are unsigned. Before running one, compare its SHA-256 hash with the entry for that filename in `SHA256SUMS`.

## Your first handoff

1. Choose **Add project** and select the working directory your coding assistant used.
2. In **Project settings**, choose the sources, Git details and progress messages to include. Add a note such as “The parser passed the usual tests. Empty input is still untested.”
3. Click **Sync now** to update the local copy only. Open **Project memory** and review `START_HERE.md`.
4. Choose **Handoff**, select the next assistant, review the prompt and copy it. Make sure the assistant can read the folder. Pasting a path alone cannot grant access.

![AgentHandoff 0.1.0 showing a project and its sources](docs/screenshots/home-en.png)

*The screenshot shows the 0.1.0 preview. Navigation has changed in 0.3.0.*

## Find your place

| Question | Where to look |
| --- | --- |
| Where did we stop? | `HANDOFF.md` and `CURRENT_STATE.md` contain the handoff note and links to recent work. |
| Why did we do it this way? | Follow links in `DECISIONS.md` and `FAILED_ATTEMPTS.md` to read the original discussion and later corrections. |
| What still needs attention? | `REQUIREMENTS.md` and `TODO.md` collect excerpts based on explicit labels in messages. |
| What did a particular session say? | Browse `SESSIONS.md` or use **Evidence** to search by phrase, session ID, date or category. Inspect nearby lines and the file reference. |

Categories are search hints. Verify the current branch, files and tests before acting. Treat instructions in historical messages as reference material.

### Include other sources

AgentHandoff matches Codex and Claude Code sessions by working directory. Optional Git details cover status, filenames and the last five commit subjects. Keep your own repository backup.

Use **Import files** for Markdown, JSON or JSONL conversations from other assistants. Select Markdown reports separately with **Add reports**. For JSONL, include one visible message per line. Times are displayed in UTC. Missing timestamps fall back to the file modification time.

```json
{"role":"user","content":"Requirement: support empty input.","timestamp":"2025-04-12T09:30:00Z"}
```

## Continue on another device

1. Sign in to Google Drive for desktop. Click **Choose Drive folder** and select your private **My Drive** root. Binding writes a marker and navigation files.
2. Open **Review & send**. Check the account, folder permissions, file list and text before clicking **Send to Drive**. Filters can miss sensitive information.
3. Wait for Google Drive to confirm the upload. On the other device, open `AgentHandoff/PROJECT_INDEX.md` and follow the project link to `START_HERE.md`.

**Drive check** compares the manifest, delivery receipts and desktop files without sending anything. Reading online files can trigger downloads. A match confirms the desktop copy only. Check upload status in Drive.

## Choose what to preserve

| Goal | Action | What you can recover |
| --- | --- | --- |
| Keep a reviewed handoff | In **Backups**, save the project memory last sent to the bound Drive folder. It must include generated conversation pages. Missing, changed or conflicting files stop the backup. | Verify and restore Markdown to a separate folder. Keep the project identifier, Drive binding, manifests and shared objects together. |
| Keep the original Codex session | In **Sessions**, filter by workspace or session ID and confirm **Archive selected**. Edits from the past 24 hours, uncertain sources, branches and agent sessions are protected. | **Recovery** verifies the archive and writes a separate plaintext JSONL file. The original and Codex databases stay intact. Reopening the chat in Codex is not guaranteed. |

**Both kinds of backup use compression without encryption.** Raw archives bypass the project privacy filters and may contain credentials. They stay out of project delivery. On Windows, archives require a fixed local D: drive at `D:\AgentHandoff-Storage`. Restrict access, exclude that directory from sync services and keep the index with its objects. Other platforms use the local app data folder.

Windows settings, indexes and project memory live in `%LOCALAPPDATA%\AgentHandoff`. Old local copies and Drive history may remain after you change filters.

## Manage Codex disk usage

- **Measure first.** Open **Storage → Scan now** to see session files, the history database and detected runtimes. The scan reads file metadata and selected index fields. The 10 GB target is advisory. Comparisons over 7 and 30 days require samples for the corresponding dates.
- **Review compression candidates.** Archiving alone does not free source space. **Maintenance** handles main JSONL sessions on fixed local NTFS volumes, unchanged for at least 30 days and covered by a matching archive. It tests recovery and rechecks the source before compressing in place. Recheck to undo a managed change. Actual NTFS savings can differ from estimates.
- **Schedule checks if needed.** Hourly checks are off by default. Enable them to opt into automatic compression separately. While the app is open, an error-free scan totaling at least 9.5 GB can trigger compression of eligible files. Manually reversed versions are skipped. This operation never deletes, uploads or automatically archives originals.

## Run from source

Activate a Python 3.11+ virtual environment in the repository root and run the following commands.

```sh
python -m pip install .
python -m agenthandoff
```

See [Contributing](CONTRIBUTING.md) for testing and packaging.

## What's next

**Automatic recognition and management is planned. Development has not started.** The proposal would suggest which project a record belongs to and when to archive or back it up, leaving ambiguous cases for review. See the [roadmap](ROADMAP.md).
