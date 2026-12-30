import copy
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from .fixtures import ROOT
from consumer import ConsumerError, workflow_contract


class WorkflowContractTests(unittest.TestCase):
    def setUp(self):
        self.contract = workflow_contract.read_contract(ROOT / workflow_contract.CONTRACT)
        self.value = {
            'schema': 1,
            'repository': 'outside-a',
            'workflow_allowlist': ['github-policy', 'release-ghcr'],
            'publication_entrypoints': {'release-ghcr': {'mode': 'manual-only'}},
        }

    def test_data_is_versioned_and_matches_owned_catalogues(self):
        inventory = json.loads((ROOT / '.github/standards/workflow-inventory.json').read_text())
        components = json.loads((ROOT / 'shared/bijux-checks/components.json').read_text())
        self.assertEqual(self.contract['workflow_inventory'], inventory)
        self.assertEqual(self.contract['component_catalogue'], components)
        self.assertNotIn('repositories', self.contract)
        spec = importlib.util.spec_from_file_location('contract_builder', ROOT / '.github/scripts/build_consumer_workflow_contract.py')
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        self.assertEqual(self.contract, builder.build())

    def test_explicit_unrelated_inputs_render_deterministically_without_publication(self):
        first = workflow_contract.project(self.contract, self.value)
        self.assertEqual(first['repository'], 'outside-a')
        canonical = json.dumps(self.contract, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
        self.assertEqual(first['contract_sha256'], hashlib.sha256(canonical).hexdigest())
        self.assertEqual([row['id'] for row in first['workflows']], ['github-policy', 'release-ghcr'])
        other = copy.deepcopy(self.value)
        other['repository'] = 'outside-b'
        other['workflow_allowlist'].reverse()
        second = workflow_contract.project(self.contract, other)
        self.assertEqual({**first, 'repository': 'outside-b'}, second)
        self.assertEqual(workflow_contract.project(self.contract, self.value), first)
        checks = dict(self.value, workflow_allowlist=['github-policy'], publication_entrypoints={})
        self.assertEqual(workflow_contract.project(self.contract, checks)['publication_entrypoints'], {})

    def test_existing_explicit_managed_inputs_project_without_identity_lookup(self):
        manifest = json.loads((ROOT / '.github/standards/repo-config.manifest.json').read_text())
        for row in manifest['repositories']:
            policy = row.get('workflow_execution_policy', {})
            declaration = {'schema': 1, 'repository': row['name'],
                           'workflow_allowlist': row['workflow_allowlist'],
                           'publication_entrypoints': policy.get('publication_entrypoints', {})}
            with self.subTest(repository=row['name']):
                projected = workflow_contract.project(self.contract, declaration)
                self.assertEqual(projected['publication_entrypoints'], declaration['publication_entrypoints'])

    def test_rejects_unknown_schema_duplicate_selection_and_unsafe_publication(self):
        values = [dict(self.value, schema=2), dict(self.value, workflow_allowlist=['github-policy'] * 2),
                  dict(self.value, workflow_allowlist=['unknown']),
                  dict(self.value, publication_entrypoints={'release-ghcr': {'mode': 'manual-only', 'controller': 'iac', 'extra': True}}),
                  dict(self.value, publication_entrypoints={'release-ghcr': {'mode': 'canonical', 'controller': 'iac'}}),
                  dict(self.value, publication_entrypoints={'deploy-docs': {'mode': 'manual-only'}}),
                  dict(self.value, workflow_allowlist=['deploy-docs'], publication_entrypoints={
                      'deploy-docs': {'mode': 'manual-only', 'controller': 'iac', 'refs': 'main-only',
                                      'destination': {'repository': 'outside-a', 'path': '/../'}}})]
        for value in values:
            with self.subTest(value=value), self.assertRaises(ConsumerError):
                workflow_contract.project(self.contract, value)

    def test_duplicate_json_keys_are_rejected(self):
        with self.assertRaises(ConsumerError):
            workflow_contract.parse(b'{"schema":1,"schema":1}')

    def test_public_cli_reads_explicit_input_without_credentials_or_writes(self):
        owner = ROOT / 'artifacts/tests/workflow-contract'
        owner.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=owner) as directory:
            root = Path(directory)
            path = root / 'workflows.json'
            path.write_text(json.dumps(self.value))
            before = path.read_bytes()
            environment = {key: value for key, value in os.environ.items()
                           if not key.startswith(('GH_', 'GITHUB_', 'GLAB_', 'GITLAB_', 'BIJUX_'))}
            result = subprocess.run([sys.executable, '-B', str(ROOT / 'shared/bijux-checks/bijux-std.py'),
                                     '--root', str(root), 'workflow-contract', '--input', str(path)],
                                    text=True, capture_output=True, env=environment)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(result.stdout), workflow_contract.project(self.contract, self.value))
            self.assertEqual(list(root.iterdir()), [path])
            self.assertEqual(path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
