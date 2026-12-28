# Claude Desktop Code Session Restore

Bridge Claude Desktop **Code** sessions and plain Claude Code CLI sessions on macOS, without copying login state. It covers these scenarios:

| Scenario | Commands |
| --- | --- |
| Replace the destination's Code sessions with the source's active and archived sessions | `replace --dry-run`, then `replace` |
| Add source Code sessions after switching Claude accounts or Desktop profiles | `snapshot --register`, then `sync` |
| Make a plain Claude Code CLI session appear in Desktop Code | `adopt-cli` |
| Continue a Desktop Code session in the plain Claude Code CLI | `export-cli` |
| Explicitly reset the old local account before switching accounts | Separate cleanup module: `scan`, `prepare`, `apply`, `audit` |

This repository contains:

- an agent skill (`SKILL.md`) for Codex, Claude Code, and similar coding agents
- a standalone Python restore utility (`scripts/claude_desktop_code_session_restore.py`)

It is for Claude Desktop's **Code** tab. It does not migrate ordinary Claude Chat history.

## Support Status

This release is **macOS-only**.

The script needs Python 3.9 or newer and uses only the standard library; the macOS system `python3` works, and there is nothing to install.

It was built and tested against Claude Desktop for macOS, where Code sessions are stored under `~/Library/Application Support/Claude` and transcripts are stored under `~/.claude/projects`.

Windows and Linux are not supported in this release. The script intentionally refuses non-macOS restore commands unless you pass `--allow-unsupported-platform`; treat that as experimental and use explicit paths.

## Why This Exists

Claude Desktop Code sessions are stored locally. After switching accounts, using a different Desktop profile, reinstalling Claude, or hitting a Desktop storage migration bug, the Code sidebar may no longer show sessions that still exist on disk.

Typical situation:

- You log into a new Claude account.
- The Code sidebar is empty or missing old work.
- The old transcripts still exist under `~/.claude/projects/`.
- Copying `Cookies`, `IndexedDB`, or `Local Storage` would also copy login state, which is the wrong fix.

This tool restores the local Code sidebar through the Code session index and matching transcripts. Full replacement also copies any associated per-session data stored alongside the transcripts.

## Fastest Use: Let an AI Agent Run It

The intended workflow is not "manually type ten commands." The intended workflow is:

1. Clone this repository.
2. Ask Codex, Claude Code, or another local coding agent to read `SKILL.md`.
3. Let the agent run the restore script for you.

To replace all sessions in the destination Code workspace, ask the agent:

```text
Read ./SKILL.md and replace the destination account's Claude Desktop Code sessions with the source account's active and archived sessions. Show me the dry run first. Keep the destination rollback snapshot until I confirm the Code tab looks correct and the sessions resume.
```

To add source sessions to the destination's existing sessions, ask the agent:

```text
Read ./SKILL.md and use this repo to restore my previous Claude Desktop Code sessions into the current Claude account.
I am on macOS.
Do not copy cookies, IndexedDB, Local Storage, or any login state.
First snapshot the old account/profile, then after I log into the new account and create one blank Code session, run the sync and verify steps.
```

If the old account is still open, tell the agent:

```text
I am still on the old Claude account. Start with the snapshot step and stop when I need to log into the new account.
```

After you log into the new account and create one blank Code session, tell the agent:

```text
The new account has one blank Code session. Continue with dry-run, sync, and verify.
```

The agent should run these phases:

```text
snapshot --register
scan
sync --dry-run
sync
verify
```

To adopt a plain Claude Code CLI session into Claude Desktop Code, use:

```text
Read ./SKILL.md and use this repo to make my Claude Code CLI session appear in Claude Desktop Code.
I am on macOS.
The CLI session id is <cliSessionId>.
Do not copy cookies, IndexedDB, Local Storage, or any login state.
Run adopt-cli with a dry run first, then ask me to quit Claude Desktop before writing the Desktop Code index.
```

## Optional Local Account Reset

When you explicitly want to clear the old local account before signing in again,
use the separate [local account cleanup module](references/local-account-cleanup.md).
It prepares an identity-redacted restore package, verifies the package and live
source, then clears only named default-profile runtime paths and selected Claude
Keychain entries. It preserves user assets and unknown directories.

```bash
python3 scripts/claude_local_account_cleanup.py scan
python3 scripts/claude_local_account_cleanup.py prepare --operation-dir /path/to/cleanup-runs/account-switch
python3 scripts/claude_local_account_cleanup.py apply --operation-dir /path/to/cleanup-runs/account-switch --execute
python3 scripts/claude_local_account_cleanup.py audit --operation-dir /path/to/cleanup-runs/account-switch
```

The module is macOS-only and requires Desktop/CLI to be stopped for preparation
and cleanup. The operation directory must be new and outside the profile/cache
paths. A changed account, changed transcript, damaged backup, another detected
profile, or unresolved user-asset identity match blocks cleanup. `scan` is read-only;
`prepare` only writes the private operation directory. `apply --execute` is the
explicit destructive step. Restore commands never run cleanup automatically.

The audit concerns the known identity markers and stated local scope. It does not
claim forensic erasure, clear independent historical backups, inspect image pixels,
or scan external targets of preserved personal-skill symlinks. Keychain exclusions
and partial failures are reported. See the module guide for credential environment
variables, shared Safe Storage, recovery from filesystem waits, and restoring after
the new login.

## Manual Quick Start For macOS

Clone the repo:

```bash
git clone https://github.com/medqhuang/claude-desktop-code-session-restore.git
cd claude-desktop-code-session-restore
```

Run the self-test:

```bash
python3 scripts/claude_desktop_code_session_restore.py self-test
```

### Replace destination sessions

If you need to capture the source before signing out, fully quit Claude Desktop and run `snapshot`. Check the saved copy with `verify-snapshot`. If the destination account has no Code workspace yet, sign in and create a blank Code session.

Use the [`replace` command](#replace) to preview the changes, then fully quit Claude Desktop and Claude Code before applying. After verifying the replacement, reopen the destination account and check the Code tab and session resumption. Keep the rollback snapshot until the owner confirms the result.

### Merge sessions into the destination

With the old account still available, fully quit Claude Desktop and snapshot it:

```bash
python3 scripts/claude_desktop_code_session_restore.py snapshot --register
```

Then:

1. Open Claude Desktop.
2. Log into the new account.
3. Open the Code tab.
4. Create one blank Code session.
5. Fully quit Claude Desktop again.

Dry-run, restore, and verify:

```bash
python3 scripts/claude_desktop_code_session_restore.py scan
python3 scripts/claude_desktop_code_session_restore.py sync --dry-run
python3 scripts/claude_desktop_code_session_restore.py sync
python3 scripts/claude_desktop_code_session_restore.py verify
```

Reopen Claude Desktop. Old Code sessions should now appear in the new account's Code sidebar.

### Adopt a CLI session

```bash
python3 scripts/claude_desktop_code_session_restore.py adopt-cli --session <cliSessionId> --dry-run
```

Fully quit Claude Desktop, then run:

```bash
python3 scripts/claude_desktop_code_session_restore.py adopt-cli --session <cliSessionId>
python3 scripts/claude_desktop_code_session_restore.py verify --session <cliSessionId>
```

`<cliSessionId>` is the `.jsonl` filename without `.jsonl` under `~/.claude/projects/<encoded-cwd>/`. To find a recent one, list transcripts newest-first:

```bash
ls -t ~/.claude/projects/<encoded-cwd>/*.jsonl | head
```

### Export a Desktop session to the CLI

Look up the session by title and print the resume command.

```bash
python3 scripts/claude_desktop_code_session_restore.py export-cli --title "my session title"
```

This is read-only on the same machine: the Desktop transcript already lives under `~/.claude/projects`, so `export-cli` just resolves the session's `cliSessionId` and `cwd` and prints the exact `cd <cwd> && claude --resume <cliSessionId>` command. Run that command to continue the conversation in the terminal. Desktop can stay open. To copy the transcript into a different CLI config dir first (a separate `CLAUDE_CONFIG_DIR` or profile), add `--to-config-dir <path>` (use `--dry-run` first).

## How It Works

Claude Desktop Code on macOS uses two local storage layers.

### 1. Desktop Code sidebar index

```text
~/Library/Application Support/Claude/claude-code-sessions/<accountId>/<workspaceId>/local_*.json
```

Each `local_*.json` file is one sidebar entry. The key field is `cliSessionId`:

```json
{
  "sessionId": "local_<desktop-session-id>",
  "cliSessionId": "<transcript-id>",
  "title": "Example Code session",
  "cwd": "/path/to/project",
  "lastActivityAt": 1781144564263,
  "isArchived": false
}
```

### 2. Claude Code transcript files

The actual conversation transcript is stored as JSONL:

```text
~/.claude/projects/<encoded-cwd>/<cliSessionId>.jsonl
```

`<encoded-cwd>` is the session's working directory with every non-alphanumeric character (`/`, `.`, `_`, ...) replaced by `-`; for example `/Users/you/work/my_app` becomes `-Users-you-work-my-app`. The encoding is lossy, so the transcript's own `cwd` field is the authoritative path.

The Desktop sidebar file points at the transcript through `cliSessionId`. If the transcript exists but the sidebar index does not, the session can be missing from Claude Desktop even though the work is still on disk.

For account/profile restore, this tool copies source `local_*.json` files into the current target account's index directory and ensures the matching `.jsonl` files are present.

For CLI adoption, this tool reads an existing `.jsonl` transcript, derives a new Desktop `local_*.json` sidebar entry from the current target account's own Desktop template, and points that entry at the existing transcript through `cliSessionId`.

## What Gets Copied

Copied, created, or verified:

- `claude-code-sessions/<accountId>/<workspaceId>/local_*.json`
- `~/.claude/projects/<encoded-cwd>/<cliSessionId>.jsonl`

`replace` copies the selected source's session indexes, matching JSONL transcripts, and adjacent per-session directories where present. `sync` imports Desktop session entries from another account or profile. `adopt-cli` creates Desktop session entries for CLI-only transcripts and can point them at existing files in the target `projects/` directory.

Never copied:

- `Cookies`
- `Local Storage`
- `IndexedDB`
- `Session Storage`
- OAuth tokens
- ordinary Claude Chat history

## Privacy And Redaction

The repository documentation uses placeholders such as `<accountId>`, `<workspaceId>`, `<cliSessionId>`, and `/path/to/project`. It should not contain real local paths, real Claude account names, real workspace IDs, or real session IDs.

When opening an issue or sharing logs, redact:

- your macOS username from `/Users/<you>/...` paths
- Claude account IDs and workspace IDs under `claude-code-sessions/`
- `local_*.json` filenames if they contain real session identifiers
- `cliSessionId` values and `.jsonl` filenames
- project `cwd` values if the path or folder name is private
- transcript contents from `~/.claude/projects/**/*.jsonl`

`scan`, `replace --dry-run`, `sync --dry-run`, and `verify` may print local paths. Redact them before sharing output.

## Command Reference

Global options must appear before the subcommand:

- `--state-root <path>`: where restore state, backups, and registered profiles live. Defaults to `~/.claude-desktop-code-session-restore`, or the `CLAUDE_DESKTOP_CODE_SESSION_RESTORE_HOME` environment variable if set.
- `--allow-unsupported-platform`: allow restore commands outside macOS. Experimental; use explicit paths.
- `--version`: print the tool version.

```bash
python3 scripts/claude_desktop_code_session_restore.py --state-root <path> sync --dry-run
python3 scripts/claude_desktop_code_session_restore.py --allow-unsupported-platform scan --target-app-support-dir <path> --target-claude-config-dir <path>
```

### `snapshot`

Back up the current Claude Desktop Code index and transcripts.

```bash
python3 scripts/claude_desktop_code_session_restore.py snapshot --register
```

The snapshot is written to:

```text
~/.claude-desktop-code-session-restore/pre-switch-backups/<name>/
```

Use this before logging out of the old account.

Each snapshot includes a SHA-256 `manifest.json`. The tool hashes the source before and after copying, checks every copied file, and publishes/registers the snapshot only after those inventories agree. Symlinks and destinations inside the source are refused. Check a saved snapshot again with:

```bash
python3 scripts/claude_desktop_code_session_restore.py verify-snapshot <snapshot-directory>
```

A snapshot is a full copy of `claude-code-sessions` and your entire `~/.claude/projects` directory, which can be large. If disk space is tight, check first with `du -sh ~/.claude/projects`.

Useful options:

- `--name <name>`: snapshot name; defaults to `profile-<timestamp>`.
- `--register`: also register the snapshot as a future `sync` source.
- `--dry-run`: print what would be copied without writing.
- `--force`: replace an existing snapshot only after the new copy passes verification; retain the previous copy under a `.previous-<timestamp>` name.
- `--ignore-running`: skip the Claude-Desktop-running check. Risky; see Safety Model.

### `scan`

Show detected target index, source indexes, transcript roots, and session counts.

```bash
python3 scripts/claude_desktop_code_session_restore.py scan
```

### `replace`

Replace the selected destination workspace's entire Code session set with the source's active and archived sessions. This clears the destination's old entries, archive cache, and deletion markers. The replacement preserves source session IDs, index contents, and transcript data. It reuses matching transcripts in a shared `projects/` directory and refuses to overwrite conflicting data used by other sessions.

Start with explicit source and destination workspace paths under their respective `claude-code-sessions/<accountId>/<workspaceId>` trees.

```bash
python3 scripts/claude_desktop_code_session_restore.py replace --dry-run \
  --source-index "<source-workspace-index>" \
  --source-claude-config-dir "<source-config>" \
  --target-app-support-dir "<destination-app-support>" \
  --target-claude-config-dir "<destination-config>" \
  --target-index "<destination-workspace-index>"
```

- For a source snapshot, use its workspace path for `--source-index` and the snapshot directory for `--source-claude-config-dir`. If both accounts share one live Claude configuration, the source config defaults to the destination config.
- For a whole-account replacement, repeat `--source-index` and `--target-index` in matching order. List each destination-only workspace to clear with `--remove-target-index <path>`.
- Use `--allow-empty-source` only when you intend to clear a workspace by replacing it with an empty one. Missing or invalid source transcripts and ambiguous paths block replacement.

After reviewing the read-only plan, quit Claude Desktop and Claude Code and rerun the command without `--dry-run`. The command creates an unregistered destination rollback snapshot and verifies its SHA-256 manifest before changing live sessions. It stages and verifies the source copy, publishes it, then checks the installed data. If publication or verification fails, it attempts to restore and verify the original destination paths. If rollback cannot be verified, keep Claude closed and use the retained snapshot and its `replacement-plan.json` to identify affected paths for recovery.

After `replacement verified` appears, reopen Claude Desktop in the destination account and confirm the Code tab and session resumption work. Delete the printed destination rollback snapshot separately, only after the owner explicitly confirms the result. Check that the exact snapshot path belongs to this replacement and is unregistered before deleting it.

### `sync`

Merge source sessions into the current target account or profile.

```bash
python3 scripts/claude_desktop_code_session_restore.py sync --dry-run
python3 scripts/claude_desktop_code_session_restore.py sync
```

Useful options:

- `--include-archived`: also import sessions marked archived.
- `--session <id>`: import only this session, by Desktop `local_...` id or `cliSessionId`.
- `--overwrite-index`: replace target `local_*.json` files whose content differs from the source.
- `--overwrite-transcript`: replace target `.jsonl` transcripts whose content differs from the source.
- `--allow-missing-transcript`: import an index entry even if its transcript is missing. Conflicting or invalid transcripts are still refused.
- `--target-app-support-dir <path>` / `--target-claude-config-dir <path>`: explicit target locations.
- `--source-app-support-dir <path>` / `--source-claude-config-dir <path>`: explicit extra sources; repeatable.

### `adopt-cli`

Create Desktop Code sidebar entries for plain Claude Code CLI JSONL transcripts.

```bash
python3 scripts/claude_desktop_code_session_restore.py adopt-cli --session <cliSessionId> --dry-run
python3 scripts/claude_desktop_code_session_restore.py adopt-cli --session <cliSessionId>
```

Adopt several specific CLI sessions:

```bash
python3 scripts/claude_desktop_code_session_restore.py adopt-cli \
  --session <cliSessionId-1> \
  --session <cliSessionId-2>
```

Adopt every non-indexed CLI transcript only when you really mean it:

```bash
python3 scripts/claude_desktop_code_session_restore.py adopt-cli --all --dry-run
python3 scripts/claude_desktop_code_session_restore.py adopt-cli --all
```

Useful options:

- `--source-claude-config-dir <path>`: also scan this CLI config dir for transcripts; repeatable.
- `--overwrite-transcript`: replace a differing transcript copy in the target `projects/`.
- `--allow-missing-cwd`: adopt transcripts that never recorded a `cwd`.
- `--limit <n>`: with `--all`, adopt at most this many newest transcripts.
- `--ignore-running`: skip the Claude-Desktop-running check. Risky; see Safety Model.

Notes:

- `adopt-cli` refuses to run without either `--session <cliSessionId>` or explicit `--all`.
- It reads the newest target Desktop entry but inherits only `model` and `effort`. It creates fresh identity, title, cwd, timestamps and turn fields, with permission mode `ask`. Conversation pointers, fork history, SSH/worktree state, permission grants and unknown future fields are not inherited.
- It skips CLI transcripts that are already indexed in the target Desktop account.
- It skips empty transcripts and, by default, transcripts without a `cwd` field.

### `export-cli`

Print the Claude Code CLI command to resume a Desktop Code session. This is the inverse of `adopt-cli`.

```bash
python3 scripts/claude_desktop_code_session_restore.py export-cli --title "my session title"
python3 scripts/claude_desktop_code_session_restore.py export-cli --session <cliSessionId>
python3 scripts/claude_desktop_code_session_restore.py export-cli --all --limit 10
```

On the same machine this is read-only. Because the Desktop transcript already lives under `~/.claude/projects/<encoded-cwd>/<cliSessionId>.jsonl` — the exact file the CLI resumes from — `export-cli` only reads the Desktop index to resolve `cliSessionId` and `cwd`, then prints `cd <cwd> && claude --resume <cliSessionId>`. It does not modify the Desktop index, so it is safe to run while Claude Desktop is open.

Useful options:

- `--session <id>`: Desktop `local_...` id or `cliSessionId`; repeatable.
- `--title <substring>`: case-insensitive title match; repeatable.
- `--all`: every active Desktop Code session.
- `--include-archived`: include archived sessions in the pool.
- `--limit <n>`: show at most this many newest matches.
- `--to-config-dir <path>`: also copy each transcript into this CLI config dir's `projects/` (for a different `CLAUDE_CONFIG_DIR` or profile); the printed resume command is then prefixed with `CLAUDE_CONFIG_DIR=<path>`.
- `--overwrite-transcript`: with `--to-config-dir`, replace differing copies.
- `--dry-run`: with `--to-config-dir`, preview copies without writing.

### `verify`

Check index JSON, canonical filenames, unique Desktop and CLI identities, and valid nonempty JSONL with the expected session identity. Only transcripts actually present in the target config count; registered backups and source profiles cannot make verification pass. Fork transcripts may contain both parent and current session IDs. SSH transcripts may use an `ssh-<id>` directory instead of an encoded local cwd.

```bash
python3 scripts/claude_desktop_code_session_restore.py verify
```

Healthy output:

```text
verified sessions: total=12 ok=12 missing-cli=0 missing-transcript=0 empty=0 invalid-transcript=0 index-errors=0
```

### `register-profile`

Register an already separated old profile as a future source.

```bash
python3 scripts/claude_desktop_code_session_restore.py register-profile \
  --name old-work \
  --app-support-dir "$HOME/Library/Application Support/Claude-old" \
  --claude-config-dir "$HOME/.claude-old"
```

### `self-test`

Run an isolated temporary migration test. It does not touch your real Claude data.

```bash
python3 scripts/claude_desktop_code_session_restore.py self-test
```

## Exit Codes

Every command exits `0` on success and `1` on a fatal abort (unsupported platform, Claude Desktop still running, no target index found). In addition:

- `verify` exits `1` for invalid/duplicate index identities, mismatched filenames, missing/invalid transcripts, or an unmatched `--session`.
- `verify-snapshot` exits `1` if the manifest is invalid or any payload file is missing, extra, or changed.
- `replace` exits nonzero if preflight, snapshot verification, publication, or final verification fails. Check the message for rollback status and the retained snapshot path.
- `adopt-cli` exits `1` for missing requested transcripts or failed/skipped adoption candidates.
- `export-cli` exits `1` if any selector matched nothing, any matched session could not be resolved to a resume command, or a `--to-config-dir` copy hit a conflict.
- `sync` exits `1` for identity conflicts, ambiguous source transcripts, missing/invalid transcripts, or copy conflicts. Expected deduplication, archived-session filtering and target deletion markers are nonfatal skips.
- `snapshot` exits `0` only after the copied payload passes SHA-256 verification (or a successful dry run).

Agents driving this tool should check both the exit code and the summary line.

## Safety Model

- `replace`, `snapshot`, `sync`, and `adopt-cli` check for active Claude Desktop or Claude Code writers before writing. The `replace`, `sync`, and `adopt-cli` dry runs are read-only.
- `sync` and `adopt-cli` back up the target index before writing.
- `sync` uses explicit overwrite flags for conflicting target files. `replace` replaces the selected destination workspaces after verifying a full destination snapshot.
- Imported filenames are derived from `sessionId`; both Desktop and CLI IDs are deduplicated. Conflicting identity mappings are refused.
- Registered sources use their own transcript roots. Nested subagent logs are not treated as independent CLI conversations.
- Ambiguous target accounts/workspaces require explicit `--target-index`; directory modification time is not used to guess.
- `sync` respects newer archived source entries and target deletion markers. It skips archived sessions and sessions with missing transcripts by default. `replace` includes archived sessions and requires valid source transcripts.
- `sync` and `adopt-cli` publish individual index and transcript file updates atomically.
- Login state is never copied.

Index backups from `sync` and `adopt-cli` are written under:

```text
~/.claude-desktop-code-session-restore/backups/
```

`snapshot` and `replace` write full snapshots under `pre-switch-backups/` within the same state root. Keep registered snapshots available for future restores, and follow the owner confirmation step for replacement rollback snapshots.

The tool also stores registered source profiles under:

```text
~/.claude-desktop-code-session-restore/profiles.json
```

That file contains local paths only. It does not contain cookies, tokens, or transcript text.

## Common Failure Points

- Fully quit Claude Desktop and stop Claude Code writers before applying `replace`, `snapshot`, or `sync`.
- Create one blank Code session if you need to initialize the destination account. This gives the script a concrete target `<accountId>/<workspaceId>` directory.
- If `scan` shows no source sessions, snapshot the old account before logging out, or register an old profile with explicit paths.
- If `sync` imports zero sessions, they may already exist in the target, be archived, or be missing transcripts. Use `--include-archived` only if you intentionally want archived sessions.
- If restored sessions appear but cannot resume, run `verify` and check for missing or empty `.jsonl` transcript files.
- For `adopt-cli`, the target account must already have at least one blank Desktop Code session. The tool uses it as a safe schema template.
- For `adopt-cli`, use the JSONL filename stem as `<cliSessionId>`, not the Desktop `local_...` id.
- MCP servers, OAuth credentials, and remote resources are not migrated. Re-authorize them in the new account if a restored session needs them.

## What This Cannot Restore

This tool cannot recover a session if the transcript payload is gone.

It cannot restore:

- ordinary Claude Chat history
- account ownership on Claude's servers
- deleted `.jsonl` transcripts
- live background processes
- old account MCP/OAuth authorizations
- attachments or remote resources the new account cannot access

## Install As A Skill

Clone the repo and symlink it into the Codex skills directory:

```bash
mkdir -p ~/.codex/skills
ln -s "$PWD" ~/.codex/skills/claude-desktop-code-session-restore
```

If upgrading a copied `claude-code-session-bridge` installation, move that old directory outside the skills directory before creating this link. Use the repository as the single source for `SKILL.md`, scripts, and agent metadata; keeping both installations can expose stale or duplicate skills.

Some Codex builds use `~/.agents/skills`:

```bash
mkdir -p ~/.agents/skills
ln -s "$PWD" ~/.agents/skills/claude-desktop-code-session-restore
```

The same `SKILL.md` also works as a Claude Code personal skill:

```bash
mkdir -p ~/.claude/skills
ln -s "$PWD" ~/.claude/skills/claude-desktop-code-session-restore
```

Then invoke:

```text
Use $claude-desktop-code-session-restore to restore my previous Claude Desktop Code sessions into the current account.
```

## Version And Compatibility

Current version:

```text
0.4.0
```

Supported and tested on:

- macOS only
- Claude Desktop Code storage using `claude-code-sessions/<accountId>/<workspaceId>/local_*.json`
- Claude Code transcripts under `~/.claude/projects/<encoded-cwd>/<cliSessionId>.jsonl`
- CLI-only Claude Code JSONL adoption into Desktop Code via `adopt-cli`
- Desktop Code sessions exported to a Claude Code CLI resume command via `export-cli`

The storage layout is not a public stable API. Before trusting a restore, run `self-test`, the relevant `--dry-run`, and `verify`, as shown in the quick start above.

On non-macOS systems, restore commands fail fast by default. You can pass `--allow-unsupported-platform` for experiments with explicit paths, but that path is not supported by this release.

## Related Work

This project builds on public observations about Claude Desktop Code's local session storage:

- [anthropics/claude-code#58670](https://github.com/anthropics/claude-code/issues/58670) documents that Desktop Code sidebar entries are `local_*.json` files containing `cliSessionId` fields that map to `~/.claude/projects/.../*.jsonl`.
- [anthropics/claude-code#29373](https://github.com/anthropics/claude-code/issues/29373) documents a migration issue from `local-agent-mode-sessions` to `claude-code-sessions` and a workaround that copies `local_*.json`.
- [d-kimuson/claude-code-viewer](https://github.com/d-kimuson/claude-code-viewer), [jhlee0409/claude-code-history-viewer](https://github.com/jhlee0409/claude-code-history-viewer), and similar projects read JSONL transcripts for viewing and search.

This repository focuses on a narrower problem: restoring Claude Desktop Code's own sidebar across local accounts/profiles without copying login state.

## Development

Run tests:

```bash
python3 scripts/claude_desktop_code_session_restore.py self-test
python3 -m unittest discover -s tests -v
python3 -B -m py_compile scripts/claude_desktop_code_session_restore.py
```

When cutting a release, bump `VERSION` in `scripts/claude_desktop_code_session_restore.py` and the version in this README together.

## License

MIT.
