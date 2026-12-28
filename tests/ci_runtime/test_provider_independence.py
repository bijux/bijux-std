"""Current production roots consume public locked supply, not legacy provider services."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-ci'))
from bijux_ci.runtime import bootstrap


class ProviderIndependenceTests(unittest.TestCase):
    def test_current_native_workflow_has_no_legacy_registry_or_pipeline_dependency(self):
        current = json.loads((ROOT / '.github/workflows/bijux-std.yml').read_text())
        encoded = json.dumps(current)
        for forbidden in ('https://gitlab.com', 'registry.gitlab.com',
                          'shared/bijux-gitlab/pipeline.py', 'ci/gitlab-runtime'):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, encoded)
        self.assertEqual(current['on']['workflow_dispatch']['inputs']['runtime_cache']['default'], 'cold')
        for job in current['jobs'].values():
            if 'container' in job:
                self.assertEqual(job['container']['image'], bootstrap.PLAYWRIGHT_BASE_IMAGE)
        self.assertEqual(bootstrap.NODE_VERSION, '24.21.0')
        self.assertEqual(len([row for row in current['jobs']['checks']['strategy']['matrix']['include']
                              if row['check'] == 'contracts']), 6)

    def test_owning_bootstrap_denies_gitlab_before_supply_and_retains_real_consumer_evidence(self):
        current = json.loads((ROOT / '.github/workflows/bijux-std.yml').read_text())
        denials = [(name, index, step) for name, job in current['jobs'].items()
                   for index, step in enumerate(job.get('steps', []))
                   if '-m bijux_ci.runtime.isolation ' in step.get('run', '')]
        self.assertEqual(len(denials), 1)
        job, index, step = denials[0]
        self.assertEqual(job, 'checks')
        self.assertEqual(step['if'], "${{ matrix.check == 'standard' }}")
        bootstrap_index = next(i for i, row in enumerate(current['jobs']['checks']['steps'])
                               if row.get('name') == 'Bootstrap independently locked tool and system supply')
        self.assertLess(index, bootstrap_index)
        checks = current['jobs']['checks']['steps']
        consumer = next(row for row in checks if row.get('name') == 'Verify real retained IaC consumer without GitLab')
        self.assertEqual(consumer['if'], "${{ matrix.check == 'standard' }}")
        self.assertIn('bijux_ci.execution.bootstrap_contracts', consumer['run'])
        self.assertIn('bijux_ci.runtime.compatibility', consumer['run'])
        artifact = next(row for row in checks if row.get('with', {}).get('name', '').startswith('provider-independent-bootstrap-'))
        self.assertEqual(artifact['if'], "${{ always() && matrix.check == 'standard' }}")
        self.assertIn('artifacts/ci/consumer-compatibility/receipt.json', artifact['with']['path'])
        self.assertNotIn('artifacts/ci/runtime/supply', artifact['with']['path'])
        shared = json.loads((ROOT / 'shared/bijux-gh/ci/standards.yml').read_text())
        self.assertNotIn('bijux_ci.runtime.isolation', json.dumps(shared))

    def test_actual_inline_consumer_handoff_imports_its_explicit_source_in_a_clean_child(self):
        document = json.loads((ROOT / '.github/workflows/bijux-std.yml').read_text())
        step = next(row for row in document['jobs']['checks']['steps']
                    if row.get('name') == 'Verify real retained IaC consumer without GitLab')
        code = step['run'].split("<<'PY_COMPATIBILITY'\n", 1)[1].split('\nPY_COMPATIBILITY', 1)[0]
        owner = ROOT / 'artifacts/tests/consumer-handoff'
        owner.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=owner) as directory:
            root = Path(directory)
            package = root / 'shared/bijux-ci/bijux_ci/runtime'
            package.mkdir(parents=True)
            (package / '__init__.py').write_text('')
            (package.parent / '__init__.py').write_text('')
            (package / 'compatibility.py').write_text(
                "from pathlib import Path\nimport json,sys\n"
                "Path('observed.json').write_text(json.dumps({'argv':sys.argv[1:],'source':__file__}))\n")
            binary = root / 'artifacts/ci/contracts/python/bin'
            binary.mkdir(parents=True)
            (binary / 'python3').symlink_to(sys.executable)
            environment = {key: value for key, value in os.environ.items() if key not in {'PYTHONPATH','PYTHONHOME'}}
            result = subprocess.run([sys.executable, '-B', '-c', code], cwd=root, env=environment,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            observed = json.loads((root / 'observed.json').read_text())
            self.assertEqual(observed['argv'], ['--root', str(root)])
            self.assertEqual(Path(observed['source']), package / 'compatibility.py')

    def test_all_runtime_origins_are_public_and_historical_registry_bytes_remain_explicit(self):
        lock = bootstrap.read_lock()
        self.assertNotIn('gitlab', json.dumps(lock).lower())
        self.assertEqual(lock['platform'], 'linux/amd64')
        historical = json.loads((ROOT / 'shared/bijux-gitlab/runtime/image.lock.json').read_text())
        self.assertTrue(historical['image'].startswith('registry.gitlab.com/'))
        self.assertEqual(json.loads((ROOT / '.gitlab-ci.yml').read_text()),
                         {'workflow': {'rules': [{'when': 'never'}]}})
