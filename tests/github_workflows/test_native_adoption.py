"""Native source adoption binds its own immutable callee without activating authority."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

from .policy_fixtures import MODULE, ROOT


class NativeAdoptionTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((ROOT / '.github/standards/repo-config.manifest.json').read_text())
        self.repositories = {entry['name']: entry for entry in self.manifest['repositories']}

    def test_std_roots_pin_the_own_callee_commit_and_keep_complete_validation(self):
        standard = self.repositories['bijux-std']; configuration = standard['native_workflows']
        body = subprocess.check_output(['git', 'show', configuration['signer_revision'] + ':.github/workflows/producer-signing.yml'], cwd=ROOT)
        self.assertEqual(hashlib.sha256(body).hexdigest(), configuration['signer_sha256'])
        self.assertEqual(body, (ROOT / MODULE.native_workflows.ACCEPTED_SIGNER).read_bytes())
        policy = MODULE.validate_manifest(self.manifest, ['bijux-std'])['bijux-std']
        expected = MODULE.native_workflows.prepare(ROOT, standard, policy)
        for relative, body in expected.items():
            self.assertEqual((ROOT / relative).read_bytes(), body)
            document = MODULE.parse_workflow(body, relative)
            origin = document['jobs']['origin']
            self.assertEqual(origin['uses'], 'bijux/bijux-std/.github/workflows/producer-signing.yml@' + configuration['signer_revision'])
            self.assertEqual(origin['permissions']['contents'], 'read')
            self.assertNotIn('secrets', origin)
        workflow = MODULE.parse_workflow(expected[MODULE.native_workflows.STANDARD], 'standard')
        sys.path.insert(0, str(ROOT / 'shared/bijux-ci'))
        from bijux_ci.reporting.family import native_owners
        self.assertEqual(len(native_owners(ROOT,include_github_policy=True)), 11)
        contracts = [row for row in workflow['jobs']['checks']['strategy']['matrix']['include']
                     if row['check'] == 'contracts']
        self.assertEqual([row['partition'] for row in contracts], list(range(6)))
        self.assertFalse((ROOT / MODULE.native_workflows.LEGACY_REVIEW).exists())
        self.assertFalse((ROOT / MODULE.native_workflows.LEGACY_POLICY).exists())
        self.assertTrue((ROOT / 'shared/bijux-gh/workflows/pr-approval-policy.yml').exists())
        self.assertIn('github-policy',workflow['jobs']['report']['needs'])
        self.assertEqual(workflow['jobs']['github-policy']['name'],
                         MODULE.dependency_prs.UNVERIFIED_JOB_PREFIX + 'policy / github')
        self.assertIn(MODULE.dependency_prs.DEPENDENCY_PR_EXCLUSION,
                      workflow['jobs']['github-policy']['if'])

    def test_candidate_signer_does_not_replace_the_accepted_callee(self):
        import tempfile
        from .policy_fixtures import source_fixture
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            source, owned = source_fixture(directory)
            manifest=json.loads((source / '.github/standards/repo-config.manifest.json').read_text())
            standard=next(row for row in manifest['repositories'] if row['name']=='bijux-std')
            accepted=source / owned.native_workflows.ACCEPTED_SIGNER
            candidate=source / owned.native_workflows.SIGNER
            candidate.write_bytes(b'future signer source')
            script="""import json,sys
from pathlib import Path
from tests.github_workflows.policy_fixtures import MODULE
source=Path(sys.argv[1]); manifest=json.loads((source/'.github/standards/repo-config.manifest.json').read_text())
standard=next(row for row in manifest['repositories'] if row['name']=='bijux-std')
policy=MODULE.validate_manifest(manifest,['bijux-std'])['bijux-std']
result=MODULE.native_workflows.prepare(source,standard,policy)
print(MODULE.parse_workflow(result[MODULE.native_workflows.STANDARD],'standard')['jobs']['origin']['uses'])
"""
            result=subprocess.run([sys.executable,'-B','-c',script,str(source)],cwd=ROOT,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertTrue(result.stdout.strip().endswith('@'+standard['native_workflows']['signer_revision']))
            accepted.write_bytes(b'changed accepted signer')
            result=subprocess.run([sys.executable,'-B','-c',script,str(source)],cwd=ROOT,capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('signer bytes',result.stderr)

    def test_native_policy_has_exact_app_bound_six_and_ten_contexts(self):
        for name, count in [('bijux-std', 6), ('bijux-iac', 10)]:
            contract = MODULE.foundation_authority.validate_authority(self.repositories[name])
            contexts = contract['profiles']['github-owned']['required_contexts']
            self.assertEqual(len(contexts), count); self.assertEqual(len(set(contexts)), count)
            self.assertEqual(contract['producer_bindings']['app_id'], 15368)
            self.assertFalse(contract['producer_bindings']['writer_grants'])
            self.assertEqual(contract['producer_bindings']['qualification'], 'unverified')
            if name=='bijux-std':
                self.assertNotIn('policy',contract['workflows'])
                self.assertIn('policy / github',contract['workflows']['standard']['contexts'])
            for binding in contract['producer_bindings']['roles'].values():
                self.assertIn(binding['signer_context'], contexts)
                self.assertEqual(binding['callee_repository'], 'bijux/' + name)
        rules = json.loads((ROOT / '.github/rulesets/main-branch-protection.json').read_text())
        required = next(row for row in rules['rules'] if row['type'] == 'required_status_checks')['parameters']['required_status_checks']
        self.assertEqual({row['context'] for row in required}, set(self.repositories['bijux-std']['foundation_authority']['profiles']['github-owned']['required_contexts']))
        self.assertTrue(all(row['integration_id'] == 15368 for row in required))
        reference = (ROOT / '.github/required-status-checks.md').read_text()
        self.assertIn('`policy / github` (from workflow `bijux-std native verification`)', reference)
        self.assertIn('`std / report` (from workflow `bijux-std native verification`)', reference)

    def test_read_only_enabled_validation_has_no_writer_or_activation_claim(self):
        for name in ('bijux-std', 'bijux-iac'):
            record = MODULE.foundation_authority.candidate(self.repositories[name], 'github-validation', 'a' * 40)
            state = record['prospective_profile']
            self.assertEqual(state['github_execution'], 'read-only')
            self.assertEqual((state['integration_writer'], state['publication_writer']), ('none', 'none'))
            self.assertEqual(state['canonical_gitlab_execution'], 'prohibited')
            self.assertFalse(record['activated']); self.assertEqual(record['provider_writes'], 0)
            self.assertEqual(record['required_contexts_applied'], [])
            self.assertEqual(self.repositories[name]['foundation_authority']['default_profile'], 'github-owned')

    def test_exact_legacy_contracts_preserve_historical_proof_and_reject_new_state(self):
        baseline = json.loads(subprocess.check_output(['git', 'show', '35d6dd6:.github/standards/repo-config.manifest.json'], cwd=ROOT))
        for name in ('bijux-std', 'bijux-iac'):
            old = next(entry for entry in baseline['repositories'] if entry['name'] == name)
            contract = MODULE.foundation_authority.validate_authority(old)
            self.assertEqual(contract, old['foundation_authority']); self.assertEqual(contract['schema'], 1)
            self.assertEqual(len(contract['profiles']['github-owned']['required_contexts']), 4 if name == 'bijux-std' else 7)
            with self.assertRaises(ValueError):
                MODULE.foundation_authority.candidate(old, 'github-validation', 'a' * 40)

    def test_native_source_selection_refuses_unknown_namespace_mutable_pin_or_wrong_hash(self):
        standard = self.repositories['bijux-std']
        for field, value in [('schema', True), ('signer_revision', 'main'), ('signer_revision', 'a' * 12),
                             ('signer_sha256', 'a' * 12)]:
            corrupted = copy.deepcopy(standard); corrupted['native_workflows'][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                MODULE.validate_manifest({'workflow_inventory': self.manifest['workflow_inventory'], 'repositories': [corrupted]}, ['bijux-std'])
        corrupted = copy.deepcopy(standard); corrupted['native_workflows']['signer_sha256'] = 'a' * 64
        with self.assertRaisesRegex(ValueError, 'signer bytes'):
            MODULE.native_workflows.prepare(ROOT, corrupted, standard['workflow_execution_policy'])
        for owned in [[{}], [MODULE.native_workflows.SIGNER] * 2]:
            corrupted = copy.deepcopy(standard); corrupted['repository_owned_workflows'] = owned
            with self.subTest(owned=owned), self.assertRaises(ValueError):
                MODULE.native_workflows.validate(corrupted)
        corrupted = copy.deepcopy(self.repositories['bijux-iac']); corrupted['native_workflows'] = standard['native_workflows']
        with self.assertRaises(ValueError):
            MODULE.validate_manifest({'workflow_inventory': self.manifest['workflow_inventory'], 'repositories': [corrupted]}, ['bijux-iac'])

    def test_generation_is_repeatable_and_only_std_selects_native_runtime(self):
        for name, repository in self.repositories.items():
            policy = MODULE.validate_manifest(self.manifest, [name])[name]
            first = MODULE.native_workflows.prepare(ROOT, repository, policy)
            self.assertEqual(first, MODULE.native_workflows.prepare(ROOT, repository, policy))
            self.assertEqual(bool(first), name == 'bijux-std')
