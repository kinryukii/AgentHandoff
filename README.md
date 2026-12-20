# AgentHandoff

**English** · [简体中文](README.zh-CN.md) · [日本語](README.ja.md)

**Switch agents. Keep your context.** Pick up a Claude Code session in Codex, or hand a project to another assistant without retelling the whole story. AgentHandoff builds a local Markdown folder with recent work, source links and a handoff note.

[Windows downloads](https://github.com/kinryukii/AgentHandoff/releases) · v0.1.0 Beta · [MIT](LICENSE)

![AgentHandoff showing a project and its connected agents](docs/screenshots/home-en.png)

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
