# AgentHandoff

**English** · [简体中文](README.zh-CN.md) · [日本語](README.ja.md)

**Switch agents. Keep your context.** Pick up a Claude Code session in Codex, or hand a project to another assistant without retelling the whole story. AgentHandoff builds a local Markdown folder with recent work, source links and a handoff note.

[Windows downloads](https://github.com/kinryukii/AgentHandoff/releases) · [MIT](LICENSE)

![AgentHandoff showing a project and its connected agents](docs/screenshots/home-en.png)

## Project history and maintenance in the 0.3.0 source build

- **Evidence** searches generated project memory by phrase, task ID, date and category. Select a row to recheck the source and see nearby lines. Open related generated references from the same verified snapshot. Categories are search hints and cannot establish that a decision or test occurred.
- **Backups** takes a version of the current reviewed, delivered project, including its generated conversation pages. Sync and review before sending. Back up only after sending to the bound Drive desktop account. Files use content-addressed Zstandard compression. Repeated snapshots reuse objects. Missing files, stale previews and conflicts stop the operation. A version is committed only after all referenced objects pass local checks. Verify any version or restore a separate local copy. Web upload still depends on Google Drive.
- **Maintenance** lists protected files, estimates and reversible actions. On a fixed Windows NTFS volume, only main JSONL sessions idle for 30 days with a current, verified original can be compressed. Recovery is tested before compression. Files stay in place. Recheck to undo a managed change. Estimates use archive sizes and can differ from NTFS savings.

Hourly checks and automatic compression are separate, opt-in controls. Leave the app open to run them. Automatic compression starts at 9.5 GB, skips manually reversed versions and never deletes files, uploads data or creates raw archives. Keep an independent copy of important material.

## Storage and recovery in the 0.2.0 source build

1. Open **Storage → Scan now** to count local Codex files, the history database and detected runtimes. Only file information and a small set of thread metadata are read. The 10 GB target is advisory. Daily totals support 7 and 30 day comparisons when both dates were measured.
2. In **Sessions**, filter by workspace or ID. Select eligible rows and confirm **Archive selected**. Use the older-version filter to update sessions that changed. Recent edits (24 hours), uncertain sources, branches and agents are protected. Scanning and project sync never archive raw data.
3. In **Recovery**, list versions, verify them and restore a separate plaintext JSONL copy. The original, Codex databases and existing copies stay in place. This does not validate reopening a chat in Codex or free disk space.

**Raw archives contain unfiltered private data and may include credentials.** They are compressed without encryption, outside the project's Drive export. On Windows use a private fixed local D: drive and restrict access to `D:\AgentHandoff-Storage`. Never put that directory under a sync service. Keep the index with the object files. Non-Windows builds use the app's local data folder.

**Search** finds text and line numbers in generated project Markdown. **Drive check** compares the current manifest, local receipts and the bound desktop folder without sending files. Reading online files may trigger downloads. Only the Drive service can confirm remote delivery.

## Your first handoff

1. Choose **Add project** and select the working directory your coding agent used.
2. In **Project settings**, choose the sources, Git details and progress messages to include. Add a handoff note such as “The parser tests pass. Check the empty input case next.”
3. Click **Sync now**. This updates your local copy only. Open **Project memory** to inspect the Markdown.
4. Open **Handoff**, choose the next agent and review the prompt before copying it. Give the agent access to the folder. A pasted path alone cannot grant access.

To use Google Drive, sign in to Drive for desktop. Click **Choose Drive folder** and select your private **My Drive** root. Check the files under **Review & send**, then click **Send to Drive**. Wait for the Drive client to finish uploading before switching devices. Start with `AgentHandoff/PROJECT_INDEX.md` and follow the project link to `START_HERE.md`.

## What goes into memory?

| Source | What to expect |
| --- | --- |
| Codex and Claude Code | Supported local session formats matched to your project directory. |
| Other assistants | Use **Import files** for Markdown, JSON or JSONL exports. Use **Add reports** for Markdown reports. |
| Project notes | Explicit labels such as `Decision:`, `Failure:` and `TODO:` create linked excerpts. Review later corrections in the conversation. |

For JSONL imports, use one visible message per line. Timestamps are displayed in UTC. Without a timestamp, the importer uses the file modification time.

```json
{"role":"user","content":"Requirement: support empty input.","timestamp":"2025-04-12T09:30:00Z"}
```

## Privacy and retention

No model API is required. Filtering can miss sensitive text or omit useful material. Check the preview, account and folder permissions before sending. Treat copied conversations as reference material. Verify the actual branch, files and tests.

On Windows, local data lives under `%LOCALAPPDATA%\AgentHandoff`. Changing filters can rebuild the index, but old local files and Drive snapshots can remain. Review and remove obsolete copies manually.

## Run from source

From the repository root in a Python 3.11+ virtual environment, run

```sh
python -m pip install .
python -m agenthandoff
```
