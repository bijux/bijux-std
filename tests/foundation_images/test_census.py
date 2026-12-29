"""The supporting source roster is declared by the owner, not by an artifact."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-checks'))
sys.path.insert(0,str(ROOT/'shared/bijux-gh/scripts'))
from foundation_image import census
from foundation_image.source import captured


class SourceCensusTests(unittest.TestCase):
    def tree(self):
        names=subprocess.check_output(['git','-C',str(ROOT),'ls-tree','-r','--name-only','HEAD'],text=True).splitlines()
        return [*names,'.github/workflows/release-foundation-image.yml',
                *('shared/bijux-gh/scripts/foundation_image/'+name for name in census.BUILD_INPUTS)]

    def test_missing_declared_inputs_refuse_and_new_owned_members_are_never_filtered(self):
        names=self.tree();selected=census.paths('bijux/bijux-std',names)
        self.assertIn('.github/workflows/release-foundation-image.yml',selected)
        with self.assertRaises(ValueError):census.paths('bijux/bijux-std',[p for p in names if p!='LICENSE'])
        additional='shared/bijux-gh/scripts/foundation_image/owned_reader.py'
        self.assertIn(additional,census.paths('bijux/bijux-std',[*names,additional]))
        with self.assertRaises(ValueError):census.paths('bijux/bijux-atlas',names)

    def test_builder_code_lock_and_import_adapter_are_mandatory_source_inputs(self):
        names=self.tree();selected=census.paths('bijux/bijux-std',names)
        for name in census.BUILD_INPUTS:
            path='shared/bijux-gh/scripts/foundation_image/'+name
            self.assertIn(path,selected)
            with self.subTest(path=path),self.assertRaises(ValueError):
                census.paths('bijux/bijux-std',[item for item in names if item!=path])

    def test_bootstrap_module_is_captured_without_changing_historical_rosters(self):
        bootstrap='shared/bijux-gh/scripts/foundation_image/bootstrap.py'
        historical=[name for name in self.tree() if name!=bootstrap]
        old=set(census.paths('bijux/bijux-std',historical))
        current=set(census.paths('bijux/bijux-std',[*historical,bootstrap]))
        self.assertEqual(current-old,{bootstrap})

    def test_physical_bytes_are_bound_to_each_independent_git_blob(self):
        owner=ROOT/'artifacts/foundation-images/census-controls';owner.mkdir(parents=True,exist_ok=True)
        selected=census.paths('bijux/bijux-std',self.tree())
        with tempfile.TemporaryDirectory(dir=owner) as name:
            root=Path(name);rows=[]
            for path in selected:
                body=('owned input '+path+'\n').encode();target=root/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(body)
                oid=hashlib.sha1(b'blob '+str(len(body)).encode()+b'\0'+body).hexdigest()
                rows.append(('100644 blob '+oid+'\t'+path).encode()+b'\0')
            def git(root,*args):return b'a'*40+b'\n' if args[0]=='rev-parse' else b''.join(rows)
            result=census.observe(root,'bijux/bijux-std','a'*40,git=git,capture=captured)
            self.assertEqual(set(result['files']),set(selected))
            (root/'LICENSE').write_text('independent change')
            with self.assertRaisesRegex(ValueError,'Git blob'):
                census.observe(root,'bijux/bijux-std','a'*40,git=git,capture=captured)
