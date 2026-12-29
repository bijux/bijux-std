"""Project the accepted current-head approval evaluator only where selected."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from .policy_fixtures import source_fixture


class ConsumerReviewProjectionTests(unittest.TestCase):
    def test_selected_consumers_use_the_read_only_current_head_evaluator(self):
        with tempfile.TemporaryDirectory() as workspace:
            source, owned = source_fixture(workspace)
            for repository in ('bijux-core', 'bijux-gnss'):
                with self.subTest(repository=repository):
                    expected, _ = owned.verification.expected_projection(source, Path(workspace) / repository, repository)
                    raw = expected['.github/workflows/pr-approval-policy.yml']
                    doc = owned.parse_workflow(raw, repository)
                    self.assertEqual(set(doc['on']), {'pull_request_target', 'pull_request_review'})
                    self.assertEqual(doc['permissions'], {'contents': 'read', 'pull-requests': 'read'})
                    self.assertEqual(set(doc['jobs']), {'pr-approval'})
                    approval = doc['jobs']['pr-approval']
                    self.assertIn('policy / pr approval', approval['name'])
                    self.assertIn('Evaluate complete current-head human review evidence', approval['steps'][0]['run'])
                    self.assertNotIn('uses', approval['steps'][0])
                    self.assertNotIn('GH_EVENT_PATH', approval['steps'][0]['env'])
                    self.assertIn("pr.get('state')=='open'", approval['steps'][0]['run'])
            expected, _ = owned.verification.expected_projection(source, Path(workspace) / 'bijux-atlas', 'bijux-atlas')
            self.assertNotIn(b'Evaluate complete current-head human review evidence',
                             expected['.github/workflows/pr-approval-policy.yml'])

    def test_review_selection_alone_enables_runtime_projection(self):
        with tempfile.TemporaryDirectory() as workspace:
            source, owned = source_fixture(workspace)
            path = source / '.github/standards/repo-config.manifest.json'
            manifest = json.loads(path.read_text())
            atlas = next(row for row in manifest['repositories'] if row['name'] == 'bijux-atlas')
            atlas['workflow_execution_policy'] = {'schema': 1, 'review_decision': 'current-head'}
            path.write_text(json.dumps(manifest, indent=2) + '\n')
            self.assertTrue(owned.verification.requires_parser(source, 'bijux-atlas'))
            expected, _ = owned.verification.expected_projection(source, Path(workspace) / 'atlas', 'bijux-atlas')
            self.assertIn(b'Evaluate complete current-head human review evidence',
                          expected['.github/workflows/pr-approval-policy.yml'])

    def test_selection_is_closed_and_requires_the_managed_approval_workflow(self):
        with tempfile.TemporaryDirectory() as workspace:
            source, owned = source_fixture(workspace)
            manifest = json.loads((source / '.github/standards/repo-config.manifest.json').read_text())
            core = next(row for row in manifest['repositories'] if row['name'] == 'bijux-core')
            broken = copy.deepcopy(core)
            broken['workflow_allowlist'].remove('pr-approval-policy')
            with self.assertRaisesRegex(ValueError, 'requires the managed approval workflow'):
                owned.validate_policy(broken, {row['id'] for row in manifest['workflow_inventory']['managed_workflows']})
            broken = copy.deepcopy(core)
            broken['workflow_execution_policy']['review_decision'] = 'unreviewed'
            with self.assertRaisesRegex(ValueError, 'review_decision'):
                owned.validate_policy(broken, {row['id'] for row in manifest['workflow_inventory']['managed_workflows']})
