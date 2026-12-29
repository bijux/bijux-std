"""Standards contract bootstrapping uses its own locked dependency recipe."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from bijux_ci.execution import bootstrap_contracts as bootstrap

ROOT = Path(__file__).resolve().parents[2]


class ContractBootstrapTests(unittest.TestCase):
    def test_uses_standards_lock_and_isolated_environment(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            root = Path(directory)
            standalone = root / 'artifacts/runtime/bin/python'
            standalone.parent.mkdir(parents=True)
            standalone.write_bytes(b'python')
            lock = root / 'shared/bijux-ci/bijux_ci/contracts/requirements.lock'
            lock.parent.mkdir(parents=True)
            lock.write_bytes(b'locked requirements')
            target = root / 'artifacts/ci/contracts/python'
            interpreter = target / 'bin/python'
            calls = []
            def run(argv, working, environment, receipt, *, capture=False):
                calls.append(argv)
                if argv == ['uv', '--version']:
                    return 'uv 0.11.17\n'
                if argv[:4] == [str(standalone), '-B', '-m', 'venv']:
                    interpreter.parent.mkdir(parents=True)
                    interpreter.symlink_to(standalone)
                    return None
                if argv[:3] == ['uv', 'pip', 'sync']:
                    self.assertIn('--require-hashes', argv)
                    self.assertEqual(argv[-1], str(lock))
                    return None
                return json.dumps({'version': [3, 14, 4], 'implementation': 'cpython',
                    'executable': str(interpreter), 'prefix': str(target),
                    'base_prefix': str(standalone.parents[1]), 'data_filter': True,
                    'yaml_file': str(target / 'lib/yaml/__init__.py')})
            receipt = {'runtimes': {'standalone_python': {'prefix': str(standalone.parents[1])}}}
            environment = {'PATH': '/usr/bin'}
            with mock.patch.object(bootstrap, 'run_command', side_effect=run), \
                 mock.patch.object(bootstrap, 'bootstrap_contracts_openapi'):
                self.assertEqual(bootstrap.bootstrap_contracts_python(root, environment, receipt, standalone), interpreter)
            self.assertEqual(receipt['runtimes']['contracts_python']['lock_sha256'], hashlib.sha256(lock.read_bytes()).hexdigest())
            self.assertFalse(any('ui-test-install' in ' '.join(argv) for argv in calls))
            self.assertTrue(environment['PATH'].startswith(str(interpreter.parent)))

    def test_contract_lock_contains_no_ui_runtime(self):
        lock=(ROOT/'shared/bijux-ci/bijux_ci/contracts/requirements.lock').read_text()
        self.assertIn('pyyaml==6.0.3',lock)
        for package in ('mkdocs==','mkdocs-material==','pymdown-extensions=='):
            self.assertNotIn(package,lock)

    def test_existing_environment_is_preserved(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            root = Path(directory)
            lock = root / 'shared/bijux-ci/bijux_ci/contracts/requirements.lock'
            lock.parent.mkdir(parents=True)
            lock.write_text('locked')
            target = root / 'artifacts/ci/contracts/python'
            target.mkdir(parents=True)
            marker = target / 'preserve'
            marker.write_text('existing')
            with mock.patch.object(bootstrap, 'run_command') as run:
                with self.assertRaisesRegex(ValueError, 'already exists'):
                    bootstrap.bootstrap_contracts_python(root, {}, {}, root / 'python')
            run.assert_not_called()
            self.assertEqual(marker.read_text(), 'existing')


if __name__ == '__main__':
    unittest.main()
