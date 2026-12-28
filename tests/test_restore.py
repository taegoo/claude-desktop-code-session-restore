import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/claude_desktop_code_session_restore.py'
spec = importlib.util.spec_from_file_location('restore', SCRIPT)
restore = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = restore
spec.loader.exec_module(restore)


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.app = self.root / 'target'
        self.config = self.root / 'config'
        self.source = self.root / 'source'
        self.source_config = self.root / 'source-config'
        self.state = self.root / 'state'
        self.index = self.app / 'claude-code-sessions/account/workspace'
        self.source_index = self.source / 'claude-code-sessions/old/old-workspace'
        for p in (self.index, self.source_index, self.config / 'projects', self.source_config / 'projects'):
            p.mkdir(parents=True)
        running = patch.object(restore, 'claude_processes', return_value=[])
        running.start()
        self.addCleanup(running.stop)

    def record(self, directory, sid='local_one', cli='cli-one', filename=None, **extra):
        data = dict(sessionId=sid, cliSessionId=cli, cwd='/project', lastActivityAt=1, isArchived=False)
        data.update(extra)
        p = directory / (filename or sid + '.json')
        restore.save_json(p, data)
        return p

    def transcript(self, config, cli='cli-one', text='hello', folder='-project'):
        p = config / 'projects' / folder / (cli + '.jsonl')
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(dict(type='user', sessionId=cli, cwd='/project', message=text)) + '\n')
        return p

    def run_command(self, command, *extra):
        argv = ['--state-root', str(self.state), command,
                '--target-app-support-dir', str(self.app), '--target-claude-config-dir', str(self.config)]
        argv.extend(extra)
        args = restore.build_parser().parse_args(argv)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return args.func(args)

    def sync(self, *extra):
        return self.run_command('sync', '--source-app-support-dir', str(self.source),
                                '--source-claude-config-dir', str(self.source_config), *extra)

    def replace(self, *extra):
        return self.run_command('replace', '--source-index', str(self.source_index),
                                '--target-index', str(self.index),
                                '--source-claude-config-dir', str(self.source_config), *extra)

    def test_verify_does_not_count_backup_as_restored(self):
        self.record(self.index)
        self.transcript(self.source_config)
        self.assertEqual(1, self.run_command('verify', '--source-claude-config-dir', str(self.source_config)))

    def test_verify_rejects_malformed_index(self):
        (self.index / 'local_broken.json').write_text('{')
        self.assertEqual(1, self.run_command('verify'))

    def test_verify_rejects_filename_mismatch(self):
        self.record(self.index, filename='local_alias.json')
        self.transcript(self.config)
        self.assertEqual(1, self.run_command('verify'))

    def test_verify_rejects_duplicate_transcript_links(self):
        self.record(self.index)
        self.record(self.index, sid='local_two')
        self.transcript(self.config)
        self.assertEqual(1, self.run_command('verify'))

    def test_verify_rejects_invalid_transcript(self):
        self.record(self.index)
        self.transcript(self.config).write_text('{bad}\n')
        self.assertEqual(1, self.run_command('verify'))

    def test_verify_rejects_wrong_transcript_identity(self):
        self.record(self.index)
        self.transcript(self.config).write_text('{"sessionId":"someone-else"}\n')
        self.assertEqual(1, self.run_command('verify'))

    def test_verify_missing_selector_fails(self):
        self.assertEqual(1, self.run_command('verify', '--session', 'missing'))

    def test_verify_accepts_fork_history(self):
        self.record(self.index)
        p = self.transcript(self.config)
        p.write_text('{"sessionId":"parent-session"}\n' + p.read_text())
        self.assertEqual(0, self.run_command('verify'))

    def test_sync_canonicalizes_source_filename(self):
        self.record(self.source_index, filename='local_alias.json')
        self.transcript(self.source_config)
        self.assertEqual(0, self.sync())
        self.assertEqual(['local_one.json'], [p.name for p in self.index.glob('local_*.json')])

    def test_sync_deduplicates_cli_id(self):
        self.record(self.source_index)
        self.record(self.source_index, sid='local_two', lastActivityAt=2)
        self.transcript(self.source_config)
        self.assertEqual(0, self.sync())
        self.assertEqual(1, len(list(self.index.glob('local_*.json'))))

    def test_sync_does_not_duplicate_existing_cli_id(self):
        self.record(self.index, sid='local_existing')
        self.record(self.source_index)
        self.transcript(self.source_config)
        self.transcript(self.config)
        self.assertEqual(0, self.sync())
        self.assertEqual(1, len(list(self.index.glob('local_*.json'))))

    def test_overwrite_index_flag_works(self):
        self.record(self.index, title='before')
        self.record(self.source_index, title='after')
        self.transcript(self.config)
        self.transcript(self.source_config)
        self.assertEqual(0, self.sync('--overwrite-index'))
        self.assertEqual('after', json.loads((self.index / 'local_one.json').read_text())['title'])

    def test_overwrite_index_reports_an_identical_session_as_already_present(self):
        self.record(self.index)
        self.record(self.source_index)
        self.transcript(self.config)
        self.transcript(self.source_config)

        for extra in (('--dry-run',), ()):
            with self.subTest(extra=extra), patch('builtins.print') as reported:
                self.assertEqual(0, self.sync('--overwrite-index', *extra))
                reported.assert_any_call('imported sessions: 0')
                reported.assert_any_call('already present in target: 1')

    def test_sync_refuses_conflicting_identity(self):
        self.record(self.source_index)
        other = self.source / 'claude-code-sessions/old/other'
        other.mkdir()
        self.record(other, cli='different-cli')
        self.transcript(self.source_config)
        self.transcript(self.source_config, cli='different-cli')
        self.assertEqual(1, self.sync())
        self.assertEqual([], list(self.index.glob('local_*.json')))

    def test_sync_does_not_resurrect_newer_archived_record(self):
        self.record(self.source_index)
        self.record(self.source_index, filename='local_alias.json', isArchived=True, lastActivityAt=2)
        self.transcript(self.source_config)
        self.assertEqual(0, self.sync())
        self.assertEqual([], list(self.index.glob('local_*.json')))

    def test_transcript_map_excludes_nested_agents(self):
        self.transcript(self.config)
        self.transcript(self.config, cli='agent-one', folder='-project/cli-one/subagents')
        self.assertEqual({'cli-one'}, set(restore.build_transcript_map([self.config / 'projects'])))

    def test_transcript_map_rejects_ambiguous_copies(self):
        self.transcript(self.config)
        self.transcript(self.config, text='different', folder='-other')
        with self.assertRaises(SystemExit):
            restore.build_transcript_map([self.config / 'projects'])

    def test_target_detection_refuses_multiple_accounts(self):
        (self.app / 'claude-code-sessions/other/workspace').mkdir(parents=True)
        with self.assertRaises(SystemExit):
            self.run_command('verify')

    def test_snapshot_has_verifiable_manifest(self):
        self.record(self.index)
        self.transcript(self.config)
        self.assertEqual(0, self.run_command('snapshot', '--name', 'test', '--register'))
        dest = self.state / 'pre-switch-backups/test'
        self.assertTrue((dest / 'manifest.json').exists())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, restore.main(['verify-snapshot', str(dest)]))
            next((dest / 'projects').glob('*/*.jsonl')).write_text('corrupt')
            self.assertEqual(1, restore.main(['verify-snapshot', str(dest)]))

    def test_snapshot_rejects_path_traversal(self):
        with self.assertRaises(SystemExit):
            self.run_command('snapshot', '--name', '../outside')

    def test_force_snapshot_failure_preserves_previous_backup(self):
        self.record(self.index)
        self.transcript(self.config)
        self.run_command('snapshot', '--name', 'test')
        dest = self.state / 'pre-switch-backups/test'
        before = next((dest / 'projects').glob('*/*.jsonl')).read_bytes()
        with patch.object(restore.shutil, 'copytree', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.run_command('snapshot', '--name', 'test', '--force')
        self.assertEqual(before, next((dest / 'projects').glob('*/*.jsonl')).read_bytes())

    def test_snapshot_rejects_source_change_during_copy(self):
        self.record(self.index)
        source = self.transcript(self.config)
        copytree = restore.shutil.copytree

        def changing_copytree(src, dest, *args, **kwargs):
            result = copytree(src, dest, *args, **kwargs)
            if Path(src) == self.config / 'projects':
                source.write_text(source.read_text() + '{"sessionId":"cli-one"}\n')
            return result

        with patch.object(restore.shutil, 'copytree', side_effect=changing_copytree):
            with self.assertRaises(SystemExit):
                self.run_command('snapshot', '--name', 'test', '--register')
        self.assertFalse((self.state / 'pre-switch-backups/test').exists())
        self.assertFalse((self.state / 'profiles.json').exists())

    def test_snapshot_rejects_symlink(self):
        outside = self.root / 'private-config'
        outside.write_text('secret')
        (self.config / 'projects/link').symlink_to(outside)
        with self.assertRaises(SystemExit):
            self.run_command('snapshot', '--name', 'test')

    def test_sync_uses_registered_source_own_transcript(self):
        self.record(self.source_index)
        self.transcript(self.source_config, text='new')
        stale = self.root / 'stale'
        self.transcript(stale, text='old')
        restore.save_json(self.state / 'profiles.json', {'profiles': {
            'a-stale': {'claude_config_dir': str(stale)},
            'b-source': {'app_support_dir': str(self.source), 'claude_config_dir': str(self.source_config)},
        }})
        self.assertEqual(0, self.run_command('sync'))
        self.assertIn('new', (self.config / 'projects/-project/cli-one.jsonl').read_text())

    def test_sync_transcript_conflict_preserves_target(self):
        self.record(self.source_index)
        source = self.transcript(self.source_config, text='source')
        target = self.transcript(self.config, text='target')
        self.assertEqual(1, self.sync())
        self.assertIn('target', target.read_text())
        self.assertFalse((self.index / 'local_one.json').exists())
        self.assertEqual(0, self.sync('--overwrite-transcript'))
        self.assertEqual(source.read_bytes(), target.read_bytes())

    def test_sync_deleted_marker_prevents_resurrection(self):
        self.record(self.source_index)
        self.transcript(self.source_config)
        (self.index / 'deleted_one').write_text('123')
        self.assertEqual(0, self.sync())
        self.assertFalse((self.index / 'local_one.json').exists())

    def test_dry_run_creates_no_files(self):
        self.record(self.source_index)
        self.transcript(self.source_config)
        before = sorted(str(p) for p in self.root.rglob('*'))
        self.assertEqual(0, self.sync('--dry-run'))
        self.assertEqual(before, sorted(str(p) for p in self.root.rglob('*')))

    def test_replace_copies_exact_indexes_and_transcripts_with_verified_backup(self):
        active = self.record(self.source_index, title='source')
        active.write_text(active.read_text().rstrip() + '\n\n')
        archived = self.record(self.source_index, sid='local_archived', cli='archived', isArchived=True)
        self.transcript(self.source_config, cli='archived')
        source_transcript = self.transcript(self.source_config, text='source', folder='-source-project')
        source_sidecar = source_transcript.with_suffix('') / 'subagents'
        source_sidecar.mkdir(parents=True)
        (source_sidecar / 'agent.jsonl').write_text('agent data')
        restore.save_json(self.source_index / 'archived-sessions.idx', {'v': 1, 'archived': []})

        self.record(self.index, title='destination')
        self.record(self.index, sid='local_extra', cli='extra')
        old_transcript = self.transcript(self.config, text='destination')
        extra_transcript = self.transcript(self.config, cli='extra')
        standalone = self.transcript(self.config, cli='standalone')
        (self.index / 'deleted_archived').write_text('marker')
        (self.index / 'stale-directory').mkdir()
        before = restore.inventory({'claude-code-sessions': self.app / 'claude-code-sessions',
                                    'projects': self.config / 'projects'})

        self.assertEqual(0, self.replace('--dry-run'))
        self.assertFalse(self.state.exists())
        self.assertTrue(extra_transcript.exists())
        self.assertTrue((self.index / 'deleted_archived').exists())
        self.assertEqual(0, self.replace())

        self.assertEqual({'archived-sessions.idx', active.name, archived.name},
                         {path.name for path in self.index.iterdir()})
        self.assertEqual(active.read_bytes(), (self.index / active.name).read_bytes())
        self.assertEqual(archived.read_bytes(), (self.index / archived.name).read_bytes())
        self.assertEqual(['local_archived'], restore.load_json(self.index / 'archived-sessions.idx')['archived'])
        installed = self.config / source_transcript.relative_to(self.source_config)
        self.assertEqual(source_transcript.read_bytes(), installed.read_bytes())
        self.assertEqual('agent data', (installed.with_suffix('') / 'subagents/agent.jsonl').read_text())
        self.assertFalse(old_transcript.exists())
        self.assertFalse(extra_transcript.exists())
        self.assertTrue(standalone.exists())
        self.assertEqual(0, self.run_command('verify', '--target-index', str(self.index)))
        backup, = (self.state / 'pre-switch-backups').iterdir()
        self.assertEqual(before, restore.load_json(backup / 'manifest.json')['files'])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, restore.main(['verify-snapshot', str(backup)]))

    def test_replace_maps_multiple_workspaces_and_removes_only_explicit_workspace(self):
        self.record(self.source_index)
        self.transcript(self.config)
        self.record(self.index, cli='old')
        shared_old = self.transcript(self.config, cli='old')
        another_source = self.source_index.parent / 'source-two'
        another_source.mkdir()
        self.record(another_source, sid='local_two', cli='cli-two')
        self.transcript(self.config, cli='cli-two')
        another_target = self.index.parent / 'target-two'
        removed = self.index.parent / 'obsolete'
        removed.mkdir()
        self.record(removed, cli='old')
        unrelated = self.app / 'claude-code-sessions/unrelated/workspace'
        unrelated.mkdir(parents=True)
        unchanged = self.record(unrelated, cli='old').read_bytes()

        self.assertEqual(0, self.replace('--source-claude-config-dir', str(self.config),
                                         '--source-index', str(another_source), '--target-index', str(another_target),
                                         '--remove-target-index', str(removed)))
        self.assertTrue((another_target / 'local_two.json').exists())
        self.assertFalse(removed.exists())
        self.assertEqual(unchanged, (unrelated / 'local_one.json').read_bytes())
        self.assertTrue(shared_old.exists())
        self.assertEqual(0, self.replace('--dry-run', '--source-claude-config-dir', str(self.config),
                                         '--source-index', str(another_source), '--target-index', str(another_target),
                                         '--remove-target-index', str(removed)))

    def test_replace_refuses_to_change_a_transcript_linked_by_another_workspace(self):
        self.record(self.source_index)
        self.transcript(self.source_config, text='source')
        self.record(self.index)
        original = self.transcript(self.config, text='destination')
        unrelated = self.app / 'claude-code-sessions/other/workspace'
        unrelated.mkdir(parents=True)
        self.record(unrelated, cli='other', priorCliSessionIds=['cli-one'])
        with self.assertRaisesRegex(SystemExit, 'Conflicting shared or unowned transcript'):
            self.replace()
        self.assertIn('destination', original.read_text())
        self.assertFalse(self.state.exists())

    def test_replace_refuses_to_use_a_destination_transcript_as_source(self):
        self.record(self.source_index)
        self.record(self.index, title='destination')
        self.transcript(self.config)
        with self.assertRaisesRegex(SystemExit, 'Source transcript is missing'):
            self.replace()
        self.assertFalse(self.state.exists())

    def test_replace_requires_a_verified_snapshot_before_publishing(self):
        self.record(self.source_index)
        self.transcript(self.source_config)
        original = self.record(self.index, title='destination').read_bytes()
        with patch.object(restore, 'verify_snapshot', return_value=1):
            with self.assertRaisesRegex(SystemExit, 'rollback snapshot failed verification'):
                self.replace()
        self.assertEqual(original, (self.index / 'local_one.json').read_bytes())
        self.assertEqual([], list((self.config / 'projects').iterdir()))

    def test_replace_rolls_back_after_a_publish_failure(self):
        self.record(self.source_index, title='source')
        self.transcript(self.source_config, folder='-source-project')
        self.record(self.index, title='destination')
        self.transcript(self.config, text='destination')
        (self.index / 'deleted_one').write_text('marker')
        roots = {'claude-code-sessions': self.app / 'claude-code-sessions', 'projects': self.config / 'projects'}
        before = restore.inventory(roots)
        rename = Path.rename

        def fail_workspace_publish(path, destination):
            if destination == self.index and path.name.startswith('new-'):
                raise OSError('test workspace publish failure')
            return rename(path, destination)

        with patch.object(Path, 'rename', fail_workspace_publish):
            with self.assertRaisesRegex(SystemExit, 'test workspace publish failure'):
                self.replace()
        self.assertEqual(before, restore.inventory(roots))
        self.assertFalse((self.config / 'projects/-source-project').exists())
        backup, = (self.state / 'pre-switch-backups').iterdir()
        self.assertEqual(before, restore.load_json(backup / 'manifest.json')['files'])
        self.assertEqual([], list(self.root.rglob('.replace-*')))

    def test_replace_rolls_back_if_live_verification_fails(self):
        self.record(self.source_index, title='source')
        self.transcript(self.source_config, text='source')
        self.record(self.index, title='destination')
        self.transcript(self.config, text='destination')
        roots = {'claude-code-sessions': self.app / 'claude-code-sessions', 'projects': self.config / 'projects'}
        before = restore.inventory(roots)
        require_fingerprints = restore.require_replacement_fingerprints

        def fail_live_verification(expected, label):
            if label.startswith('Published replacement'):
                self.assertEqual('source', restore.load_json(self.index / 'local_one.json')['title'])
                raise SystemExit('test live verification failure')
            require_fingerprints(expected, label)

        with patch.object(restore, 'require_replacement_fingerprints', fail_live_verification):
            with self.assertRaisesRegex(SystemExit, 'test live verification failure'):
                self.replace()
        self.assertEqual(before, restore.inventory(roots))

    def test_adopt_does_not_inherit_template_conversation_state(self):
        self.record(self.index, sid='local_template', cli='template-cli',
                    lastAssistantCliSessionId='template-cli', transcriptUnavailable=True,
                    priorCliSessionIds=['old-cli'], forkedFromSessionId='local_parent',
                    sshConfig={'host': 'private'}, worktreePath='/other', model='test-model')
        self.transcript(self.config)
        self.assertEqual(0, self.run_command('adopt-cli', '--session', 'cli-one'))
        adopted = [json.loads(p.read_text()) for p in self.index.glob('local_*.json')
                   if json.loads(p.read_text())['cliSessionId'] == 'cli-one'][0]
        for key in ('lastAssistantCliSessionId', 'transcriptUnavailable', 'priorCliSessionIds',
                    'forkedFromSessionId', 'sshConfig', 'worktreePath'):
            self.assertNotIn(key, adopted)
        self.assertEqual('test-model', adopted['model'])

    def test_verify_rejects_non_string_ids(self):
        p = self.record(self.index)
        data = json.loads(p.read_text())
        data['sessionId'] = {'wrong': 'type'}
        restore.save_json(p, data)
        self.transcript(self.config)
        self.assertEqual(1, self.run_command('verify'))


if __name__ == '__main__':
    unittest.main()
