from __future__ import annotations

import copy
import os
import unittest
from unittest import mock

from .policy_fixtures import INVENTORY, MODULE, ROOT, manifest

with mock.patch.dict(os.environ, {'BIJUX_STD_REPO': str(ROOT)}):
    from tests.test_build_repo_manifest import MODULE as BUILDER


class FoundationImageProjectionTests(unittest.TestCase):
    @staticmethod
    def guarded_workflow():
        checkout = {'name': 'Checkout', 'uses': 'actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1',
                    'with': {'ref': '${{ github.sha }}', 'persist-credentials': False}}
        env = {
            'GH_TOKEN': '${{ github.token }}', 'FOUNDATION_INPUTS_JSON': '${{ toJSON(inputs) }}',
            'FOUNDATION_PUBLICATION_ENABLED': "${{ vars.BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED || '' }}",
            'FOUNDATION_CONTROLLER_REVISION': "${{ vars.BIJUX_FOUNDATION_CONTROLLER_REVISION || '' }}",
            'PUBLICATION_REPOSITORY': '${{ github.repository }}', 'PUBLICATION_EVENT': '${{ github.event_name }}',
            'PUBLICATION_REF': '${{ github.ref }}', 'PUBLICATION_ACTOR': '${{ github.actor }}',
            'PUBLICATION_ACTOR_ID': '${{ github.actor_id }}', 'PUBLICATION_TRIGGERING_ACTOR': '${{ github.triggering_actor }}',
            'PUBLICATION_CONTROLLER_ACTOR_ID': "${{ vars.BIJUX_PUBLICATION_ACTOR_ID || '' }}",
            'PUBLICATION_COMMIT': '${{ inputs.accepted_commit }}', 'PUBLICATION_RUN_SHA': '${{ github.sha }}',
            'PUBLICATION_WORKFLOW': 'release-foundation-image', 'PUBLICATION_TAG': '${{ inputs.release_tag }}',
        }
        def guard(stage):
            return {'name': 'Authorize current admitted image promotion',
                    'run': 'python3 -B "${FOUNDATION_SHARED_ROOT}/bijux-gh/scripts/foundation_image/cli.py" promotion-admission',
                    'env': {**env, 'FOUNDATION_PUBLICATION_STAGE': stage, 'PUBLICATION_COMMIT': '${{ github.sha }}' if stage == 'release-mapping' else '${{ inputs.accepted_commit }}'}}
        jobs = {name: {'permissions': {'contents': 'read'}, 'steps': [copy.deepcopy(checkout)]}
                for name in ('prepare', 'build_amd64', 'build_arm64', 'assemble', 'candidate_origin', 'promote', 'release_origin')}
        jobs['candidate_origin']['permissions'].update({'attestations': 'write', 'id-token': 'write'})
        jobs['promote'].update({'if': "${{ (inputs.operation == 'bootstrap' || inputs.operation == 'promote') && vars.BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED == 'true' }}",
                                'needs': ['prepare'], 'permissions': {'contents': 'read', 'packages': 'write'},
                                'steps': [copy.deepcopy(checkout), guard('promotion')]})
        jobs['release_origin'].update({'if': "${{ !cancelled() && needs.prepare.result == 'success' && (inputs.operation == 'repair-mapping' || (inputs.operation == 'promote' && needs.promote.result == 'success')) && vars.BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED == 'true' }}",
                                       'needs': ['prepare', 'promote'], 'permissions': {'contents': 'write', 'attestations': 'write', 'id-token': 'write'},
                                       'steps': [copy.deepcopy(checkout), guard('release-mapping')]})
        return {'on': {'workflow_dispatch': {'inputs': {'release_tag': {'type': 'string'}}}, 'workflow_call': None},
                'concurrency': {'group': 'foundation-publication-${{ github.repository }}', 'cancel-in-progress': False},
                'env': {'FOUNDATION_SHARED_ROOT': "${{ github.repository == 'bijux/bijux-std' && 'shared' || '.bijux/shared' }}"},
                'jobs': jobs}

    def test_allowlist_is_scoped_to_the_two_foundations(self):
        for name in ('bijux-std', 'bijux-iac', 'bijux-atlas', 'bijux-ui'):
            with self.subTest(repository=name):
                allowed = BUILDER.derive_workflow_allowlist(name, [], {}, INVENTORY)
                self.assertEqual('release-foundation-image' in allowed,
                                 name in {'bijux-std', 'bijux-iac'})
                self.assertNotIn('release-ghcr', allowed)

    def test_third_repository_cannot_select_foundation_workflow(self):
        for policy in ({'schema': 1}, None):
            value = manifest(name='bijux-atlas')
            row = value['repositories'][0]
            row['workflow_allowlist'].append('release-foundation-image')
            if policy is None:
                del row['workflow_execution_policy']
            else:
                row['workflow_execution_policy'] = copy.deepcopy(policy)
            with self.subTest(policy=policy), self.assertRaisesRegex(ValueError, 'restricted to Std and IaC'):
                MODULE.validate_manifest(value, ['bijux-atlas'])

    def test_foundations_can_select_manual_controlled_capability(self):
        for name in ('bijux-std', 'bijux-iac'):
            value = manifest(name=name)
            row = value['repositories'][0]
            row['workflow_allowlist'].append('release-foundation-image')
            row['workflow_execution_policy'] = {'schema': 1, 'publication_entrypoints': {
                'release-foundation-image': {'mode': 'manual-only', 'controller': 'iac'}}}
            with self.subTest(repository=name):
                self.assertEqual(MODULE.validate_manifest(value, [name])[name], row['workflow_execution_policy'])

    def test_foundation_requires_explicit_manual_controller(self):
        for policy in (None, {'schema': 1}, {'schema': 1, 'publication_entrypoints': {
                'release-foundation-image': {'mode': 'canonical'}}}):
            value = manifest(name='bijux-iac')
            row = value['repositories'][0]
            row['workflow_allowlist'].append('release-foundation-image')
            if policy is None:
                del row['workflow_execution_policy']
            else:
                row['workflow_execution_policy'] = copy.deepcopy(policy)
            with self.subTest(policy=policy), self.assertRaisesRegex(ValueError, 'manual IaC-controlled'):
                MODULE.validate_manifest(value, ['bijux-iac'])

    def test_projection_keeps_candidate_jobs_read_only_and_guards_both_writers(self):
        source = self.guarded_workflow()
        policy = {'schema': 1, 'publication_entrypoints': {'release-foundation-image': {'mode': 'manual-only', 'controller': 'iac'}}}
        original = copy.deepcopy(source)
        projected = MODULE.project_publication_entrypoints('release-foundation-image', source, policy)
        self.assertEqual(projected['jobs'], source['jobs'])
        self.assertNotIn('workflow_call', projected['on'])
        self.assertNotIn('publication_admission', projected['jobs'])
        self.assertEqual(source, original)
        self.assertEqual(MODULE.project_publication_entrypoints('release-foundation-image', projected, policy), projected)

    def test_projection_refuses_bypassed_guard_or_candidate_writer(self):
        policy = {'schema': 1, 'publication_entrypoints': {'release-foundation-image': {'mode': 'manual-only', 'controller': 'iac'}}}
        changes = [
            lambda w: w['concurrency'].update({'cancel-in-progress': True}),
            lambda w: w['concurrency'].update({'group': 'per-version-${{ inputs.release_tag }}'}),
            lambda w: w['jobs']['build_amd64']['permissions'].update({'packages': 'write'}),
            lambda w: w['jobs']['promote'].update({'if': '${{ true }}'}),
            lambda w: w['jobs']['promote'].update({'if': "${{ inputs.operation == 'bootstrap' || inputs.operation == 'promote' && vars.BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED == 'true' }}"}),
            lambda w: w['jobs']['release_origin'].update({'if': "${{ (inputs.operation == 'bootstrap' || inputs.operation == 'promote') && vars.BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED == 'true' && needs.promote.result == 'success' }}"}),
            lambda w: w['jobs']['release_origin'].update({'needs': ['prepare']}),
            lambda w: w['jobs']['promote']['steps'][1]['env'].update({'PUBLICATION_COMMIT': '${{ github.sha }}'}),
            lambda w: w['jobs']['release_origin']['steps'][1].update({'if': '${{ false }}'}),
            lambda w: w['jobs']['promote']['steps'].insert(0, {'run': 'echo pre-admission'}),
            lambda w: w['jobs']['build_arm64']['steps'][0]['with'].update({'persist-credentials': True}),
        ]
        for mutate in changes:
            source = self.guarded_workflow()
            mutate(source)
            with self.subTest(mutation=mutate), self.assertRaises(ValueError):
                MODULE.project_publication_entrypoints('release-foundation-image', source, policy)

    def test_actual_source_uses_the_guarded_seven_job_projection(self):
        path = ROOT / 'shared/bijux-gh/workflows/release-foundation-image.yml'
        source = MODULE.parse_workflow(path.read_bytes(), 'release-foundation-image')
        policy = {'schema': 1, 'publication_entrypoints': {'release-foundation-image': {'mode': 'manual-only', 'controller': 'iac'}}}
        projected = MODULE.project_publication_entrypoints('release-foundation-image', source, policy)
        self.assertEqual(projected['jobs'], source['jobs'])

    def test_renamed_foundation_image_publishers_are_refused(self):
        policy = {'schema': 1, 'publication_entrypoints': {'release-foundation-image': {'mode': 'manual-only', 'controller': 'iac'}}}
        for command in ('promote', 'publish-mapping'):
            document = {'jobs': {'ship': {'steps': [{'run': f'python3 -B "${{ROOT}}/foundation_image/cli.py" {command}'}]}}}
            with self.subTest(command=command), self.assertRaisesRegex(ValueError, 'renamed publisher'):
                MODULE.validate_publication_calls({'.github/workflows/renamed.yml': document}, policy)


if __name__ == '__main__':
    unittest.main()
