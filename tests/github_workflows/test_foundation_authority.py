"""Foundation candidates describe prospective authority without admitting writers."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import tempfile
import unittest

from .policy_fixtures import MODULE, ROOT, RENDERER


class FoundationAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((ROOT / '.github/standards/repo-config.manifest.json').read_text())
        self.repositories = {entry['name']: entry for entry in self.manifest['repositories']}

    def test_foundations_declare_exact_identities_and_github_default(self):
        for name, github, canonical, personal in (
            ('bijux-std', 1212849789, 88948041, 88949531),
            ('bijux-iac', 1223469411, 88949971, 88950131),
        ):
            with self.subTest(repository=name):
                contract = MODULE.foundation_authority.validate_authority(self.repositories[name])
                self.assertEqual(contract['schema'], 3)
                self.assertEqual(contract['default_profile'], 'github-owned')
                self.assertEqual([contract['identities'][key]['id'] for key in ('github', 'gitlab', 'personal_gitlab')],
                                 [github, canonical, personal])
                self.assertEqual(set(contract['profiles']), {'gitlab-owned', 'github-qualification', 'frozen', 'github-owned', 'github-validation'})
        self.assertEqual(self.repositories['bijux-iac']['standard_capabilities'], ['common', 'gitlab'])

    def test_retained_contract_schemas_are_byte_equivalent_to_their_accepted_sources(self):
        import subprocess
        for revision, schema in [('35d6dd6', 1), ('a0ad272', 2)]:
            retained = json.loads(subprocess.check_output([
                'git', 'show', revision + ':.github/standards/repo-config.manifest.json'], cwd=ROOT))
            for old in retained['repositories']:
                if old['name'] not in ('bijux-std', 'bijux-iac'):
                    continue
                expected = MODULE.foundation_authority.contract_schema(old['name'], schema)
                self.assertEqual(expected, old['foundation_authority'])
                self.assertEqual(MODULE.foundation_authority.validate_authority(old), expected)
        for name in ('bijux-std', 'bijux-iac'):
            current = self.repositories[name]['foundation_authority']
            self.assertNotIn('current_publication_app', current)
            self.assertEqual(current['historical_publication_app']['id'], 5768636)
            self.assertEqual(current['validation_bootstrap']['gitlab'], 'historical-replay-only')
            self.assertEqual(current['publication'], {
                'desired_owner': 'github', 'active_writer': 'none',
                'activation': 'separate-qualified-publication-control'})
            self.assertEqual(current['profiles']['github-owned']['publication_writer'], 'none')
            self.assertEqual(current['profiles'][current['default_profile']]['canonical_gitlab_execution'], 'prohibited')

    def test_iac_manual_validation_retains_exact_source_and_inactive_profile(self):
        entry = copy.deepcopy(self.repositories['bijux-iac'])
        entry['foundation_authority']['workflows']['infrastructure']['events'] = ['pull_request', 'workflow_dispatch']
        try:
            contract = MODULE.foundation_authority.validate_authority(entry)
        except ValueError as error:
            self.fail(f'read-only manual validation declaration was refused: {error}')
        self.assertEqual(contract['workflows']['infrastructure'], {
            'owner': 'bijux/bijux-iac', 'path': '.github/workflows/github-governance-plan.yml',
            'events': ['pull_request', 'workflow_dispatch'], 'app_id': 15368,
            'source_path': '.github/workflows/github-governance-plan.yml',
            'source_ref': 'qualified-accepted-repository-sha',
            'contexts': ['iac / contracts', 'iac / plan', 'iac / governance', 'iac / origin / execution origin'],
            'qualification': 'unverified',
        })
        candidate = MODULE.foundation_authority.candidate(entry, 'github-qualification', 'a' * 40)
        self.assertEqual(candidate['workflows']['infrastructure'], contract['workflows']['infrastructure'])
        self.assertEqual(candidate['contract_source']['sha'], 'a' * 40)
        self.assertFalse(candidate['activated'])
        self.assertEqual(candidate['provider_writes'], 0)
        self.assertEqual(candidate['required_contexts_applied'], [])
        self.assertEqual(contract['default_profile'], 'github-owned')
        self.assertEqual(candidate['prospective_profile']['integration_writer'], 'gitlab')
        self.assertEqual(candidate['prospective_profile']['publication_writer'], 'gitlab')
        self.assertEqual(candidate['prospective_profile']['required_contexts'], ['gitlab / validation'])

    def test_iac_infrastructure_events_and_source_identity_remain_closed(self):
        entry = copy.deepcopy(self.repositories['bijux-iac'])
        entry['foundation_authority']['workflows']['infrastructure']['events'] = ['pull_request', 'workflow_dispatch']
        try:
            MODULE.foundation_authority.validate_authority(entry)
        except ValueError as error:
            self.fail(f'admitted declaration must pass before corruption controls: {error}')
        cases = [('events', value) for value in (
            ['pull_request'], ['workflow_dispatch'], ['pull_request', 'workflow_dispatch', 'workflow_dispatch'],
            ['pull_request', 'workflow_dispatch', 'push'], ['pull_request', 'workflow_dispatch', 'merge_group'],
            ['pull_request', 'workflow_dispatch', 'pull_request_target'],
            ['pull_request', 'workflow_dispatch', 'pull_request_review'],
            ['pull_request', 'workflow_dispatch', 'schedule'],
            ['pull_request', 'workflow_dispatch', 'repository_dispatch'], 'workflow_dispatch', [True],
        )] + [
            ('owner', 'bijux/bijux-std'), ('path', '.github/workflows/publication-control.yml'),
            ('source_path', '.github/workflows/publication-control.yml'), ('source_ref', 'main'),
            ('source_ref', 'exact-accepted-std-sha'), ('app_id', 5768636), ('app_id', True),
            ('contexts', ['iac / contracts', 'iac / plan', 'iac / governance', 'iac / apply']),
            ('contexts', ['std / standard', 'std / report']), ('qualification', 'verified'),
        ]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                corrupted = copy.deepcopy(entry)
                corrupted['foundation_authority']['workflows']['infrastructure'][key] = value
                with self.assertRaises(ValueError):
                    MODULE.validate_manifest({'workflow_inventory': self.manifest['workflow_inventory'],
                                              'repositories': [corrupted]}, ['bijux-iac'])

    def test_closed_contract_rejects_identity_capability_and_writer_corruption(self):
        baseline = self.repositories['bijux-iac']
        def changed(path, value):
            entry = copy.deepcopy(baseline)
            current = entry
            for key in path[:-1]:
                current = current[key]
            current[path[-1]] = value
            return entry
        cases = [
            (['foundation_authority', 'schema'], True),
            (['foundation_authority', 'default_profile'], 'gitlab-owned'),
            (['foundation_authority', 'activated'], True),
            (['foundation_authority', 'identities', 'github', 'id'], True),
            (['foundation_authority', 'identities', 'gitlab', 'id'], 88950131),
            (['foundation_authority', 'profiles', 'frozen', 'integration_writer'], 'github'),
            (['foundation_authority', 'profiles', 'github-qualification', 'publication_writer'], 'github'),
            (['foundation_authority', 'profiles', 'github-owned', 'integration_writer'], ['github', 'gitlab']),
            (['foundation_authority', 'profiles', 'unknown'], {}),
            (['foundation_authority', 'workflows', 'common', 'app_id'], 5768636),
            (['standard_capabilities'], ['common']),
        ]
        for path, value in cases:
            with self.subTest(path=path), self.assertRaises(ValueError):
                MODULE.validate_manifest({'workflow_inventory': self.manifest['workflow_inventory'],
                                          'repositories': [changed(path, value)]}, ['bijux-iac'])
        product = copy.deepcopy(self.repositories['bijux-ontology'])
        product['foundation_authority'] = baseline['foundation_authority']
        with self.assertRaises(ValueError):
            MODULE.foundation_authority.validate_authority(product)

    def test_each_profile_projects_one_foundation_without_activation_or_required_check_changes(self):
        original = copy.deepcopy(self.manifest)
        for name in ('bijux-std', 'bijux-iac'):
            for profile in ('gitlab-owned', 'github-qualification', 'frozen', 'github-owned', 'github-validation'):
                with self.subTest(repository=name, profile=profile):
                    default = RENDERER.prepare_repo_files(name, self.manifest)
                    candidate = RENDERER.prepare_foundation_candidate(name, self.manifest, profile, 'a' * 40)
                    self.assertEqual(candidate['claim'], 'candidate-only')
                    self.assertFalse(candidate['activated'])
                    self.assertEqual(candidate['contract_source']['sha'], 'a' * 40)
                    self.assertEqual(candidate['required_contexts_applied'], [])
                    self.assertEqual(default, RENDERER.prepare_repo_files(name, self.manifest))
                    desired = candidate['prospective_profile']
                    self.assertEqual(desired['integration_writer'], 'none' if profile in {'frozen', 'github-validation'} else
                                     'github' if profile == 'github-owned' else 'gitlab')
                    self.assertEqual(candidate['prerequisites']['foundation_predecessor'],
                                     'bijux-std' if name == 'bijux-iac' else None)
        self.assertEqual(self.manifest, original)
        for sha in ('main', 'a' * 12, 'A' * 40, ''):
            with self.subTest(sha=sha), self.assertRaises(ValueError):
                RENDERER.prepare_foundation_candidate('bijux-std', self.manifest, 'github-owned', sha)
        for name, profile in (('bijux-atlas', 'github-owned'), ('bijux-std', 'unknown')):
            with self.assertRaises(ValueError):
                RENDERER.prepare_foundation_candidate(name, self.manifest, profile, 'a' * 40)

    def test_two_generations_have_exact_same_bytes_modes_and_unaffected_roster(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            output = Path(directory)
            for foundation in ('bijux-std', 'bijux-iac'):
                first = output / foundation / 'first'
                second = output / foundation / 'second'
                RENDERER.write_foundation_preview(first, self.manifest, foundation, 'github-owned', 'a' * 40)
                RENDERER.write_foundation_preview(second, self.manifest, foundation, 'github-owned', 'a' * 40)
                def files(root):
                    return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mode & 0o777)
                            for p in root.rglob('*') if p.is_file()}
                self.assertEqual(files(first), files(second))
                receipt = json.loads((first / 'candidate.json').read_text())
                self.assertEqual(len(receipt['unchanged_repositories']), len(self.repositories) - 1)
                self.assertEqual(set(receipt['unchanged_repositories']), set(self.repositories) - {foundation})
                self.assertEqual(receipt['provider_writes'], 0)
                for target in (first, second):
                    (target / 'source/.github/scripts/workflow_execution/foundation_authority.py').unlink()
                with self.assertRaises((ValueError, FileNotFoundError)):
                    MODULE.foundation_authority.verify_preview(ROOT, first, self.manifest, foundation, 'github-owned', 'a' * 40)

    def test_default_generated_payloads_preserve_accepted_defaults_except_declared_workflow_contracts(self):
        import hashlib
        sync, _ = MODULE.canonical_sources.owning_scripts(ROOT)
        baseline = json.loads((ROOT / 'tests/github_workflows/fixtures/foundation-default-projections.json').read_text())
        self.assertEqual(set(baseline['repositories']), set(self.repositories))
        admission = baseline['required_workflow_input_admission']
        self.assertEqual(set(admission), set(self.repositories))
        archives = baseline['archive_release_contract']
        native = baseline['std_native_producers']
        images = baseline['foundation_images']
        action_updates = baseline['shared_action_updates']
        consumer_reviews = baseline['current_head_consumer_reviews']
        ui_publication = baseline['ui_documentation_publication']
        self.assertEqual(set(ui_publication), {name for name, entry in self.repositories.items() if 'deploy-docs' in entry['workflow_allowlist']})
        self.assertTrue(all(set(paths) == {'.github/workflows/deploy-docs.yml'} for paths in ui_publication.values()))
        self.assertEqual(set(consumer_reviews), {'bijux-core', 'bijux-gnss'})
        self.assertTrue(all(set(paths) == {'.github/workflows/pr-approval-policy.yml'} for paths in consumer_reviews.values()))
        self.assertEqual(set(action_updates), {'bijux-atlas', 'bijux-canon', 'bijux-core', 'bijux-genomics', 'bijux-phylogenetics', 'bijux-pollenomics', 'bijux-proteomics', 'bijux-gnss'})
        self.assertTrue(all(set(paths) <= {'.github/workflows/release-github.yml', '.github/workflows/ci.yml'} for paths in action_updates.values()))
        self.assertEqual(set(images), {'bijux-std', 'bijux-iac'})
        self.assertTrue(all(set(paths) == {'.github/workflows/release-foundation-image.yml'} for paths in images.values()))
        self.assertEqual(set(native), {'bijux-std'})
        self.assertEqual(set(native['bijux-std']), {'.github/workflows/bijux-std.yml', '.github/workflows/review-decision.yml',
                                                  '.github/workflows/pr-approval-policy.yml', '.github/rulesets/main-branch-protection.json',
                                                  '.github/required-status-checks.md', '.github/workflows/github-policy.yml'})
        self.assertEqual(set(archives), {name for name, entry in self.repositories.items()
                                         if 'release-ghcr' in entry['workflow_allowlist']})
        self.assertTrue(all(set(paths) == {'.github/workflows/release-ghcr.yml'} for paths in archives.values()))
        for name, entry in self.repositories.items():
            with self.subTest(repository=name):
                generated = RENDERER.prepare_repo_files(name, self.manifest)
                sync.resolve_repository_checkout = lambda name: ROOT / 'artifacts/unselected-consumer'
                generated.update(sync.prepare_runtime_workflows(entry, self.manifest))
                digests = {path: None if body is None else hashlib.sha256(body).hexdigest()
                           for path, body in sorted(generated.items())}
                self.assertEqual(set(admission[name]), {'.github/workflows/bijux-std.yml',
                                                        '.github/workflows/github-policy.yml'})
                self.assertEqual(digests, {**baseline['repositories'][name], **admission[name], **archives.get(name, {}), **native.get(name, {}), **images.get(name, {}), **action_updates.get(name, {}), **consumer_reviews.get(name, {}), **ui_publication.get(name, {})})

    def test_preview_rejects_a_manifest_omission_shared_by_both_runs(self):
        incomplete = copy.deepcopy(self.manifest)
        incomplete['repositories'] = [entry for entry in incomplete['repositories'] if entry['name'] != 'bijux.github.io']
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, 'complete owning source manifest'):
                MODULE.foundation_authority.preview_files(ROOT, incomplete, 'bijux-std', 'github-owned', 'a' * 40)

    def test_candidate_workflow_events_match_owned_projection(self):
        sync, _ = MODULE.canonical_sources.owning_scripts(ROOT)
        sync.resolve_repository_checkout = lambda name: ROOT / 'artifacts/unselected-consumer'
        for name in ('bijux-std', 'bijux-iac'):
            runtime = sync.prepare_runtime_workflows(self.repositories[name], self.manifest)
            contract = MODULE.foundation_authority.validate_authority(self.repositories[name])
            for declaration in contract['workflows'].values():
                if declaration['owner'] != 'bijux/bijux-std':
                    continue
                with self.subTest(repository=name, workflow=declaration['path']):
                    document = MODULE.parse_workflow(runtime[declaration['path']], declaration['path'])
                    self.assertEqual(set(document['on']), set(declaration['events']))
