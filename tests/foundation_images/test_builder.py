"""Represented builder ownership, OCI capability and uncertain cleanup boundaries."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import builder


class BuilderTests(unittest.TestCase):
    def setUp(self):
        owner = ROOT / 'artifacts/foundation-images/builder-controls';owner.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=owner);self.addCleanup(self.temporary.cleanup)
        self.output = Path(self.temporary.name);self.calls = [];self.failure_operation = None;self.driver = 'docker-container'
        self.ack = None

    def runner(self, name, argv, **options):
        self.calls.append((name, argv, options))
        if self.failure_operation == name:
            raise ValueError('controlled operation failure')
        if name == 'builder-create':
            return ((self.ack or argv[argv.index('--name') + 1]) + '\n').encode()
        if name == 'builder-inspect':
            return ('Name: '+argv[3]+'\nDriver: '+self.driver+'\nNodes:\n').encode()
        return b''

    def owned(self):
        return builder.Owned('/qualified/docker', self.runner, self.output)

    def state(self):
        return json.loads((self.output / 'builder.json').read_bytes())

    def test_private_driver_uses_the_immutable_lock_and_never_changes_default_selection(self):
        with self.owned() as instance:
            name = instance.name
            self.assertEqual(self.state()['state'], 'ready')
        self.assertEqual(self.state()['state'], 'removed')
        self.assertFalse(self.state()['default_builder_changed'])
        create = self.calls[0][1]
        self.assertIn('docker-container', create);self.assertNotIn('--use', create);self.assertNotIn('--append', create)
        self.assertEqual(create[-1], 'image=' + builder.locked_image()['image'])
        remove = self.calls[-1]
        self.assertEqual(remove[1], ['/qualified/docker', 'buildx', 'rm', '--force', name])
        self.assertEqual(remove[2], {'timeout': 30, 'check_source': False, 'retain_operation': False})

    def test_classic_or_foreign_builder_refuses_and_removes_only_positively_created_name(self):
        self.driver = 'docker'
        with self.assertRaisesRegex(ValueError, 'docker-container'):
            with self.owned():self.fail('workload must not start')
        self.assertEqual(self.state()['state'], 'removed')
        self.assertEqual(self.calls[-1][1][-1], self.calls[0][1][4])

    def test_failed_creation_does_not_remove_a_potentially_unrelated_existing_builder(self):
        self.failure_operation = 'builder-create'
        with self.assertRaises(ValueError):
            with self.owned():pass
        self.assertEqual(self.state()['state'], 'creation-unconfirmed')
        self.assertEqual([name for name, _, _ in self.calls], ['builder-create'])

    def test_wrong_creation_acknowledgment_remains_unconfirmed_without_cleanup(self):
        self.ack = 'foreign-builder'
        with self.assertRaisesRegex(ValueError, 'exact owned name'):
            with self.owned():pass
        self.assertEqual(self.state()['state'], 'creation-unconfirmed')
        self.assertEqual(len(self.calls), 1)

    def test_bootstrap_failure_cleans_the_exact_acknowledged_builder(self):
        self.failure_operation = 'builder-inspect'
        with self.assertRaises(ValueError):
            with self.owned():pass
        self.assertEqual(self.state()['state'], 'removed')
        self.assertEqual(self.calls[-1][0], 'builder-remove')

    def test_interruption_of_the_workload_still_removes_the_exact_builder(self):
        with self.assertRaises(KeyboardInterrupt):
            with self.owned():raise KeyboardInterrupt()
        self.assertEqual(self.state()['state'], 'removed')

    def test_failed_cleanup_is_not_reported_as_success_and_retains_exact_custody(self):
        self.failure_operation = 'builder-remove'
        with self.assertRaises(ValueError):
            with self.owned():pass
        self.assertEqual(self.state()['state'], 'removal-unconfirmed')
        self.assertTrue(self.state()['name'].startswith('bijux-foundation-'))
