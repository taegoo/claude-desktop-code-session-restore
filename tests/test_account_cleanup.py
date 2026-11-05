import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import claude_local_account_cleanup as cleanup


class FakeKeychain:
    scope = 'fake-selected-Claude-services'

    def __init__(self):
        self.items = [{'keychain': 'fake-login', 'service': 'Claude Safe Storage', 'account': 'fake-user'}]
        self.deleted = []

    def list_items(self):
        return copy.deepcopy(self.items)

    def delete(self, item):
        self.items.remove(item)
        self.deleted.append(item)


class AccountCleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name).resolve()
        self.home = root / 'home'
        self.home.mkdir()
        self.layout = cleanup.Layout(self.home)
        self.op = root / 'operation'
        self.keys = FakeKeychain()
        self.account = str(uuid.uuid4())
        self.organization = str(uuid.uuid4())
        self.marker = 'old-user-marker-for-fixtures'
        self.index = self.layout.app / 'claude-code-sessions' / self.account / self.organization
        self.write_json(self.index / 'local_example.json', {
            'sessionId': 'local_example', 'cliSessionId': 'cli-example', 'cwd': '/project',
            'isArchived': False, 'envScopeId': self.organization, 'lastAssistantCliSessionId': 'cli-example',
            'permissionMode': 'bypassPermissions',
        })
        self.transcript = self.layout.cli / 'projects/-project/cli-example.jsonl'
        self.write(self.transcript, json.dumps({'type': 'user', 'sessionId': 'cli-example',
                                             'message': self.marker, 'cwd': '/project'}) + '\n')
        self.write_json(self.home / '.claude.json', {
            'userID': self.marker, 'machineID': 'old-machine-marker-fixture',
            'oauthAccount': {'accountUuid': self.account, 'organizationUuid': self.organization,
                             'emailAddress': 'old-account@example.invalid'},
            'mcpServers': {'example': {'command': 'example-command'}},
        })
        self.write_json(self.layout.app / 'config.json', {'lastKnownAccountUuid': self.account, 'locale': 'en-US'})
        self.write_json(self.layout.app / 'claude_desktop_config.json', {
            'preferences': {'bypassPermissionsOptInByAccount': {self.account: True}, 'theme': 'dark'}})
        self.write(self.layout.cli / 'file-history/example/file-version', 'valuable edit history')
        self.write(self.layout.cli / 'skills/personal/SKILL.md', 'Personal user skill')
        self.write(self.layout.cli / 'unknown-user-data/note.txt', 'keep me')
        self.write(self.layout.app / 'unrecognized-state/custom.txt', 'preserve unknown data')
        self.write(self.layout.app / 'Cookies', 'old encrypted login state')
        self.write(self.home / 'Library/Caches/claude-cli-nodejs/log.txt', 'regenerable log')
        self.write(self.layout.cli / 'plugins/plugin-directory-cache-v2.json', '{}')
        self.write(self.layout.cli / 'plugins/installed_plugins.json', '{"plugins":{}}')
        self.write(self.layout.cli / 'backups/old.json', '{"userID":"old-user-marker-for-fixtures"}')
        self.write(self.home / '.claude.json.backup', '{"userID":"old-user-marker-for-fixtures"}')
        guard = patch.object(cleanup.restore, 'assert_claude_not_running')
        self.guard = guard.start()
        self.addCleanup(guard.stop)
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def write_json(self, path, obj):
        self.write(path, json.dumps(obj))

    def prepare(self):
        return cleanup.prepare(self.layout, self.op, self.keys)

    def apply(self):
        return cleanup.apply(self.layout, self.op, self.keys, execute=True)

    def tree_bytes(self):
        return {str(p.relative_to(self.home)): p.read_bytes() for p in self.home.rglob('*') if p.is_file()}

    def test_scan_is_read_only_and_hides_identifiers(self):
        before = self.tree_bytes()
        result = cleanup.scan(self.layout, self.keys)
        self.assertTrue(result['read_only'])
        self.assertEqual(before, self.tree_bytes())
        self.assertFalse(self.op.exists())
        self.assertNotIn(self.marker, json.dumps(result))
        self.assertNotIn(self.account, json.dumps(result))
        self.assertEqual([], self.keys.deleted)

    def test_prepare_preserves_live_data_and_builds_redacted_package(self):
        before = self.tree_bytes()
        result = self.prepare()
        self.assertEqual(before, self.tree_bytes())
        self.assertEqual(1, result['sessions'])
        self.assertEqual(0, result['known_marker_hits'])
        with tarfile.open(self.op / 'restore.tar.gz') as tf:
            names = tf.getnames()
            self.assertTrue(any('supporting-assets/cli/file-history' in n for n in names))
            self.assertFalse(any('Cookies' in n or n.endswith('/config.json') for n in names))
            for item in tf:
                data = tf.extractfile(item).read()
                self.assertNotIn(self.marker.encode(), data)
                self.assertNotIn(self.account.encode(), data)
                self.assertNotIn(self.account, item.name)
                if item.name.endswith('local_example.json'):
                    record = json.loads(data)
                    self.assertNotIn('envScopeId', record)
                    self.assertEqual('ask', record['permissionMode'])
                    self.assertEqual('cli-example', record['lastAssistantCliSessionId'])
        self.assertEqual(0o700, self.op.stat().st_mode & 0o777)
        self.assertEqual(0o600, (self.op / 'private-state.json').stat().st_mode & 0o777)

    def test_apply_requires_execute(self):
        self.prepare()
        with self.assertRaises(cleanup.CleanupError):
            cleanup.apply(self.layout, self.op, self.keys)
        self.assertTrue(self.transcript.exists())
        self.assertEqual([], self.keys.deleted)

    def test_end_to_end_reset_preserves_assets_and_forgets_identity_baseline(self):
        self.prepare()
        result = self.apply()
        self.assertEqual('complete', result['status'])
        self.assertFalse(self.transcript.exists())
        self.assertFalse((self.layout.app / 'Cookies').exists())
        self.assertFalse((self.home / '.claude.json.backup').exists())
        self.assertEqual({'mcpServers': {'example': {'command': 'example-command'}}},
                         json.loads((self.home / '.claude.json').read_text()))
        self.assertTrue((self.layout.cli / 'skills/personal/SKILL.md').exists())
        self.assertTrue((self.layout.cli / 'unknown-user-data/note.txt').exists())
        self.assertTrue((self.layout.app / 'unrecognized-state/custom.txt').exists())
        self.assertTrue((self.layout.cli / 'plugins/installed_plugins.json').exists())
        self.assertFalse((self.layout.cli / 'plugins/plugin-directory-cache-v2.json').exists())
        self.assertEqual(1, len(self.keys.deleted))
        self.assertNotIn(self.marker, (self.op / 'private-state.json').read_text())
        self.assertNotIn(self.account, (self.op / 'private-state.json').read_text())
        self.assertTrue(cleanup.audit(self.layout, self.op, self.keys)['ok'])

    def test_changed_transcript_refuses_cleanup(self):
        self.prepare()
        self.transcript.write_text(self.transcript.read_text() + '{"sessionId":"cli-example"}\n')
        with self.assertRaises(cleanup.CleanupError):
            self.apply()
        self.assertTrue((self.layout.app / 'Cookies').exists())
        self.assertEqual([], self.keys.deleted)

    def test_new_file_after_prepare_refuses_cleanup(self):
        self.prepare()
        self.write(self.layout.cli / 'projects/-project/new-session.jsonl', '{"sessionId":"new-session"}\n')
        with self.assertRaises(cleanup.CleanupError):
            self.apply()
        self.assertTrue(self.transcript.exists())

    def test_new_login_configuration_refuses_cleanup(self):
        self.prepare()
        self.write_json(self.home / '.claude.json', {'oauthAccount': {'accountUuid': str(uuid.uuid4())}})
        with self.assertRaises(cleanup.CleanupError):
            self.apply()
        self.assertTrue(self.transcript.exists())

    def test_changed_keychain_refuses_cleanup(self):
        self.prepare()
        self.keys.items[0]['account'] = 'new-login-user'
        with self.assertRaises(cleanup.CleanupError):
            self.apply()
        self.assertTrue(self.transcript.exists())

    def test_corrupt_backup_refuses_cleanup(self):
        self.prepare()
        (self.op / 'restore.tar.gz').write_bytes(b'corrupt')
        with self.assertRaises(cleanup.CleanupError):
            self.apply()
        self.assertTrue(self.transcript.exists())

    def test_changed_user_asset_refuses_cleanup(self):
        self.prepare()
        self.write(self.layout.cli / 'unknown-user-data/note.txt', 'changed')
        with self.assertRaises(cleanup.CleanupError):
            self.apply()
        self.assertTrue(self.transcript.exists())

    def test_tampered_action_path_is_not_executed(self):
        self.prepare()
        sentinel = self.home / 'never-delete.txt'
        sentinel.write_text('keep')
        state = json.loads((self.op / 'private-state.json').read_text())
        state['actions'] = [str(sentinel)]
        cleanup.restore.save_json(self.op / 'private-state.json', state)
        self.apply()
        self.assertEqual('keep', sentinel.read_text())

    def test_completed_cleanup_cannot_reset_new_account(self):
        self.prepare()
        self.apply()
        self.write_json(self.home / '.claude.json', {'userID': 'new-account-user-marker'})
        with self.assertRaises(cleanup.CleanupError):
            self.apply()
        self.assertIn('new-account-user-marker', (self.home / '.claude.json').read_text())
        self.assertFalse(cleanup.audit(self.layout, self.op, self.keys)['ok'])

    def test_partial_failure_is_recorded_and_not_retried_blindly(self):
        self.prepare()
        with patch.object(self.keys, 'delete', side_effect=cleanup.CleanupError('Keychain unavailable')):
            with self.assertRaises(cleanup.CleanupError):
                self.apply()
        state = json.loads((self.op / 'private-state.json').read_text())
        self.assertEqual('partial', state['status'])
        self.assertTrue((self.op / 'restore.tar.gz').exists())
        with self.assertRaises(cleanup.CleanupError):
            self.apply()
        self.assertFalse(cleanup.audit(self.layout, self.op, self.keys)['ok'])

    def test_other_desktop_profile_blocks_shared_keychain_reset(self):
        self.write_json(self.layout.app.parent / 'Claude-other/config.json', {})
        with self.assertRaises(cleanup.CleanupError):
            self.prepare()
        self.assertFalse(self.op.exists())

    def test_other_cli_config_env_blocks_reset(self):
        with patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': str(self.home / '.claude-other')}):
            with self.assertRaises(cleanup.CleanupError):
                self.prepare()

    def test_operation_inside_cleanup_tree_is_rejected(self):
        with self.assertRaises(cleanup.CleanupError):
            cleanup.prepare(self.layout, self.layout.cli / 'cache/operation', self.keys)

    def test_symlinked_cleanup_target_is_rejected(self):
        target = self.home / 'external'
        target.mkdir()
        (self.layout.cli / 'cache').symlink_to(target, target_is_directory=True)
        with self.assertRaises(cleanup.CleanupError):
            self.prepare()
        self.assertTrue(target.exists())

    def test_symlink_in_backup_tree_is_rejected(self):
        external = self.home / 'external.txt'
        external.write_text('private')
        (self.transcript.parent / 'linked.txt').symlink_to(external)
        with self.assertRaises(cleanup.CleanupError):
            self.prepare()
        self.assertTrue(external.exists())

    def test_private_operation_state_symlink_is_rejected(self):
        self.prepare()
        state = self.op / 'private-state.json'
        other = self.op / 'real-state.json'
        state.rename(other)
        state.symlink_to(other)
        with self.assertRaises(cleanup.CleanupError):
            self.apply()

    def test_personal_skill_symlink_is_preserved_and_disclosed(self):
        external = self.home / 'user-skill'
        external.mkdir()
        (self.layout.cli / 'skills/linked').symlink_to(external, target_is_directory=True)
        self.prepare()
        report = self.apply()
        self.assertTrue((self.layout.cli / 'skills/linked').is_symlink())
        self.assertEqual(1, report['uninspected_symlink_targets'])

    def test_identity_in_preserved_asset_is_not_silently_rewritten(self):
        self.write(self.layout.cli / 'unknown-user-data/note.txt', self.marker)
        self.prepare()
        with self.assertRaises(cleanup.CleanupError):
            self.apply()
        self.assertEqual(self.marker, (self.layout.cli / 'unknown-user-data/note.txt').read_text())
        self.assertEqual('prepared', json.loads((self.op / 'private-state.json').read_text())['status'])
        self.assertTrue((self.layout.app / 'Cookies').exists())

    def test_invalid_jsonl_prevents_cleanup_preparation(self):
        self.transcript.write_text('{broken}\n')
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse((self.op / 'private-state.json').exists())
        self.assertTrue((self.layout.app / 'Cookies').exists())

    def test_missing_transcript_prevents_preparation(self):
        self.transcript.unlink()
        with self.assertRaises(cleanup.CleanupError):
            self.prepare()

    def test_non_object_index_prevents_preparation(self):
        self.write_json(self.index / 'local_example.json', [])
        with self.assertRaises(cleanup.CleanupError):
            self.prepare()
        self.assertTrue(self.transcript.exists())

    def test_binary_identity_marker_requires_manual_redaction(self):
        binary = self.transcript.parent / 'attachment.bin'
        binary.write_bytes(b'\xff\x00' + self.marker.encode())
        with self.assertRaises(cleanup.CleanupError):
            self.prepare()
        self.assertTrue(binary.exists())

    def test_credential_file_in_supporting_data_is_refused(self):
        self.write(self.layout.cli / 'file-history/.credentials.json', '{"secret":"fixture"}')
        with self.assertRaises(cleanup.CleanupError):
            self.prepare()

    def test_no_identity_markers_does_not_corrupt_content(self):
        scrubber = cleanup.Scrubber([])
        self.assertEqual(b'unchanged', scrubber.replace(b'unchanged'))
        self.assertFalse(scrubber.contains(b'unchanged'))

    def test_snapshot_never_replaces_existing_operation(self):
        self.prepare()
        before = (self.op / 'restore.tar.gz').read_bytes()
        with self.assertRaises(cleanup.CleanupError):
            self.prepare()
        self.assertEqual(before, (self.op / 'restore.tar.gz').read_bytes())

    def test_live_process_blocks_prepare_and_apply(self):
        self.guard.side_effect = SystemExit('running')
        with self.assertRaises(SystemExit):
            self.prepare()
        self.guard.side_effect = None
        self.prepare()
        self.guard.side_effect = SystemExit('running')
        with self.assertRaises(SystemExit):
            self.apply()
        self.assertTrue(self.transcript.exists())

    def test_archive_path_traversal_is_rejected(self):
        archive = self.home / 'bad.tar.gz'
        with tarfile.open(archive, 'w:gz') as tf:
            item = tarfile.TarInfo('../outside')
            item.size = 1
            tf.addfile(item, io.BytesIO(b'x'))
        with self.assertRaises(cleanup.CleanupError):
            cleanup.verify_package(archive, cleanup.Scrubber([]))

    def test_keychain_scope_cannot_change_after_preparation(self):
        self.prepare()
        with self.assertRaises(cleanup.CleanupError):
            cleanup.apply(self.layout, self.op, cleanup.SkippedKeychain(), execute=True)
        self.assertTrue(self.transcript.exists())

    def test_writer_starting_during_preflight_blocks_mutation(self):
        self.prepare()
        self.guard.side_effect = [None, SystemExit('writer started')]
        with self.assertRaises(SystemExit):
            self.apply()
        self.assertTrue(self.transcript.exists())
        self.assertTrue((self.layout.app / 'Cookies').exists())

    def test_credential_environment_is_reported_without_values(self):
        with patch.dict(os.environ, {'CLAUDE_CODE_OAUTH_TOKEN': 'fixture-private-token'}):
            result = cleanup.scan(self.layout, self.keys)
            self.assertEqual(['CLAUDE_CODE_OAUTH_TOKEN'], result['credential_environment_names'])
            self.assertNotIn('fixture-private-token', json.dumps(result))
            with self.assertRaises(cleanup.CleanupError):
                self.prepare()

    def test_restorable_files_added_during_preparation_are_detected(self):
        original = cleanup.write_package

        def changed_source(*args):
            result = original(*args)
            self.write(self.transcript.parent / 'late.txt', 'new data')
            return result

        with patch.object(cleanup, 'write_package', side_effect=changed_source):
            with self.assertRaises(cleanup.CleanupError):
                self.prepare()
        self.assertFalse((self.op / 'private-state.json').exists())
        self.assertTrue(self.transcript.exists())

    def test_backup_write_failure_leaves_live_profile_unchanged(self):
        before = self.tree_bytes()
        with patch.object(cleanup, 'write_package', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.prepare()
        self.assertEqual(before, self.tree_bytes())
        self.assertFalse((self.op / 'private-state.json').exists())
        self.assertEqual([], self.keys.deleted)

    def test_fixture_workflow_never_invokes_real_keychain_or_preferences(self):
        with patch.object(cleanup.subprocess, 'run', side_effect=AssertionError('unexpected native command')):
            self.prepare()
            self.apply()
            self.assertTrue(cleanup.audit(self.layout, self.op, self.keys)['ok'])


class KeychainMetadataTests(unittest.TestCase):
    def test_metadata_only_and_exact_credential_selection(self):
        backend = cleanup.MacKeychain()
        listing = '"/fake/login.keychain-db"\n'
        dump = ('keychain: "/fake/login.keychain-db"\nclass: "genp"\n'
                '"svce"<blob>="Claude Safe Storage"\n"acct"<blob>="fake-user"\n'
                'keychain: "/fake/login.keychain-db"\nclass: "genp"\n'
                '"svce"<blob>="GitHub"\n"acct"<blob>="unrelated-user"\n')
        calls = []

        def run(args, **kwargs):
            calls.append(args)
            stdout = listing if args[1] == 'list-keychains' else dump if args[1] == 'dump-keychain' else ''
            return subprocess.CompletedProcess(args, 0, stdout, '')

        with patch.object(cleanup.subprocess, 'run', side_effect=run):
            items = backend.list_items()
            self.assertEqual(1, len(items))
            backend.delete(items[0])
        for args in calls:
            self.assertNotIn('-w', args)
            self.assertNotIn('-g', args)
            if args[1] == 'dump-keychain':
                self.assertNotIn('-d', args)
        self.assertIn('-a', calls[-1])
        self.assertNotIn('unrelated-user', calls[-1])

    def test_custom_cli_credential_service_requires_profile_review(self):
        backend = cleanup.MacKeychain()
        responses = [subprocess.CompletedProcess([], 0, '"/fake/login"', ''),
                     subprocess.CompletedProcess([], 0, 'keychain: "/fake/login"\nclass: "genp"\n'
                     '"svce"<blob>="Claude Code-credentials-custom"\n"acct"<blob>="user"', '')]
        with patch.object(cleanup.subprocess, 'run', side_effect=responses):
            with self.assertRaises(cleanup.CleanupError):
                backend.list_items()

    def test_keychain_error_is_not_reported_as_absent(self):
        with patch.object(cleanup.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, '', 'locked')):
            with self.assertRaises(cleanup.CleanupError):
                cleanup.MacKeychain().list_items()


if __name__ == '__main__':
    unittest.main()
