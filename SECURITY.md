# Security and privacy

## What leaves this device

Opening AgentHandoff does not start a session scan. **Sync now** reads local sources and builds a local snapshot. The application has no analytics, model client, webhook, browser extension or network listener. It uses your own Google Drive desktop folder for optional delivery.

Choosing a Drive root and saving the binding creates marker and navigation files. Verify the signed-in account and the target's permissions yourself. The marker helps detect an accidental mount change. It cannot authenticate a Google account or prove that a folder is private. A copy of a marker can also be copied to another disk. After reviewing the file list and actual text, **Send to Drive** writes the approved snapshot and updates the index. Wait for Drive to finish uploading. Each computer should use its own project folder. This beta does not merge concurrent changes across machines.

## Versioned project backups

The separate backup area on a bound desktop drive contains compressed copies of delivered, filtered project documents and a sequence of manifests. Content addressing does not encrypt these documents. Check access permissions and keep the target marker, manifests and objects together. Versions share objects. Deleting an object may break multiple versions. Local integrity checks do not prove server receipt or defend against malicious replacement of the whole backup tree. Recovery needs the configured project identifier and matching drive binding even if a live project folder is gone.

## Local originals

The storage scan reads directory metadata and selected thread index fields. It stores daily totals locally. The optional local archive is a separate trust boundary. Once explicitly selected and confirmed, full raw session files can contain sensitive text, system messages, tokens or tool output. They bypass the text filters used to generate shareable project memory. They never enter the project's automatic source list or the Drive manifest. Protect the archive disk and its restore folders with OS permissions and disk encryption. Keep them outside all synchronized folders. Do not import the restored JSONL into a public project.

Checksums detect damage and changes relative to the local index. They cannot authenticate an attacker-controlled archive. Restore writes an isolated plaintext copy. The app does not delete sources or write to live Codex databases. Optional Windows storage maintenance changes only the NTFS compression setting of eligible originals after a verified trial recovery and exclusive source check. Disable scheduled compression before manually changing managed files. It does not attest to client resume, ownership of a cloud account or web upload completion.

## Trust boundaries

* Choose trusted project directories and exports. Match Codex and Claude Code by the workspace directory. Missing, redirected and ambiguous inputs can be skipped. Manual files are assigned to the selected project by you.
* Only selected text roles are supported for project memory and Drive delivery. Agent reasoning, system messages, tool transcripts, binaries, and entire working trees are outside the input format. Historical messages can still contain misleading instructions. Treat them as untrusted evidence.
* Pattern checks are conservative and imperfect. Verify proprietary code, personal information and third-party material yourself. If you find a secret, cancel, rotate it and remove the source from the selection before rebuilding. Do not upload raw credentials, internal documentation or private conversations in an issue.
* Git information is optional and includes limited status, names and recent commit subjects. It may reveal sensitive project information. Turn it off before syncing if necessary.
* The desktop stores preferences, local SQLite databases and plain Markdown under your local app data folder. There is no additional encryption at rest. Changing the selection does not erase old snapshots or Drive history. Removing a local source does not automatically delete previously recorded conversations.
* When a file is edited externally, check both versions. A full destination check can restore missing files. A conflict requires a user decision. Historical copies may remain in Drive version history and in the desktop client cache.
* The clipboard receives the instructions you reviewed. The local option can contain a full local path. Check it before sharing.

## Reporting a problem

Use GitHub private vulnerability reporting if the repository offers it. Otherwise open a minimal issue requesting a private channel without including any sensitive details. Include the app version, platform and a synthetic reproduction when safe.
