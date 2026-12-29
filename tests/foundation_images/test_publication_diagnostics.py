"""Only explicitly sanitized publication diagnostics leave a failed job."""
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / 'shared/bijux-gh/workflows/release-foundation-image.yml'


class PublicationDiagnosticsTests(unittest.TestCase):
    def test_failed_promotion_uploads_only_named_sanitized_files(self):
        workflow = json.loads(WORKFLOW.read_text())
        promote = workflow['jobs']['promote']
        steps = promote['steps']
        failures = [step for step in steps if step.get('if') == '${{ failure() }}']
        self.assertEqual(len(failures), 1)
        step = failures[0]
        self.assertEqual(step['uses'], 'actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f')
        self.assertEqual(step['with']['name'],
                         'foundation-image-promotion-failure-${{ github.run_id }}-${{ github.run_attempt }}')
        root = 'artifacts/foundation-images/work/publication-diagnostics/'
        self.assertEqual(step['with']['path'].splitlines(),
                         [root + 'promotion-failure.json', root + 'commands-status.json'])
        self.assertEqual(step['with']['if-no-files-found'], 'warn')
        self.assertLess(steps.index(step), next(i for i, item in enumerate(steps)
                        if item.get('name', '').startswith('Retain foundation-image-promotion-')))
        success = next(item for item in steps
                       if item.get('name', '').startswith('Retain foundation-image-promotion-'))
        self.assertEqual(success['if'], "${{ inputs.operation == 'promote' }}")
        bootstrap = next(item for item in steps
                         if item.get('name', '').startswith('Retain foundation-image-bootstrap-'))
        self.assertEqual(bootstrap['if'], "${{ inputs.operation == 'bootstrap' }}")
        self.assertEqual(bootstrap['with']['path'], 'artifacts/foundation-images/work/bootstrap/bootstrap.json')


if __name__ == '__main__':
    unittest.main()
