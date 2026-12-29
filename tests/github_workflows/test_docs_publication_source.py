"""Verify standards projection delegates documentation publication to UI."""
from __future__ import annotations

import copy
import json
import unittest

from .policy_fixtures import MODULE, ROOT


class DocumentationPublicationSourceTests(unittest.TestCase):
    def test_all_registered_publishers_preserve_admission_and_delegate_to_ui(self):
        source = MODULE.parse_workflow(
            (ROOT / 'shared/bijux-gh/workflows/deploy-docs.yml').read_bytes(), 'deploy-docs'
        )
        manifest = json.loads((ROOT / '.github/standards/repo-config.manifest.json').read_text())
        publishers = [repo for repo in manifest['repositories'] if 'deploy-docs' in repo['workflow_allowlist']]
        self.assertEqual(len(publishers), 12)
        original = copy.deepcopy(source)
        for repo in publishers:
            with self.subTest(repository=repo['name']):
                projected = MODULE.project_publication_entrypoints(
                    'deploy-docs', source, repo['workflow_execution_policy']
                )
                self.assertEqual(set(projected['on']), {'workflow_dispatch'})
                self.assertTrue(projected['on']['workflow_dispatch']['inputs']['accepted_commit']['required'])
                self.assertEqual(projected['jobs']['publication_admission'],
                                 MODULE.publication.controller_admission_job('deploy-docs'))
                delegated = projected['jobs']['publish']
                self.assertRegex(delegated['uses'],
                    r'^bijux/bijux-ui/\.github/workflows/deploy-documentation\.yml@[0-9a-f]{40}$')
                self.assertEqual(delegated['needs'], 'publication_admission')
                self.assertIn("needs.publication_admission.result == 'success'", delegated['if'])
                self.assertIn("github.event_name == 'workflow_dispatch'", delegated['if'])
                self.assertIn("github.ref == 'refs/heads/main'", delegated['if'])
                self.assertEqual(delegated['with'], {'accepted_commit': '${{ inputs.accepted_commit }}'})
                self.assertEqual(delegated['permissions'], {
                    'contents': 'read', 'checks': 'read', 'pages': 'write', 'id-token': 'write'
                })
                self.assertEqual(MODULE.project_publication_entrypoints(
                    'deploy-docs', projected, repo['workflow_execution_policy']), projected)
        self.assertEqual(source, original)
