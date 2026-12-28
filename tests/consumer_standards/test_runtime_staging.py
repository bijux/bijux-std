"""A separate image proposal cannot grant itself ownership or bypass reviewed apply."""
import copy
from unittest.mock import patch

from .fixtures import ConsumerFixture
from consumer import ConsumerError, cli, ownership
from consumer.runtime import engine


class RuntimeStagingTests(ConsumerFixture):
    def setUp(self):
        super().setUp()
        self.record, self.payload = cli.prepare(self.root, embedded=self.source)

    def write_stage(self, _engine, root, resolved, command, *, stage_parent, plan_sha256):
        self.assertEqual(command, 'update')
        self.assertEqual(plan_sha256, self.record['plan_sha256'])
        output = stage_parent / 'stage'
        output.mkdir()
        files = []
        for row in self.record['changes']:
            if row['after'] is None:
                continue
            target = output / 'after' / row['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            body, executable = self.payload[row['path']]
            target.write_bytes(body)
            target.chmod(0o755 if executable else 0o644)
            files.append({'path': row['path'], **row['after']})
        result = {'schema_version': 1, 'status': 'staged', 'plan': self.record,
                  'staged_files': files,
                  'removed_paths': [row['path'] for row in self.record['changes'] if row['after'] is None]}
        (output / 'stage.json').write_bytes(ownership.canonical(result))
        return result, 0

    def test_complete_separate_proposal_is_retained_without_input_or_user_edit_changes(self):
        (self.root / 'research.txt').write_text('unrelated consumer work')
        with patch.object(engine, 'run', side_effect=self.write_stage):
            output = engine.stage('docker', self.root, {}, self.record, self.payload)
        self.assertTrue((output / 'stage.json').is_file())
        self.assertFalse((self.root / '.bijux').exists())
        self.assertEqual((self.root / 'research.txt').read_text(), 'unrelated consumer work')
        self.assertEqual(output.parent.stat().st_mode & 0o777, 0o755)

    def test_changed_bytes_missing_paths_unowned_paths_and_aliases_refuse_before_apply(self):
        for corruption in ('bytes', 'missing', 'extra', 'symlink', 'hardlink', 'receipt'):
            def corrupt(*args, **kwargs):
                result, status = self.write_stage(*args, **kwargs)
                output = kwargs['stage_parent'] / 'stage'
                target = output / 'after' / self.record['changes'][0]['path']
                if corruption == 'bytes':
                    target.write_bytes(b'different proposal')
                elif corruption == 'missing':
                    target.unlink()
                elif corruption == 'extra':
                    (output / 'unowned.txt').write_text('unowned')
                elif corruption == 'symlink':
                    target.unlink(); target.symlink_to(self.root / 'bijux-std.json')
                elif corruption == 'hardlink':
                    target.unlink(); target.hardlink_to(self.root / 'bijux-std.json')
                else:
                    (output / 'stage.json').write_text('{}')
                return result, status
            with self.subTest(corruption=corruption), patch.object(engine, 'run', side_effect=corrupt):
                with self.assertRaises(ConsumerError):
                    engine.stage('docker', self.root, {}, self.record, self.payload)
            self.assertFalse((self.root / '.bijux').exists())

    def test_type_changed_or_different_plan_is_not_an_equivalent_stage_receipt(self):
        def corrupt(*args, **kwargs):
            result, status = self.write_stage(*args, **kwargs)
            result = copy.deepcopy(result)
            result['schema_version'] = True
            return result, status
        with patch.object(engine, 'run', side_effect=corrupt):
            with self.assertRaisesRegex(ConsumerError, 'differs'):
                engine.stage('docker', self.root, {}, self.record, self.payload)
        self.assertFalse((self.root / '.bijux').exists())
