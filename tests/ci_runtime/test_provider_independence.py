"""Current production roots consume public locked supply, not legacy provider services."""
from __future__ import annotations

import json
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

    def test_all_runtime_origins_are_public_and_historical_registry_bytes_remain_explicit(self):
        lock = bootstrap.read_lock()
        self.assertNotIn('gitlab', json.dumps(lock).lower())
        self.assertEqual(lock['platform'], 'linux/amd64')
        historical = json.loads((ROOT / 'shared/bijux-gitlab/runtime/image.lock.json').read_text())
        self.assertTrue(historical['image'].startswith('registry.gitlab.com/'))
        self.assertEqual(json.loads((ROOT / '.gitlab-ci.yml').read_text()),
                         {'workflow': {'rules': [{'when': 'never'}]}})
