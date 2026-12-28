---
name: claude-desktop-code-session-restore
description: Replace a destination Claude Desktop Code account's local sessions with an exact copy of the source's on macOS, or merge sessions when asked to add them to an existing account or profile. Also use to adopt plain Claude Code CLI sessions into Desktop Code, export a Desktop session to a CLI resume command, or reset old local Claude account state on explicit request. Applies to local Code indexes and transcripts.
---

# Claude Desktop Code Session Restore

## Purpose

Use this skill to replace or merge local Claude Desktop Code sessions across accounts or profiles on macOS, adopt CLI sessions into Desktop Code, or export a CLI resume command. An explicitly requested local-account reset uses the separate cleanup module below.

This release is macOS-only. If the user is not on macOS, do not run restore commands unless they explicitly accept unsupported experimental use with explicit paths.

Resolve the commands below relative to this skill's directory (the repository root), not the caller's working directory. A repository symlink keeps these instructions, the script, and agent metadata on the same version.

Restore/adoption/export commands must not copy or modify Claude Desktop login state. The optional cleanup module may delete it only when the user has explicitly requested a local-account reset:

- Do not copy `Cookies`, `Local Storage`, `IndexedDB`, `Session Storage`, `config.json`, or OAuth/token files.
- Do not claim this migrates ordinary Claude Chat history.
- Do not treat live background processes as migrated; only the Code transcript and session index are bridged.
- Do not paste real account IDs, workspace IDs, `local_*.json` names, `cliSessionId` values, transcript text, or private `/Users/<name>/...` paths into public output.

## Optional Local Account Cleanup

For an explicit request to remove old local account credentials, login state, user/machine identifiers, caches or logs before switching accounts, read [references/local-account-cleanup.md](references/local-account-cleanup.md). It documents the `scan → prepare → apply → audit` module in `scripts/claude_local_account_cleanup.py`, its verified identity-redacted backup, preservation rules, Keychain scope, partial-failure handling, and the new-login handoff.

An ordinary session restore does not invoke cleanup. The user's existing authorization for a reset remains sufficient across its preparation and execution steps. Report the audited scope and known-marker results; do not claim whole-machine forensic erasure.

## macOS Storage Model

Claude Desktop Code uses two local layers:

- Session index: `~/Library/Application Support/Claude/claude-code-sessions/<accountId>/<workspaceId>/local_*.json`
- Transcript data: `~/.claude/projects/<encoded-cwd>/<cliSessionId>.jsonl`
- Tool state and backups: `~/.claude-desktop-code-session-restore/`

The `local_*.json` files make sessions appear in the Code tab. The `.jsonl` files hold the actual transcript. Both must be present for a restored session to be useful.

For CLI-only sessions, the transcript already exists but no Desktop `local_*.json` points at it. Use `adopt-cli` to create that Desktop sidebar entry from the current target account's own newest index template.

## Replace Destination Sessions

Use this workflow for an authorized full replacement. The destination's active and archived Code sessions must match the selected source, including session IDs, archive status, metadata, and transcript contents. Remove every destination-only session from the destination Code tab, including any blank setup session.

Resolve both accounts, workspace paths, and Claude config directories. If the destination account needs initialization, have the owner sign in, open the Code tab, and create a blank session. If you need to capture the source before switching accounts, take and verify a separate source snapshot. Pass its workspace under `claude-code-sessions/` and the snapshot directory as the source config.

1. **Preview the replacement.** Pass the exact source and destination workspace paths. For a whole-account replacement, repeat `--source-index` and `--target-index` in matching order and pass each destination-only workspace with `--remove-target-index`. Use `--allow-empty-source` only for an intentionally empty source. Resolve incomplete source data or shared-transcript conflicts before applying.

   ```bash
   python3 scripts/claude_desktop_code_session_restore.py replace --dry-run \
     --source-index "<source-workspace-index>" \
     --source-claude-config-dir "<source-config>" \
     --target-app-support-dir "<destination-app-support>" \
     --target-claude-config-dir "<destination-config>" \
     --target-index "<destination-workspace-index>"
   ```

2. **Back up and replace the destination.** Fully quit Claude Desktop and stop Claude Code writers. Rerun the approved command without `--dry-run`. It creates an unregistered destination snapshot and verifies its SHA-256 manifest before clearing the destination workspace directories. It then installs the staged source indexes and matching transcripts, including archived sessions and any adjacent per-session data. For a shared `projects` directory, pass the same config for both sides. `replace` preserves the shared transcripts and clears the selected destination indexes.

3. **Check the result.** Wait for `replacement verified` and record the printed rollback snapshot path. The command compares live workspace and transcript data against the staged source and verifies the original destination paths if it rolls back a failed publication. If automatic rollback cannot be verified, keep Claude closed and use the verified snapshot and its `replacement-plan.json` to identify the affected paths for recovery.

4. **Delete the rollback snapshot after owner confirmation.** Reopen Claude Desktop in the destination account and have the owner check the Code tab and resume sessions. Keep the rollback snapshot until the owner explicitly confirms the destination is correct. After confirmation, check that the printed snapshot path belongs to this migration and is unregistered. Delete that destination rollback snapshot as a separate action, then confirm its path is absent. Preserve source snapshots and backups from other migrations.

## Merge Sessions

Use this workflow when the owner asks to add source sessions to the destination's existing sessions.

1. With the old account still available, ask the user to fully quit Claude Desktop, then snapshot and register the current local Code state:

```bash
python3 scripts/claude_desktop_code_session_restore.py snapshot --register
```

2. Ask the user to log into the new Claude account, open the Code tab, create one blank Code session, and fully quit Claude Desktop again.
3. Scan the detected source and target state:

```bash
python3 scripts/claude_desktop_code_session_restore.py scan
```

4. Dry-run, then sync:

```bash
python3 scripts/claude_desktop_code_session_restore.py sync --dry-run
python3 scripts/claude_desktop_code_session_restore.py sync
```

5. Verify every target index has a matching transcript:

```bash
python3 scripts/claude_desktop_code_session_restore.py verify
```

6. Restart Claude Desktop and ask the user to check the Code tab.

## Adopt CLI-Only Sessions

Use this when the user has a Claude Code CLI session under `~/.claude/projects/.../<cliSessionId>.jsonl` that is not visible in Claude Desktop Code.

1. Identify the CLI session id. It is the JSONL filename without `.jsonl`. Prefer deriving it from a title/search over transcript metadata without pasting transcript contents.
2. Ensure the target Claude Desktop account has at least one blank Code session; `adopt-cli` uses that session index as a schema template.
3. Dry-run first. This is read-only and can run while Claude Desktop is open:

```bash
python3 scripts/claude_desktop_code_session_restore.py adopt-cli --session <cliSessionId> --dry-run
```

4. Ask the user to fully quit Claude Desktop, then write the index:

```bash
python3 scripts/claude_desktop_code_session_restore.py adopt-cli --session <cliSessionId>
python3 scripts/claude_desktop_code_session_restore.py verify --session <cliSessionId>
```

5. Restart Claude Desktop and ask the user to check the Code tab.

Use `--all` only when the user explicitly wants every non-indexed CLI transcript adopted. For bulk work, dry-run first and consider `--limit <n>`.

## Export A Desktop Session To The CLI

Use this (the inverse of `adopt-cli`) when the user wants to continue a Claude Desktop Code session in the plain Claude Code CLI/terminal.

The Desktop transcript already lives at `~/.claude/projects/<encoded-cwd>/<cliSessionId>.jsonl` — the same file the CLI resumes from — so on the same machine/config this needs no copying. `export-cli` reads the Desktop index to resolve `cliSessionId` and `cwd`, then prints the resume command. It does not touch the Desktop index and is safe to run while Claude Desktop is open.

1. Identify the session by its Desktop sidebar title, its `local_...` id, or its `cliSessionId`.
2. Print the resume command:

```bash
python3 scripts/claude_desktop_code_session_restore.py export-cli --title "session title"
python3 scripts/claude_desktop_code_session_restore.py export-cli --session <cliSessionId>
```

3. Give the user the printed `cd <cwd> && claude --resume <cliSessionId>` command to run in their terminal.

To move the session into a different CLI config dir (a separate `CLAUDE_CONFIG_DIR`/profile) rather than the current `~/.claude`, add `--to-config-dir <path>`; dry-run first. The printed command is then prefixed with `CLAUDE_CONFIG_DIR=<path>`. List many at once with `--all` (respects `--include-archived`, `--limit <n>`).

## Separate Profiles for Merge

If the old account used a different Claude user-data directory or the new account uses a different `CLAUDE_CONFIG_DIR`, pass paths explicitly:

```bash
python3 scripts/claude_desktop_code_session_restore.py sync \
  --target-app-support-dir "$HOME/Library/Application Support/Claude-new" \
  --target-claude-config-dir "$HOME/.claude-new" \
  --source-app-support-dir "$HOME/Library/Application Support/Claude-old" \
  --source-claude-config-dir "$HOME/.claude-old"
```

## Registered Sources for Merge

Register known profiles once, then future `sync` calls include them as sources. Prefer `snapshot --register` when the profile is the current Claude state:

```bash
python3 scripts/claude_desktop_code_session_restore.py snapshot \
  --name old-work-20260611 \
  --register
```

If the old profile is already stored in separate directories, register paths explicitly:

```bash
python3 scripts/claude_desktop_code_session_restore.py register-profile \
  --name old-work \
  --app-support-dir "$HOME/Library/Application Support/Claude-old" \
  --claude-config-dir "$HOME/.claude-old"
```

## Safety Rules

- `sync` imports active sessions by default. Full replacement includes archived sessions.
- `sync` backs up the destination index. Full replacement requires the verified rollback snapshot above.
- `replace`, `sync`, `snapshot`, and `adopt-cli` writes check for Claude Desktop and Claude Code writers. The `replace`, `sync`, and `adopt-cli` dry runs are read-only. Only use `--ignore-running` on commands that support it after checking that the process is not actively writing session metadata.
- For `sync`, pass `--overwrite-index` or `--overwrite-transcript` to overwrite the corresponding files.
- For `sync`, missing transcripts cause skips unless `--allow-missing-transcript` is passed. Resolve missing source data before a full replacement.
- Prefer `--dry-run` first when using non-default profile paths.
- Do not guess an ambiguous target from directory modification time; resolve the intended account/workspace and pass `--target-index`.
- Snapshots are staged and hash-verified before publication/registration. `--force` retains the previous snapshot until and after successful replacement.
- Adoption inherits only model/effort defaults, not template session pointers, fork history, SSH/worktree state, or permission grants.
- Inspect command exit codes as well as summaries. `sync` returns nonzero for failed/conflicting candidates; routine duplicates, archived filtering and target deletion markers are nonfatal.

## Commands

- `scan`: show known app-support directories, transcript roots, target index, and session counts.
- `snapshot`: copy `claude-code-sessions` and `projects` into `~/.claude-desktop-code-session-restore/pre-switch-backups/` by default. Add `--register` only when saving a future `sync` source.
- `replace --source-index <workspace> --target-index <workspace>`: replace the selected destination workspace with the source's full active and archived session set. Use `--dry-run` to review changes. The verified destination snapshot is retained for separate cleanup after owner confirmation.
- `sync`: merge source `local_*.json` session indexes and matching transcripts into the target account. The default selection is active sessions.
- `adopt-cli --session <cliSessionId>`: create a Desktop `local_*.json` index for a plain Claude Code CLI JSONL transcript.
- `export-cli --title <substring> | --session <id> | --all`: print the `claude --resume <cliSessionId>` command to continue a Desktop Code session in the CLI; read-only unless `--to-config-dir` is passed.
- `verify`: validate canonical index filenames, unique Desktop/CLI identities, and valid target-local transcripts containing the expected session ID. Source backups never count as restored target data.
- `verify-snapshot <snapshot-directory>`: verify every saved payload file against its SHA-256 manifest.
- `self-test`: run an isolated temp-directory migration test without touching real Claude data.

## Troubleshooting

- If no target is detected, log in to the new Claude account, open Code tab, and create one blank session so Claude Desktop creates `<accountId>/<workspaceId>`.
- If sessions appear but cannot resume, verify the matching `<cliSessionId>.jsonl` exists under the target Claude config directory's `projects/`.
- If `adopt-cli` says a target template is missing, create one blank Desktop Code session in the target account and fully quit Claude Desktop.
- If adopting a CLI session, use the JSONL filename stem as `<cliSessionId>`, not a Desktop `local_...` id.
- If sessions require old MCP or plugin credentials, re-authorize those tools in the new Claude account.
