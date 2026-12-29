"""The optional token-read observation stays in the existing owning job."""
import unittest

from .test_composition import COMPOSE


class ArtifactAccessCompositionTests(unittest.TestCase):
    def test_probe_is_scoped_to_owning_standard_without_a_new_job(self):
        own = COMPOSE.compose(include_github_policy=True)
        shared = COMPOSE.compose()
        name = 'Observe cross-repository artifact read using the job token'
        steps = [step for step in own['jobs']['checks']['steps'] if step.get('name') == name]
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]['if'], "${{ matrix.check == 'standard' }}")
        self.assertEqual(steps[0]['env'], {'GH_TOKEN': '${{ github.token }}'})
        self.assertIn('bijux_ci.runtime.artifact_access', steps[0]['run'])
        self.assertFalse(any(step.get('name') == name for step in shared['jobs']['checks']['steps']))
        self.assertEqual(set(own['jobs']), {'input-plan','checks','contract-discovery','github-policy','report'})
        self.assertNotIn('navigation',own['jobs'])
        self.assertNotIn('navigation',shared['jobs'])
        retained = [step for step in own['jobs']['checks']['steps'] if 'provider-independent-bootstrap' in step.get('name', '')]
        self.assertEqual(len(retained), 1)
        self.assertIn('cross-repository-artifact-read.json', retained[0]['with']['path'])


if __name__ == '__main__':
    unittest.main()
