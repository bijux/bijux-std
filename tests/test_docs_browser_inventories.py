"""Preserve independent browser inventory coverage and failure propagation."""
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'tests/bijux-docs/execution/browser_gate.py'
GATE = ModuleType('bijux_browser_inventory_controls')
GATE.__file__ = str(SOURCE)
exec(compile(SOURCE.read_bytes(), str(SOURCE), 'exec'), GATE.__dict__)


class BrowserInventoryTests(unittest.TestCase):
    def test_compiler_cache_is_owned_by_each_inventory_and_executor_output(self):
        """An inherited shared cache must never cross a suite/executor boundary."""
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            root = Path(directory)
            outputs = [root / 'inventories/phone', root / 'inventories/tablet',
                       root / 'shards/search-chromium/phone',
                       root / 'shards/search-firefox/phone',
                       root / 'shards/reader-chromium/phone', root / 'persisted-reader']
            observed = []
            with patch.dict(GATE.os.environ, {'PWTEST_CACHE_DIR': str(root / 'inherited-shared-cache')}):
                for output in outputs:
                    env = GATE.environment('phone', output)
                    child = subprocess.run(['node', '-e',
                        'console.log(JSON.stringify({cache:process.env.PWTEST_CACHE_DIR,output:process.env.BIJUX_UI_ARTIFACT_ROOT}))'],
                        cwd=ROOT, env=env, check=True, text=True, capture_output=True)
                    boundary = json.loads(child.stdout)
                    self.assertEqual(boundary['output'], str(output))
                    self.assertEqual(boundary['cache'], str(output / 'playwright-transform-cache'))
                    observed.append(boundary['cache'])
            self.assertEqual(len(set(observed)), len(outputs))
            self.assertFalse((root / 'inherited-shared-cache').exists())

    def test_distinct_suites_run_once_with_bounded_concurrency(self):
        lock = threading.Lock()
        overlapped = threading.Event()
        active = 0
        maximum = 0
        calls = []

        def run(command, **options):
            nonlocal active, maximum
            with lock:
                active += 1
                maximum = max(maximum, active)
                calls.append((command, options))
                if active >= 2:
                    overlapped.set()
            if not overlapped.wait(3):
                raise AssertionError('Independent inventories did not overlap')
            time.sleep(0.02)
            with lock:
                active -= 1

        with patch.object(GATE, 'SUITES', ('one', 'two', 'three', 'four')), \
             patch.object(GATE, 'PERSISTED_SUITE', 'persisted'), \
             patch.object(GATE.os, 'cpu_count', return_value=4), \
             patch.object(GATE.subprocess, 'run', side_effect=run):
            GATE.prepare_inventories()
        self.assertGreaterEqual(maximum, 2)
        self.assertLessEqual(maximum, 4)
        self.assertEqual(len(calls), 5)
        outputs = [Path(command[-1]).name for command, _ in calls]
        self.assertEqual(set(outputs), {'one.json', 'two.json', 'three.json', 'four.json', 'persisted.json'})
        for command, options in calls:
            self.assertEqual(command[-2], '--output')
            self.assertEqual(options['cwd'], ROOT)
            self.assertTrue(options['check'])
            self.assertEqual(Path(options['env']['BIJUX_UI_ARTIFACT_ROOT']).name, Path(command[-1]).stem)
            self.assertEqual(options['env'].get('PWTEST_CACHE_DIR'),
                             str(Path(options['env']['BIJUX_UI_ARTIFACT_ROOT']) / 'playwright-transform-cache'))
        self.assertEqual(len({options['env']['PWTEST_CACHE_DIR'] for _, options in calls}), len(calls))

    def test_inventory_failure_prevents_plan_and_fixture_admission(self):
        failure = subprocess.CalledProcessError(7, ['node', 'inventory.js'])
        plan = Mock()
        fixture = Mock()
        with patch.object(GATE, 'SUITES', ('one',)), \
             patch.object(GATE, 'PERSISTED_SUITE', 'persisted'), \
             patch.object(GATE, 'runtime_transport', return_value=SimpleNamespace()), \
             patch.object(GATE, 'partition_plan', plan), \
             patch.object(GATE, 'fixture_transport', fixture), \
             patch.object(GATE.subprocess, 'run', side_effect=failure), \
             patch.dict(GATE.os.environ, {}, clear=True):
            with self.assertRaises(subprocess.CalledProcessError):
                GATE.prepare()
        plan.assert_not_called()
        fixture.assert_not_called()

    def test_duplicate_suite_is_refused_before_execution(self):
        with patch.object(GATE, 'SUITES', ('one',)), \
             patch.object(GATE, 'PERSISTED_SUITE', 'one'), \
             patch.object(GATE.subprocess, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'unique'):
                GATE.prepare_inventories()
        run.assert_not_called()

    def test_single_cpu_still_runs_every_inventory(self):
        with patch.object(GATE, 'SUITES', ('one', 'two')), \
             patch.object(GATE, 'PERSISTED_SUITE', 'persisted'), \
             patch.object(GATE.os, 'cpu_count', return_value=1), \
             patch.object(GATE.subprocess, 'run') as run:
            GATE.prepare_inventories()
        self.assertEqual([Path(call.args[0][-1]).name for call in run.call_args_list],
                         ['one.json', 'two.json', 'persisted.json'])


if __name__ == '__main__':
    unittest.main()
