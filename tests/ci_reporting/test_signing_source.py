"""Std owns its dormant reusable signer independently of qualification repositories."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'shared/bijux-gh/ci/render_signing.py'
SPEC = importlib.util.spec_from_file_location('bijux_owned_signing', SCRIPT)
RENDER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RENDER)


class OwnedSigningSourceTests(unittest.TestCase):
    def test_std_owned_signer_matches_its_complete_generated_source(self):
        path = ROOT / '.github/workflows/producer-signing.yml'
        self.assertEqual(path.read_text(), RENDER.render(include_github_policy=True))
        self.assertEqual(RENDER.TARGET.read_text(), RENDER.render())
        self.assertNotEqual(path.read_bytes(), RENDER.TARGET.read_bytes())
        document = json.loads(path.read_text())
        self.assertEqual(set(document['on']), {'workflow_call'})
        self.assertEqual(document['permissions'], {'contents': 'read'})
        self.assertFalse(any('checkout@' in step.get('uses', '') for step in document['jobs']['origin']['steps']))
        self.assertNotIn('secrets', document['on']['workflow_call'])
        manifest = json.loads((ROOT / '.github/standards/repo-config.manifest.json').read_text())
        standard = next(entry for entry in manifest['repositories'] if entry['name'] == 'bijux-std')
        self.assertIn('.github/workflows/producer-signing.yml', standard['repository_owned_workflows'])

    def test_owned_signer_requires_policy_owner_and_excludes_isolated_admissions(self):
        owned = json.loads(RENDER.source_inputs(include_github_policy=True)['accepted-contract.json'])
        historical = json.loads(RENDER.source_inputs()['accepted-contract.json'])
        self.assertEqual(len(owned['owners']), 85)
        self.assertIn('policy / github', owned['owners'])
        self.assertEqual(set(owned['admissions']), {'bijux/bijux-std'})
        self.assertEqual(owned['admissions']['bijux/bijux-std']['roots']['review'],
                         ['.github/workflows/review-decision.yml'])
        self.assertEqual(len(historical['owners']), 84)
        self.assertIn('bijux/bijux-std-qualification', historical['admissions'])

    def test_checker_refuses_missing_or_corrupt_selected_signer(self):
        owner = ROOT / 'artifacts/tests/signing-source'; owner.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=owner) as directory:
            output = Path(directory) / 'signer.yml'
            command = [sys.executable, '-B', str(SCRIPT), '--check', '--output', str(output)]
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            output.write_text(RENDER.render())
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 0)
            output.write_text(output.read_text().replace('attestations": "write"', 'attestations": "read"'))
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)

    def test_output_admission_refuses_unowned_paths_and_aliases_before_writing(self):
        result = subprocess.run([sys.executable, '-B', str(SCRIPT), '--output', str(ROOT / 'LICENSE')], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        owner = ROOT / 'artifacts/tests/signing-source'; owner.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=owner) as directory:
            original = Path(directory) / 'original'; original.write_text('preserved')
            alias = Path(directory) / 'alias'; alias.symlink_to(original)
            result = subprocess.run([sys.executable, '-B', str(SCRIPT), '--output', str(alias)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(original.read_text(), 'preserved')
            hardlink = Path(directory) / 'hardlink'; hardlink.hardlink_to(original)
            result = subprocess.run([sys.executable, '-B', str(SCRIPT), '--output', str(hardlink)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(original.read_text(), 'preserved')
