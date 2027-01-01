"""Verify that Std delegates optional documentation targets to UI."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / 'shared'


class DocumentationMakeDelegation(unittest.TestCase):
    def setUp(self):
        artifacts = ROOT / 'artifacts/tests/documentation-make-delegation'
        artifacts.mkdir(parents=True, exist_ok=True)
        self.scratch = tempfile.TemporaryDirectory(dir=artifacts)
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.ui = self.root / 'ui source'
        module = self.ui / 'v1/makes/common/docs.mk'
        module.parent.mkdir(parents=True)
        module.write_text('.PHONY: docs docs-check\ndocs docs-check:\n\t@echo "ui target: $@"\n')

    def make(self, components, *arguments):
        (self.root / 'Makefile').write_text(
            f'BIJUX_MAKE_COMPONENTS := {components}\ninclude {SHARED}/bijux-makes/bijux.mk\n')
        environment = dict(os.environ)
        environment.pop('BIJUX_UI_ROOT', None)
        return subprocess.run(['make', '--no-print-directory', *arguments], cwd=self.root,
                              env=environment, text=True, capture_output=True, timeout=30)

    def test_non_documentation_consumers_do_not_need_ui(self):
        run = self.make('', 'help')
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('doctor', run.stdout)

    def test_documentation_requires_a_selected_ui_checkout(self):
        run = self.make('docs', 'docs')
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('BIJUX_UI_ROOT', run.stderr)
        self.assertIn('bijux-ui', run.stderr)

    def test_documentation_targets_delegate_to_selected_ui(self):
        for target in ('docs', 'docs-check'):
            with self.subTest(target=target):
                run = self.make('docs', f'BIJUX_UI_ROOT={self.ui}', target)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertIn(f'ui target: {target}', run.stdout)


if __name__ == '__main__':
    unittest.main()
