"""Complete native workspace membership stays outside the README declaration."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
with patch.object(sys,'path',[str(ROOT/'shared/bijux-readme'),*sys.path]):
    from bijux_readme import discovery

class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'artifacts/readme-contract').mkdir(parents=True,exist_ok=True)
        folder=tempfile.TemporaryDirectory(dir=ROOT/'artifacts/readme-contract');self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)

    def write(self,name,body):
        path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(body)

    def test_rust_complete_members_and_native_exclusions(self):
        self.write('Cargo.toml','[workspace]\nmembers=["crates/*"]\nexclude=["crates/private"]\n')
        for name in ('one','two','private'):
            self.write('crates/'+name+'/Cargo.toml','[package]\nname="'+name+'"\n')
        self.assertEqual(discovery.discover(self.root,'rust'),['crates/one/Cargo.toml','crates/two/Cargo.toml'])

    def test_python_native_workspace_and_existing_catalogue(self):
        self.write('pyproject.toml','[tool.uv.workspace]\nmembers=["packages/*"]\n[tool.reader]\npackages=["one"]\nbadge_packages=["one"]\n')
        self.write('packages/one/pyproject.toml','[project]\nname="one"\n')
        self.assertEqual(discovery.discover(self.root,'python'),['packages/one/pyproject.toml'])
        self.assertEqual(discovery.discover(self.root,'python',workspace_key='reader'),['packages/one/pyproject.toml'])
        self.assertEqual(discovery.python_public(self.root,['packages/one/pyproject.toml'],'reader'),['packages/one/pyproject.toml'])
        self.assertEqual(discovery.python_public(self.root,['packages/one/pyproject.toml'],None),[])
        self.assertEqual(discovery.discover(self.root,'docs'),[])

    def test_missing_escaping_recursive_and_aliased_members_refuse(self):
        for member in ('missing/*','../outside','**/crate'):
            self.write('Cargo.toml','[workspace]\nmembers=["'+member+'"]\n')
            with self.subTest(member=member),self.assertRaises(ValueError):discovery.discover(self.root,'rust')
        self.write('physical/Cargo.toml','[package]\nname="one"\n')
        (self.root/'alias').symlink_to('physical',target_is_directory=True)
        self.write('Cargo.toml','[workspace]\nmembers=["alias"]\n')
        with self.assertRaises(ValueError):discovery.discover(self.root,'rust')
