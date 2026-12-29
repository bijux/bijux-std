"""Std requires a pinned UI source before delegating documentation checks."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / 'shared/bijux-checks/scripts/verify-documentation-components.sh'


class DocumentationComponentTests(unittest.TestCase):
    def setUp(self):
        parent=ROOT/'artifacts/tests/documentation-components'
        parent.mkdir(parents=True,exist_ok=True)
        self.directory=tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name)
        subprocess.run(['git','init','-q',str(self.root)],check=True)
        self.pins=self.root/'.github/standards';self.pins.mkdir(parents=True)
        (self.pins/'bijux-std.sha').write_text('a'*40+'\n')
        subprocess.run(['git','-C',str(self.root),'add','.github'],check=True)
        self.env={key:value for key,value in os.environ.items() if not key.startswith(('BIJUX_STD_','BIJUX_UI_'))}

    def run_guard(self,**values):
        return subprocess.run(['bash',str(GUARD)],cwd=self.root,env={**self.env,**values},text=True,capture_output=True)

    def test_legacy_selection_requires_ui_migration_before_fetch(self):
        result=self.run_guard()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('documentation moved to bijux-ui',result.stderr)
        self.assertFalse((self.root/'artifacts').exists())

    def test_ui_pin_requires_tracked_regular_full_sha(self):
        pin=self.pins/'bijux-ui.sha';pin.write_text('b'*40+'\n')
        result=self.run_guard(BIJUX_UI_ROOT=str(self.root/'ui'),BIJUX_UI_REF='b'*40)
        self.assertNotEqual(result.returncode,0)
        subprocess.run(['git','-C',str(self.root),'add',str(pin.relative_to(self.root))],check=True)
        pin.write_text('invalid\n')
        result=self.run_guard(BIJUX_UI_ROOT=str(self.root/'ui'),BIJUX_UI_REF='b'*40)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('full lowercase source SHAs',result.stderr)
        self.assertFalse((self.root/'artifacts').exists())

    def test_ui_checkout_reference_must_match_pin_before_fetch(self):
        pin=self.pins/'bijux-ui.sha';pin.write_text('b'*40+'\n')
        subprocess.run(['git','-C',str(self.root),'add',str(pin.relative_to(self.root))],check=True)
        result=self.run_guard(BIJUX_UI_ROOT=str(self.root/'ui'),BIJUX_UI_REF='c'*40)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('exact declared checkout and reference',result.stderr)
        self.assertFalse((self.root/'artifacts').exists())

    def test_local_source_bypass_refuses_before_fetch(self):
        result=self.run_guard(BIJUX_STD_LOCAL_VERIFY='1')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('accepted Std and UI sources',result.stderr)
        self.assertFalse((self.root/'artifacts').exists())


if __name__ == '__main__':
    unittest.main()
