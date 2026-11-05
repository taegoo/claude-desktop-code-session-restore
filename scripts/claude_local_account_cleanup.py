#!/usr/bin/env python3
"""Verified, explicitly invoked reset of the default macOS Claude account profile.

No cleanup runs on import. Tests use temporary homes and a fake Keychain backend.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import claude_desktop_code_session_restore as restore


class CleanupError(RuntimeError):
    pass


# Positive lists: new or unfamiliar files are preserved and reported, never
# classified as disposable merely because they are not a known user asset.
CLI_RUNTIME = {
    'projects', 'file-history', 'session-env', 'sessions', 'shell-snapshots',
    'cache', 'telemetry', 'debug', 'backups', 'history.jsonl', 'todos', 'tasks',
    'plans', 'bashes', 'stats-cache.json', 'statsig', 'downloads', 'paste-cache',
    '.claude.json', '.last-cleanup', '.credentials.json', 'remote-settings.json',
    'policy-limits.json.stamp.json', 'state',
}
APP_RUNTIME = {
    'Cache', 'Code Cache', 'Cookies', 'Cookies-journal', 'Crashpad', 'DIPS',
    'DIPS-journal', 'DawnGraphiteCache', 'DawnWebGPUCache', 'GPUCache',
    'GPUPersistentCache', 'GraphiteDawnCache', 'IndexedDB', 'Local State',
    'Local Storage', 'Network Persistent State', 'Partitions', 'Preferences',
    'Session Storage', 'Shared Dictionary', 'SharedStorage', 'SharedStorage-journal',
    'TransportSecurity', 'Trust Tokens', 'Trust Tokens-journal', 'WebStorage',
    'VideoDecodeStats', 'ant-device-registry.json', 'ant-did',
    'ant-device-key-generation.json', 'buddy-tokens.json', 'ccd-ids.json',
    'blob_storage', 'claude-code-sessions', 'local-agent-mode-sessions',
    'config.json.journal', 'cowork-enabled-cli-ops.json',
    'declarative_performance_observer.db', 'declarative_performance_observer.db-journal',
    'extensions-blocklist.json', 'fcache', 'git-shadow', 'git-worktrees.json',
    'mcp-user-tool-toggles.json', 'plan-usage-history.json', 'remote-control-state.json',
    'scratch-workspaces', 'sentry', 'shared_proto_db', 'spaces-present',
    'ssh-launch-preconnect.json', 'ssh-remembered-passwords.json',
    'ssh-remote-server-state.json', 'vm-support-probe.json', 'bridge-pointer.json',
    'bridge-state.json', 'ccd-session-secrets', 'cowork-clientdata-cache.json',
    'cowork-gb-cache.json', 'cowork-plugin-mcp-shadow.json',
    'cowork-policy-limits-cache.json', 'cowork_account_settings.json',
    'ccd-session-presets.json', 'side-session-notes', 'window-state.json',
}
EXTERNAL = (
    'Library/Caches/claude-cli-nodejs',
    'Library/Caches/com.anthropic.claudefordesktop',
    'Library/Caches/com.anthropic.claudefordesktop.ShipIt',
    'Library/Logs/Claude',
    'Library/HTTPStorages/com.anthropic.claudefordesktop',
    'Library/Saved Application State/com.anthropic.claudefordesktop.savedState',
    'Library/WebKit/com.anthropic.claudefordesktop',
    'Library/Preferences/com.anthropic.claudefordesktop.plist',
    '.cache/claude-cli-nodejs',
)
CLI_SUPPORT = ('file-history', 'plans', 'tasks', 'todos', 'downloads', 'history.jsonl')
APP_SUPPORT = ('git-shadow', 'git-worktrees.json', 'side-session-notes',
               'local-agent-mode-sessions', 'ccd-session-presets.json', 'scratch-workspaces')
STRIP_INDEX = {
    'envScopeId', 'startedFromEnvironmentId', 'bridgeSessionIds',
    'sessionPermissionUpdates', 'alwaysAllowedReasons', 'enabledMcpTools',
    'remoteMcpServersConfig', 'remoteControlAutoEligible', 'remoteControlUserEnabled',
    'sshRemoteProcessId', 'sshReattach',
}
IDENTITY_KEY = re.compile(
    r'^(userID|machineID|accountUuid|accountId|ownerAccountId|lastKnownAccountUuid|'
    r'organizationUuid|organizationId|workspaceId|emailAddress|telemetrySalt|'
    r'deviceId|deviceUuid|installationId)$', re.I)
UUID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', re.I)
KEYCHAIN_SERVICE = re.compile(r'^(Claude Safe Storage|Claude Code-credentials)$')
SECRET_FILES = {'.credentials.json', 'credentials.json', 'oauth.json', 'oauth_creds.json',
                'ccd-session-secrets', 'daemon.token'}
SCOPE = ('Default local Claude profile and explicitly listed caches/Keychain services. '
         'Other profiles, independent backups, browser history, OS snapshots, remote '
         'machines, system hardware identifiers and forensic erasure are excluded.')
CREDENTIAL_ENV = ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CODE_OAUTH_TOKEN')


@dataclass(frozen=True)
class Layout:
    home: Path

    @property
    def cli(self):
        return self.home / '.claude'

    @property
    def app(self):
        return self.home / 'Library/Application Support/Claude'

    @property
    def configs(self):
        return (self.home / '.claude.json', self.app / 'config.json',
                self.app / 'claude_desktop_config.json')


def safe_path(home: Path, path: Path) -> None:
    try:
        parts = path.relative_to(home).parts
    except ValueError as exc:
        raise CleanupError('Path escaped the selected home.') from exc
    current = home
    for part in parts:
        if part in ('..', '.'):
            raise CleanupError('Unsafe relative path.')
        current /= part
        if current.is_symlink():
            raise CleanupError('Symlink in a cleanup or backup path; inspect it manually.')


def existing(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def targets(layout: Layout) -> list[Path]:
    paths = [layout.cli / n for n in CLI_RUNTIME] + [layout.app / n for n in APP_RUNTIME]
    # Plugin installations are user assets; only the observed disposable cache is listed.
    paths += [layout.cli / 'plugins/plugin-directory-cache-v2.json']
    paths += [layout.home / n for n in EXTERNAL]
    paths += list(layout.home.glob('.claude.json.*'))
    result = sorted(p for p in paths if existing(p))
    for p in result:
        safe_path(layout.home, p)
        if p in (layout.home, layout.cli, layout.app):
            raise CleanupError('Refusing whole-home or whole-profile deletion.')
    return result


def assert_default_profile(layout: Layout) -> None:
    for p in (layout.cli, layout.app, *layout.configs):
        safe_path(layout.home, p)
    configured = os.environ.get('CLAUDE_CONFIG_DIR')
    if configured and Path(configured).expanduser().resolve() != layout.cli:
        raise CleanupError('Non-default CLAUDE_CONFIG_DIR is unsupported by this cleanup module.')
    parent = layout.app.parent
    if parent.exists():
        others = [p for p in parent.glob('Claude*') if p != layout.app and p.is_dir()
                  and any(existing(p / n) for n in ('config.json', 'Cookies', 'claude-code-sessions'))]
        if others:
            raise CleanupError('Other Desktop profiles exist; shared Safe Storage needs a separate review.')
    if existing(layout.app / 'vm_bundles'):
        raise CleanupError('Cowork VM state is outside this module; review it before resetting the profile.')


def credential_environment_names(layout: Layout) -> list[str]:
    found = {name for name in CREDENTIAL_ENV if os.environ.get(name)}
    if layout.home == Path.home().resolve():
        for name in CREDENTIAL_ENV:
            result = subprocess.run(['launchctl', 'getenv', name], capture_output=True, timeout=10)
            if result.returncode not in (0, 1):
                raise CleanupError('Cannot inspect the launch environment.')
            if result.stdout.strip():
                found.add(name)
    return sorted(found)


def assert_no_environment_credentials(layout: Layout) -> None:
    if credential_environment_names(layout):
        raise CleanupError('Credential environment variables are set; review their ownership and unset old values first.')


def regular_files(root: Path):
    if not existing(root):
        return
    if root.is_symlink():
        raise CleanupError('Refusing to follow a source symlink.')
    if root.is_file():
        yield root
    elif root.is_dir():
        for p in sorted(root.rglob('*')):
            if p.is_symlink():
                raise CleanupError('Refusing to follow a source symlink.')
            if p.is_file():
                yield p
            elif not p.is_dir():
                raise CleanupError('Non-regular source file.')
    else:
        raise CleanupError('Non-regular source root.')


def fingerprint(layout: Layout, paths: list[Path]) -> dict:
    result = {}
    for root in paths:
        safe_path(layout.home, root)
        result[root.relative_to(layout.home).as_posix()] = {'kind': 'directory' if root.is_dir() else 'file'}
        for p in regular_files(root):
            before = p.stat()
            digest = restore.sha256(p)
            after = p.stat()
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise CleanupError('Source changed while hashing.')
            result[p.relative_to(layout.home).as_posix()] = {
                'size': before.st_size, 'sha256': digest, 'mtime_ns': before.st_mtime_ns}
    return result


def baseline_stats_match(layout: Layout, paths: list[Path], baseline: dict) -> bool:
    actual = {}
    for root in paths:
        safe_path(layout.home, root)
        actual[root.relative_to(layout.home).as_posix()] = {'kind': 'directory' if root.is_dir() else 'file'}
        for p in regular_files(root):
            stat = p.stat()
            actual[p.relative_to(layout.home).as_posix()] = {'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns}
    expected = {key: {k: v for k, v in item.items() if k != 'sha256'} for key, item in baseline.items()}
    return actual == expected


def read_object(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return restore.load_json(path)
    except (OSError, ValueError) as exc:
        raise CleanupError('Unreadable account configuration; resolve it before cleanup.') from exc


def collect_identities(layout: Layout) -> list[str]:
    values = set()

    def walk(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if IDENTITY_KEY.fullmatch(key) and isinstance(child, str) and len(child) >= 8:
                    values.add(child)
                # UUIDs are collected as keys only in explicit per-account maps.
                if 'byaccount' in key.lower() and isinstance(child, dict):
                    values.update(k for k in child if UUID.fullmatch(k))
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    configs = list(layout.configs) + [layout.cli / '.claude.json',
        layout.app / 'cowork-enabled-cli-ops.json', layout.app / 'remote-control-state.json']
    configs += list(layout.home.glob('.claude.json.*'))
    if (layout.cli / 'backups').exists():
        configs += [p for p in (layout.cli / 'backups').iterdir() if p.is_file()]
    for p in configs:
        safe_path(layout.home, p)
        walk(read_object(p))
    for name in ('ccd-ids.json', 'ant-device-registry.json'):
        path = layout.app / name
        safe_path(layout.home, path)
        for key, value in read_object(path).items():
            if UUID.fullmatch(key):
                values.add(key)
            if isinstance(value, str) and len(value) >= 8:
                values.add(value)
    device = layout.app / 'ant-did'
    safe_path(layout.home, device)
    if device.exists():
        values.add(device.read_text().strip())
    for name in ('claude-code-sessions', 'local-agent-mode-sessions'):
        root = layout.app / name
        if root.exists():
            for account in root.iterdir():
                if UUID.fullmatch(account.name):
                    values.add(account.name)
                if account.is_dir() and not account.is_symlink():
                    values.update(p.name for p in account.iterdir() if UUID.fullmatch(p.name))
    return sorted(v for v in values if len(v) >= 8)


class Scrubber:
    def __init__(self, markers: list[str]):
        keys = sorted({v.lower().encode() for v in markers if len(v) >= 8}, key=lambda x: (-len(x), x))
        self.mapping = {v: f'identity-redacted-{i:03d}'.encode() for i, v in enumerate(keys, 1)}
        self.pattern = re.compile(b'|'.join(re.escape(v) for v in keys), re.I) if keys else None

    def contains(self, data: bytes) -> bool:
        if not self.mapping:
            return False
        lowered = data.lower()
        return any(v in lowered for v in self.mapping)

    def replace(self, data: bytes) -> bytes:
        if not self.contains(data):
            return data
        return self.pattern.sub(lambda m: self.mapping[m.group().lower()], data)

    def text(self, text: str) -> str:
        return self.replace(text.encode()).decode()


def sanitize_config(obj, scrubber: Scrubber):
    if isinstance(obj, dict):
        result = {}
        for key, value in obj.items():
            if (IDENTITY_KEY.fullmatch(key) or 'byaccount' in key.lower()
                    or key == 'remoteToolsDeviceName' or scrubber.contains(key.encode())):
                continue
            child = sanitize_config(value, scrubber)
            if child is not None:
                result[key] = child
        return result
    if isinstance(obj, list):
        return [child for value in obj if (child := sanitize_config(value, scrubber)) is not None]
    if isinstance(obj, str) and scrubber.contains(obj.encode()):
        return None
    return obj


class MacKeychain:
    scope = 'known-Claude-services'

    def run(self, args, absent_ok=False):
        result = subprocess.run(['security', *args], capture_output=True, text=True, timeout=30)
        if result.returncode and not (absent_ok and result.returncode == 44):
            raise CleanupError('Keychain operation failed; no credential values were requested.')
        return result

    def list_items(self) -> list[dict]:
        output = self.run(['list-keychains', '-d', 'user']).stdout
        paths = re.findall(r'"([^"\n]+)"', output)
        if not paths:
            raise CleanupError('Cannot enumerate user Keychains.')
        items = []
        for path in paths:
            # No -d, -g or -w: metadata only, never passwords.
            output = self.run(['dump-keychain', path]).stdout
            for block in re.split(r'(?=keychain: )', output):
                service = re.search(r'"svce"<blob>="([^"\n]+)"', block)
                if (service and service.group(1).lower().startswith(('claude code', 'claude safe storage'))
                        and not KEYCHAIN_SERVICE.fullmatch(service.group(1))):
                    raise CleanupError('Custom Claude credential service found; review its profile separately.')
                if not service or not KEYCHAIN_SERVICE.fullmatch(service.group(1)):
                    continue
                account = re.search(r'"acct"<blob>="([^"\n]*)"', block)
                if 'class: "genp"' not in block or not account:
                    raise CleanupError('A Claude Keychain item needs manual metadata review.')
                items.append({'keychain': path, 'service': service.group(1), 'account': account.group(1)})
        return sorted(items, key=lambda x: (x['keychain'], x['service'], x['account']))

    def delete(self, item: dict) -> None:
        if not KEYCHAIN_SERVICE.fullmatch(item['service']):
            raise CleanupError('Refusing an unrelated Keychain service.')
        self.run(['delete-generic-password', '-s', item['service'], '-a', item['account'], item['keychain']], absent_ok=True)


class SkippedKeychain:
    scope = 'explicitly-skipped'

    def list_items(self):
        return []

    def delete(self, item):
        raise CleanupError('Keychain mutation is disabled.')


def operation_path(layout: Layout, raw: Path) -> Path:
    path = raw.expanduser().absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise CleanupError('Operation directory must not traverse symlinks.')
    path = path.resolve()
    forbidden = [layout.cli, layout.app, *targets(layout), *layout.configs]
    for target in forbidden:
        if restore.path_is_relative_to(path, target) or restore.path_is_relative_to(target, path):
            raise CleanupError('Operation directory must be outside all cleanup sources.')
    return path


def source_files(layout: Layout) -> dict[str, Path]:
    roots = [('snapshot/projects', layout.cli / 'projects'),
             ('snapshot/claude-code-sessions', layout.app / 'claude-code-sessions')]
    roots += [(f'supporting-assets/cli/{n}', layout.cli / n) for n in CLI_SUPPORT]
    roots += [(f'supporting-assets/desktop/{n}', layout.app / n) for n in APP_SUPPORT]
    files = {}
    for label, root in roots:
        safe_path(layout.home, root)
        for p in regular_files(root):
            if any(part in SECRET_FILES or part.endswith('.key') for part in p.relative_to(root.parent).parts):
                raise CleanupError('Credential-like file found in restorable data; review it before cleanup.')
            rel = '' if p == root else '/' + p.relative_to(root).as_posix()
            files[label + rel] = p
    return files


def valid_member(name: str) -> bool:
    path = PurePosixPath(name)
    return bool(name) and not path.is_absolute() and '..' not in path.parts and '\\' not in name and str(path) == name


def put_member(tf: tarfile.TarFile, name: str, data: bytes) -> None:
    if not valid_member(name):
        raise CleanupError('Unsafe backup member name.')
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = 0o600
    tf.addfile(info, io.BytesIO(data))


def write_package(layout: Layout, destination: Path, scrubber: Scrubber) -> dict:
    manifest = {}
    snapshot_manifest = {}
    with tarfile.open(destination, 'w:gz', compresslevel=3) as tf:
        for name, path in source_files(layout).items():
            raw = path.read_bytes()
            data = scrubber.replace(raw)
            cleaned_name = scrubber.text(name)
            if data != raw:
                try:
                    data.decode('utf-8')
                except UnicodeError as exc:
                    raise CleanupError('Identity marker in a binary asset; manual redaction required.') from exc
            if name.startswith('snapshot/claude-code-sessions/') and path.name.startswith('local_') and path.suffix == '.json':
                original = json.loads(raw)
                record = json.loads(data)
                if not isinstance(original, dict) or not isinstance(record, dict):
                    raise CleanupError('Desktop index must be a JSON object.')
                if any(record.get(k) != original.get(k) for k in ('sessionId', 'cliSessionId')):
                    raise CleanupError('Identity redaction would change a conversation ID.')
                for key in STRIP_INDEX:
                    record.pop(key, None)
                record['permissionMode'] = 'ask'
                data = (json.dumps(record, ensure_ascii=False, indent=2) + '\n').encode()
            if cleaned_name in manifest:
                raise CleanupError('Identity redaction caused a filename collision.')
            put_member(tf, cleaned_name, data)
            item = {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
            manifest[cleaned_name] = item
            if cleaned_name.startswith('snapshot/'):
                snapshot_manifest[cleaned_name[len('snapshot/'):]] = item
        data = (json.dumps({'format_version': 1, 'tool_version': restore.VERSION,
                           'identity_redacted': True, 'files': snapshot_manifest}, indent=2) + '\n').encode()
        put_member(tf, 'snapshot/manifest.json', data)
        manifest['snapshot/manifest.json'] = {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        put_member(tf, 'PACKAGE-MANIFEST.json', json.dumps({'format_version': 1, 'files': manifest}).encode())
    return manifest


def verify_package(archive: Path, scrubber: Scrubber) -> dict:
    seen = {}
    expected = None
    nested = None
    indexes = collections.defaultdict(list)
    transcripts = {}
    lines = 0
    with tarfile.open(archive, 'r|gz') as tf:
        for member in tf:
            if not valid_member(member.name) or not member.isfile() or member.name in seen:
                raise CleanupError('Unsafe, duplicate, or non-regular package member.')
            data = tf.extractfile(member).read()
            if scrubber.contains(member.name.encode()) or scrubber.contains(data):
                raise CleanupError('Known identity marker remains in the package.')
            if member.name == 'PACKAGE-MANIFEST.json':
                if expected is not None:
                    raise CleanupError('Duplicate package manifest.')
                package = json.loads(data)
                if package.get('format_version') != 1:
                    raise CleanupError('Unsupported package manifest.')
                expected = package['files']
                continue
            seen[member.name] = {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
            path = PurePosixPath(member.name)
            if member.name == 'snapshot/manifest.json':
                nested = json.loads(data)
            if member.name.startswith('snapshot/claude-code-sessions/') and path.name.startswith('local_') and path.suffix == '.json':
                record = json.loads(data)
                index_dir = restore.IndexDir('source', 'source', Path(str(path.parent)), 'package')
                indexes[str(path.parent)].append(restore.SessionRecord(index_dir, Path(str(path)), record))
            if member.name.startswith('snapshot/projects/') and path.suffix == '.jsonl':
                own_id = False
                for line in data.splitlines():
                    if not line.strip():
                        continue
                    item = json.loads(line)
                    if not isinstance(item, dict):
                        raise CleanupError('Non-object JSONL record.')
                    own_id = own_id or item.get('sessionId') == path.stem
                    lines += 1
                if len(path.parts) == 4:
                    if not own_id:
                        raise CleanupError('Main transcript does not contain its own session ID.')
                    if path.stem in transcripts and transcripts[path.stem] != seen[member.name]['sha256']:
                        raise CleanupError('Conflicting main transcript copies.')
                    transcripts[path.stem] = seen[member.name]['sha256']
    if expected != seen:
        raise CleanupError('Package SHA-256 manifest mismatch.')
    snapshot_files = {k[len('snapshot/'):]: v for k, v in seen.items()
                      if k.startswith('snapshot/') and k != 'snapshot/manifest.json'}
    if not nested or nested.get('format_version') != 1 or nested.get('files') != snapshot_files:
        raise CleanupError('Snapshot manifest mismatch.')
    records = []
    for group in indexes.values():
        if restore.index_problems(group):
            raise CleanupError('Inconsistent index identities in package.')
        records.extend(group)
    if any(r.cli_session_id not in transcripts for r in records):
        raise CleanupError('Indexed transcript is missing from package.')
    return {'files_verified': len(seen), 'sessions': len(records),
            'active_sessions': sum(not r.is_archived for r in records),
            'archived_sessions': sum(r.is_archived for r in records), 'jsonl_lines': lines,
            'known_marker_count': len(scrubber.mapping), 'known_marker_hits': 0}


def retained_roots(layout: Layout, removal: list[Path]) -> list[Path]:
    result = []
    for root in (layout.cli, layout.app):
        if not root.exists():
            continue
        for p in root.iterdir():
            if p not in removal and p not in layout.configs:
                result.append(p)
    return sorted(result)


def retained_fingerprint(layout: Layout, paths: list[Path], exclude=()) -> dict:
    # User skills can legitimately be symlinks. Preserve them without following
    # targets outside the cleanup scope, and report that audit limitation.
    result = {}
    for root in paths:
        candidates = [root]
        if root.is_dir() and not root.is_symlink():
            candidates += sorted(root.rglob('*'))
        for p in candidates:
            if any(p == removed or removed in p.parents for removed in exclude):
                continue
            label = p.relative_to(layout.home).as_posix()
            if p.is_symlink():
                result[label] = {'symlink': os.readlink(p)}
            elif p.is_file():
                result[label] = {'sha256': restore.sha256(p), 'size': p.stat().st_size}
            elif p.is_dir():
                result[label] = {'kind': 'directory'}
    return result


def scan_known_markers(layout: Layout, scrubber: Scrubber, roots=None, exclude=()) -> dict:
    hits = checked = skipped_links = 0
    for root in (roots if roots is not None else (layout.cli, layout.app, layout.home / '.claude.json')):
        paths = [root] if root.is_file() else root.rglob('*') if root.is_dir() else []
        for p in paths:
            if any(p == removed or removed in p.parents for removed in exclude):
                continue
            if scrubber.contains(p.relative_to(layout.home).as_posix().encode()):
                hits += 1
            if p.is_symlink():
                skipped_links += 1
                if scrubber.contains(os.readlink(p).encode()):
                    hits += 1
                continue
            if not p.is_file():
                continue
            checked += 1
            overlap = max(map(len, scrubber.mapping), default=1) - 1
            tail = b''
            with p.open('rb') as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    data = tail + chunk
                    if scrubber.contains(data):
                        hits += 1
                        break
                    tail = data[-overlap:] if overlap else b''
    return {'files_checked': checked, 'known_marker_count': len(scrubber.mapping),
            'known_marker_hits': hits, 'uninspected_symlink_targets': skipped_links}


def scan(layout: Layout, keychain) -> dict:
    assert_default_profile(layout)
    scrubber = Scrubber(collect_identities(layout))
    removal = targets(layout)
    retained = retained_roots(layout, removal)
    return {'scope': SCOPE, 'cleanup_targets': [scrubber.text(p.relative_to(layout.home).as_posix()) for p in removal],
            'retained_top_level_entries': [scrubber.text(p.relative_to(layout.home).as_posix()) for p in retained],
            'known_identity_markers': len(scrubber.mapping), 'keychain_items': len(keychain.list_items()),
            'keychain_scope': keychain.scope, 'credential_environment_names': credential_environment_names(layout),
            'read_only': True}


def prepare(layout: Layout, operation: Path, keychain) -> dict:
    restore.assert_claude_not_running(False)
    assert_default_profile(layout)
    assert_no_environment_credentials(layout)
    operation = operation_path(layout, operation)
    if operation.exists():
        raise CleanupError('Use a new operation directory; existing backups are never replaced.')
    removal = targets(layout)
    configs = [p for p in layout.configs if p.exists()]
    before = fingerprint(layout, removal + configs)
    retained = retained_roots(layout, removal)
    preserved = retained_fingerprint(layout, retained, removal)
    markers = collect_identities(layout)
    scrubber = Scrubber(markers)
    retained_audit = scan_known_markers(layout, scrubber, retained, removal)
    items = keychain.list_items()
    operation.mkdir(parents=True, mode=0o700)
    try:
        temporary = operation / 'restore.partial.tar.gz'
        write_package(layout, temporary, scrubber)
        verification = verify_package(temporary, scrubber)
        if before != fingerprint(layout, targets(layout) + [p for p in layout.configs if p.exists()]):
            raise CleanupError('Source changed while preparing the backup; cleanup has not run.')
        if preserved != retained_fingerprint(layout, retained_roots(layout, targets(layout)), removal):
            raise CleanupError('Preserved user assets changed during backup.')
        if items != keychain.list_items():
            raise CleanupError('Keychain changed during backup.')
        temporary.rename(operation / 'restore.tar.gz')
        state = {'format_version': 1, 'status': 'prepared', 'home': str(layout.home),
                 'version': restore.VERSION, 'markers': markers, 'keychain_items': items,
                 'keychain_scope': keychain.scope, 'baseline': before, 'preserved': preserved,
                 'archive_sha256': restore.sha256(operation / 'restore.tar.gz')}
        restore.save_json(operation / 'private-state.json', state)
        report = {**verification, 'status': 'prepared', 'scope': SCOPE, 'keychain_scope': keychain.scope,
                  'archive_sha256': state['archive_sha256'], 'cleanup_target_count': len(removal),
                  'retained_identity_hits_requiring_review': retained_audit['known_marker_hits']}
        restore.save_json(operation / 'prepare-report.json', report)
        return report
    except BaseException:
        (operation / 'restore.partial.tar.gz').unlink(missing_ok=True)
        raise


def load_state(layout: Layout, operation: Path) -> tuple[Path, dict]:
    operation = operation_path(layout, operation)
    for name in ('private-state.json', 'restore.tar.gz'):
        if (operation / name).is_symlink():
            raise CleanupError('Operation files must not be symlinks.')
    state = read_object(operation / 'private-state.json')
    if state.get('format_version') != 1 or state.get('home') != str(layout.home):
        raise CleanupError('Operation belongs to another home or has invalid state.')
    return operation, state


def audit(layout: Layout, operation: Path, keychain) -> dict:
    operation, state = load_state(layout, operation)
    if state.get('keychain_scope') != keychain.scope:
        raise CleanupError('Keychain scope differs from the prepared operation.')
    removal = targets(layout)
    keys = read_object(layout.home / '.claude.json')
    report = {'status': state.get('status'), 'scope': SCOPE, 'remaining_runtime_roots': len(removal),
              'remaining_keychain_items': len(keychain.list_items()), 'keychain_scope': keychain.scope,
              'global_identity_fields_present': any(IDENTITY_KEY.fullmatch(k) or k == 'oauthAccount' for k in keys)}
    if state.get('status') == 'complete':
        current = retained_fingerprint(layout, retained_roots(layout, []) + [p for p in layout.configs if p.exists()])
        report['unchanged_since_verified_cleanup'] = current == state.get('post_cleanup_fingerprint')
        report['known_marker_scan_at_completion'] = read_object(operation / 'cleanup-report.json').get('known_marker_hits')
        report['identity_baseline_discarded'] = True
        report['ok'] = (not removal and report['remaining_keychain_items'] == 0
                        and not report['global_identity_fields_present'] and report['unchanged_since_verified_cleanup'])
    else:
        report.update(scan_known_markers(layout, Scrubber(state.get('markers', []))))
        report['ok'] = False
    return report


def apply(layout: Layout, operation: Path, keychain, execute: bool = False) -> dict:
    if not execute:
        raise CleanupError('apply requires --execute; scan and prepare do not reset the live profile.')
    restore.assert_claude_not_running(False)
    assert_default_profile(layout)
    assert_no_environment_credentials(layout)
    operation, state = load_state(layout, operation)
    if state.get('status') != 'prepared':
        raise CleanupError('Operation is not prepared; never rerun cleanup after a new login.')
    if state.get('keychain_scope') != keychain.scope or state.get('keychain_items') != keychain.list_items():
        raise CleanupError('Keychain scope or items changed; no cleanup performed.')
    if restore.sha256(operation / 'restore.tar.gz') != state.get('archive_sha256'):
        raise CleanupError('Verified backup changed; no cleanup performed.')
    scrubber = Scrubber(state['markers'])
    verify_package(operation / 'restore.tar.gz', scrubber)
    removal = targets(layout)
    if state['baseline'] != fingerprint(layout, removal + [p for p in layout.configs if p.exists()]):
        raise CleanupError('Live profile changed since prepare; no cleanup performed.')
    preserved_roots = retained_roots(layout, removal)
    if state['preserved'] != retained_fingerprint(layout, preserved_roots, removal):
        raise CleanupError('Preserved user assets changed since prepare.')
    if scan_known_markers(layout, scrubber, preserved_roots, removal)['known_marker_hits']:
        raise CleanupError('Known identity marker in a preserved user asset; review it before cleanup.')
    # Build replacements before any mutation, so malformed JSON cannot cause a partial reset.
    cli = read_object(layout.configs[0])
    keep_cli = {'mcpServers', 'theme', 'preferredNotifChannel', 'autoConnectIde', 'editorMode', 'verbose'}
    replacements = {
        layout.configs[0]: sanitize_config({k: v for k, v in cli.items() if k in keep_cli}, scrubber),
        layout.configs[1]: {k: v for k, v in read_object(layout.configs[1]).items() if k in {'locale', 'userThemeMode'}},
        layout.configs[2]: sanitize_config(read_object(layout.configs[2]), scrubber),
    }
    restore.assert_claude_not_running(False)
    assert_no_environment_credentials(layout)
    if state['keychain_items'] != keychain.list_items():
        raise CleanupError('Keychain changed immediately before cleanup.')
    if not baseline_stats_match(layout, targets(layout) + [p for p in layout.configs if p.exists()], state['baseline']):
        raise CleanupError('Profile changed immediately before cleanup.')
    state['status'] = 'applying'
    restore.save_json(operation / 'private-state.json', state)
    try:
        for path, data in replacements.items():
            safe_path(layout.home, path)
            restore.save_json(path, data)
        for path in removal:
            safe_path(layout.home, path)
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()
        # Flush the preference domain through its native API on the real home only.
        if layout.home == Path.home().resolve():
            result = subprocess.run(['defaults', 'delete', 'com.anthropic.claudefordesktop'],
                                    capture_output=True, timeout=30)
            if result.returncode and (layout.home / EXTERNAL[7]).exists():
                raise CleanupError('Native Desktop preference reset failed.')
        for item in state['keychain_items']:
            keychain.delete(item)
        if state['preserved'] != retained_fingerprint(layout, preserved_roots, removal):
            raise CleanupError('Preserved user assets changed during cleanup.')
        report = scan_known_markers(layout, scrubber)
        if report['known_marker_hits'] or targets(layout) or keychain.list_items():
            raise CleanupError('Cleanup audit found remaining state; inspect the partial operation.')
        report.update(status='complete', scope=SCOPE, keychain_scope=keychain.scope,
                      keychain_items_deleted=len(state['keychain_items']), removed_runtime_roots=len(removal),
                      archive_sha256=state['archive_sha256'],
                      completed_at=dt.datetime.now(dt.timezone.utc).isoformat(), new_login_required=True)
        restore.save_json(operation / 'cleanup-report.json', report)
        # Raw markers, old account-bearing paths and Keychain account metadata are
        # retained only until the successful audit, then replaced by clean state.
        completed = {'format_version': 1, 'status': 'complete', 'home': str(layout.home),
                     'archive_sha256': state['archive_sha256'], 'keychain_scope': keychain.scope,
                     'post_cleanup_fingerprint': retained_fingerprint(layout,
                         retained_roots(layout, []) + [p for p in layout.configs if p.exists()])}
        restore.save_json(operation / 'private-state.json', completed)
        return report
    except BaseException:
        state['status'] = 'partial'
        restore.save_json(operation / 'private-state.json', state)
        restore.save_json(operation / 'failure-report.json', {
            'status': 'partial', 'scope': SCOPE,
            'action': 'Stop and audit. The verified restore package is preserved. Do not log in or retry apply blindly.'})
        raise


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', default=str(Path.home()), help='Default-profile home; custom roots require --skip-keychain.')
    parser.add_argument('--skip-keychain', action='store_true', help='Explicitly exclude Keychain operations and report the exclusion.')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('scan', help='Read-only list of known cleanup targets and preserved entries.')
    for name in ('prepare', 'apply', 'audit'):
        sub = commands.add_parser(name)
        sub.add_argument('--operation-dir', required=True, type=Path)
        if name == 'apply':
            sub.add_argument('--execute', action='store_true')
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if sys.platform != 'darwin':
        raise SystemExit('Local account cleanup is supported only on macOS.')
    layout = Layout(Path(args.home).expanduser().resolve())
    if layout.home != Path.home().resolve() and not args.skip_keychain:
        raise SystemExit('A custom home cannot use the real user Keychain; pass --skip-keychain.')
    keychain = SkippedKeychain() if args.skip_keychain else MacKeychain()
    try:
        if args.command == 'scan':
            report = scan(layout, keychain)
        elif args.command == 'prepare':
            report = prepare(layout, args.operation_dir, keychain)
        elif args.command == 'apply':
            report = apply(layout, args.operation_dir, keychain, args.execute)
        else:
            report = audit(layout, args.operation_dir, keychain)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if args.command == 'audit' and not report['ok'] else 0
    except (CleanupError, OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as exc:
        # OS errors may contain private filenames; do not echo exception arguments.
        message = str(exc) if isinstance(exc, CleanupError) else type(exc).__name__
        print(f'cleanup stopped: {message}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
