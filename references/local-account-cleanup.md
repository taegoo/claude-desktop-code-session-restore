# Local account cleanup module

Use this module when the user explicitly requests a reset of the old Claude
account's **local runtime environment** before signing in again. An ordinary
backup, restore, `adopt-cli`, or `export-cli` request does not authorize cleanup.
Existing authorization to perform this reset is sufficient; do not ask the user
to approve the same cleanup again simply because the workflow has multiple steps.

The implementation is `scripts/claude_local_account_cleanup.py`. It supports the
default macOS Desktop profile and the default `.claude` configuration. It does
not automatically clear other profiles, Cowork VM disks, shell configuration,
independent old backups, remote hosts, ordinary cloud Chat history, OS snapshots,
or system/hardware identifiers. It is not a forensic erasure tool.

## What is handled

| Area | Behavior |
| --- | --- |
| Desktop login/runtime state | Remove named cookie, storage, device-registration, account-cache, log and session-state paths. Keep user preferences after removing known account-bound entries. |
| CLI identity | Reset the global `.claude.json` to user configuration keys; remove known runtime directories, credential files and old configuration backups. |
| Keychain | Enumerate metadata only; select exact `Claude Code-credentials` and `Claude Safe Storage` generic-password items by service, account and Keychain. Never request password values. |
| Restore data | Preserve the complete projects tree, Desktop indexes, file-edit history, CLI history/downloads, plans/tasks/todos and named Desktop support data in a verified, identity-redacted package. |
| User assets | Preserve personal skills, rules, settings, installed plugins, custom configuration, binaries and unknown directories. Only the named disposable plugin-directory cache is removed. |
| Identity audit | Inspect known account, organization, user, machine, device and email markers. Report the marker count and matches without printing their values. |

The script uses positive lists (`CLI_RUNTIME`, `APP_RUNTIME`, `EXTERNAL`) rather
than deleting everything outside a list of familiar user assets. Review new or
unfamiliar entries instead of silently treating them as caches.

`Claude Safe Storage` can be shared by Desktop profiles. Multiple detected
Desktop profiles, custom CLI configuration roots, custom Claude credential
service names, and Cowork VM state require a separate profile review. The module
refuses those cases. Credential environment variables are reported by **name**;
review their ownership and remove old values before preparing cleanup. Do not
print their values or delete an unrelated API credential by assumption.

## Four-step workflow

Resolve commands relative to the repository/skill directory. Keep Claude Desktop
and Claude Code CLI stopped during preparation and cleanup. Do not use a running
process override for this module.

### 1. Scan without writes

```bash
python3 scripts/claude_local_account_cleanup.py scan
```

Review the cleanup targets, retained top-level entries, identity-marker count,
Keychain scope and credential environment-variable names. `scan` does not create
an operation directory or modify the profile or Keychain.

### 2. Prepare a new verified restore package

Use a **new** operation directory outside all Claude profile/cache paths. A
`cleanup-runs/` directory in this repository is ignored by Git; an external private
location is also suitable. Never put operation data into a public commit.

```bash
python3 scripts/claude_local_account_cleanup.py prepare \
  --operation-dir /path/to/cleanup-runs/account-switch
```

Preparation:

1. Hash the complete set of planned runtime/configuration files and preserved
   assets, and record the selected Keychain metadata.
2. Derive known identity markers from account configuration and index directories.
3. Write `restore.tar.gz` containing `snapshot/claude-code-sessions`,
   `snapshot/projects`, supporting assets, and SHA-256 manifests. No login files
   or Keychain secrets are copied.
4. Replace known identity markers in text and paths, preserving conversation IDs.
   Remove account-bound environment, permission, server-bridge and remote-process
   fields from restored Desktop indexes; reset session permission mode to `ask`.
5. Verify every archive member, both manifests, JSONL syntax, session identity
   links and duplicate indexes. Reject unsafe paths, links, conflicting copies,
   missing transcripts, redaction collisions, and identity matches in binary
   attachments that need manual editing.
6. Recheck the source and Keychain before declaring the package prepared.

Inspect `prepare-report.json`. A nonzero
`retained_identity_hits_requiring_review` means a user asset needs attention;
`apply` will stop before modifying the profile. The module does not rewrite a
personal skill or custom configuration merely to make an audit return zero.

`private-state.json` temporarily contains the identity baseline, original source
fingerprints and Keychain selectors. The operation directory is private (`0700`),
and the state file is `0600`. Do not publish it. Preparation writes only to the
operation directory and does not reset the live account.

### 3. Apply only the reviewed, unchanged operation

```bash
python3 scripts/claude_local_account_cleanup.py apply \
  --operation-dir /path/to/cleanup-runs/account-switch \
  --execute
```

`--execute` distinguishes the destructive step from inspection and backup. It is
not a request for another conversational approval when the user already authorized
this reset.

Before writing, the module verifies the package again, compares source contents,
preserved assets and Keychain selectors with preparation, and rechecks processes
and source file metadata immediately before applying. A new login or a changed
conversation causes a stop; prepare a new operation after reviewing that change.

It reconstructs allowed cleanup paths from the selected home instead of trusting
arbitrary action paths in the saved state. JSON replacements are atomic. It
checks retained assets and remaining runtime/Keychain state after cleanup.

On a successful audit, it replaces the private state with a completion record and
post-cleanup fingerprints. Raw identity values, original account-bearing source
paths and Keychain account metadata are discarded. A completed operation cannot
be applied again to a newly signed-in account.

If a mutation fails, the state is marked `partial`, the verified package is kept,
and `failure-report.json` records the handoff. Stop and inspect with `audit`;
do not retry destructive steps blindly or start the new login while cleanup is
only partially complete. Finish only the remaining authorized, verified actions.

### 4. Audit and hand off for the new login

```bash
python3 scripts/claude_local_account_cleanup.py audit \
  --operation-dir /path/to/cleanup-runs/account-switch
```

Before completion, the audit can still use the private marker baseline. After
completion, the baseline has been discarded: the audit checks that the environment
is unchanged since the successful marker scan, that runtime paths have not
reappeared, and that the selected Keychain entries remain absent. Logging in again
will intentionally invalidate this pre-login audit; do not treat that as a reason
to reset the new account.

Report **zero matches for the known marker set in the stated scope**, not “no old
account features anywhere on the computer.” If no baseline markers were found,
say so. Symlinked personal assets are preserved without scanning their external
targets; `uninspected_symlink_targets` reports that limitation. Text matching does
not inspect image pixels or decode arbitrary nested binary formats.

`--skip-keychain` is available for isolated fixtures or an explicitly narrower
reset. It records `keychain_scope: explicitly-skipped`; never claim that credentials
were cleared in that mode. A custom `--home` requires this option and cannot touch
the real user's Keychain.

## Restore after the account switch

Ask the user to log into the new account, create a Code conversation, send one
short message to initialize a real transcript, then fully quit Desktop/CLI.

Keep the new account's login state. Snapshot it before importing. Extract only
the module-generated verified archive into private staging and use its `snapshot`
directory as both the explicit source app-support directory and source CLI-config
directory. Run the existing restore tool with `--no-registered-profiles`, a dry
run, and then `sync`. Use `--include-archived` when the user wants the archived
conversations included. Verify the target afterwards.

The generic `sync` command restores the indexes and their main transcripts.
Merge the rest of `snapshot/projects` and `supporting-assets` separately, without
replacing newer destination files. Never restore old global login configuration,
cookies, OAuth files, Safe Storage, or old user/machine identities.

## Lessons retained from the original cleanup

- A Code-session snapshot alone did not include file-edit history and all Desktop
  support files. Back up these additional sources before removing runtime state.
- Missing CLI credentials are different from successfully deleted credentials.
  Check the actual Keychain and distinguish absence, deletion and inspection
  failure in the report. Do not interpret an access error as “not found.”
- Verifying an archive before deletion is necessary but insufficient if the live
  account changes afterwards. Compare the live source and Keychain immediately
  before mutation as well.
- Source-copy equality and redacted-copy integrity are different checks. The
  redacted package needs its own hashes and semantic session-link validation.
- An old expanded backup copy once stalled in `readdir`, `stat`, reads and unlink
  operations. Its replacement archive had already been verified. macOS
  `NSFileCoordinator.coordinate(writingItemAt:options:.forDeleting)` with
  `FileManager.removeItem` completed deletion of that **task-generated copy**.
  The cause of the filesystem wait was not established. Record this as a bounded
  recovery method, not as evidence of disk corruption or a general deletion rule.
- Before using coordinated deletion, establish ownership of the exact generated
  directory and verify its replacement outside that directory. Stop the stalled
  task-owned worker first. Never expand deletion to the home directory, profile
  root, user repository, or an unrelated backup. Recheck that the directory stays
  absent afterwards. The module does not automatically prune independent backups.

## Development validation

```bash
python3 -m unittest discover -s tests -v
```

Cleanup tests use temporary homes and a fake Keychain. They cover stale or corrupt
backups, changed/new sessions, new logins, Keychain changes, preservation of unknown
assets and plugin installations, symlink boundaries, partial failures, refusing
repeat cleanup, and the absence of plaintext markers in successful operation state.
The real Keychain adapter is tested with mocked metadata responses; tests do not
perform a live account reset.
