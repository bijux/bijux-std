"""The candidate workflow preserves only bounded build diagnostics on failure."""
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / 'shared/bijux-gh/workflows/release-foundation-image.yml'


class BuildDiagnosticsTests(unittest.TestCase):
    def test_failed_platforms_upload_only_named_diagnostics(self):
        workflow = json.loads(WORKFLOW.read_text())
        self.assertEqual(set(workflow['jobs']), {
            'prepare', 'build_amd64', 'build_arm64', 'assemble',
            'candidate_origin', 'promote', 'release_origin',
        })
        for arch in ('amd64', 'arm64'):
            with self.subTest(arch=arch):
                job = workflow['jobs']['build_' + arch]
                self.assertEqual(job['permissions'], {'contents': 'read'})
                failure = [step for step in job['steps'] if step.get('if') == '${{ failure() }}']
                self.assertEqual(len(failure), 1)
                step = failure[0]
                self.assertEqual(step['uses'], 'actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f')
                self.assertEqual(step['with']['name'],
                                 'foundation-image-failure-' + arch + '-${{ github.run_id }}-${{ github.run_attempt }}')
                root = 'artifacts/foundation-images/work/linux-' + arch + '/'
                self.assertEqual(set(step['with']['path'].splitlines()), {
                    root + name for name in ('failure.json', 'commands.json', 'builder.json',
                                             'build-intent.json', '*.stdout', '*.stderr')
                })
                self.assertEqual(step['with']['if-no-files-found'], 'warn')
                success = next(item for item in job['steps'] if item.get('name', '').startswith('Retain foundation-image-platform-'))
                self.assertNotIn('if', success)
                self.assertEqual(len(success['with']['path'].splitlines()), 8)


if __name__ == '__main__':
    unittest.main()
