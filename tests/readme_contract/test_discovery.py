"""Complete native workspace membership stays outside the README declaration."""
from pathlib import Path
import json
import shutil
import subprocess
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

    def test_excluded_workspace_manifest_is_not_read(self):
        self.write('Cargo.toml','[workspace]\nmembers=["crates/*"]\nexclude=["crates/excluded"]\n')
        self.write('crates/visible/Cargo.toml','[package]\nname="visible"\nversion="0.1.0"\n')
        self.write('crates/excluded/Cargo.toml','not valid TOML [')
        self.assertEqual(discovery.discover(self.root,'rust'),['crates/visible/Cargo.toml'])

    def test_implicit_local_path_members_are_discovered_transitively(self):
        self.write('Cargo.toml','[workspace]\n[package]\nname="root"\nversion="0.1.0"\n[dependencies]\nhelper={path="helper"}\n')
        self.write('helper/Cargo.toml','[package]\nname="helper"\nversion="0.1.0"\n[dependencies]\nleaf={path="../leaf"}\n')
        self.write('leaf/Cargo.toml','[package]\nname="leaf"\nversion="0.1.0"\n')
        self.assertEqual(discovery.discover(self.root,'rust'),['Cargo.toml','helper/Cargo.toml','leaf/Cargo.toml'])

    def test_workspace_inherited_path_and_excluded_dependency(self):
        self.write('Cargo.toml','[workspace]\nmembers=["app"]\nexclude=["private"]\n[workspace.dependencies]\nhelper={path="helper"}\n')
        self.write('app/Cargo.toml','[package]\nname="app"\nversion="0.1.0"\n[dependencies]\nhelper.workspace=true\nprivate={path="../private"}\n')
        self.write('helper/Cargo.toml','[package]\nname="helper"\nversion="0.1.0"\n')
        self.write('private/Cargo.toml','not valid TOML [')
        self.assertEqual(discovery.discover(self.root,'rust'),['app/Cargo.toml','helper/Cargo.toml'])

    def test_standalone_package_does_not_claim_local_dependencies_as_workspace_members(self):
        self.write('Cargo.toml','[package]\nname="root"\nversion="0.1.0"\n[dependencies]\nhelper={path="helper"}\n')
        self.write('helper/Cargo.toml','[package]\nname="helper"\nversion="0.1.0"\n')
        self.assertEqual(discovery.discover(self.root,'rust'),['Cargo.toml'])

    def test_transitive_workspace_members_and_native_parity_when_available(self):
        self.write('Cargo.toml','[workspace]\nmembers=["app"]\n[workspace.dependencies]\nhelper={path="helper"}\n')
        self.write('app/Cargo.toml','[package]\nname="app"\nversion="0.1.0"\n[dependencies]\nhelper.workspace=true\n')
        self.write('helper/Cargo.toml','[package]\nname="helper"\nversion="0.1.0"\n[dependencies]\nleaf={path="../leaf"}\n')
        self.write('leaf/Cargo.toml','[package]\nname="leaf"\nversion="0.1.0"\n')
        for name in ('app','helper','leaf'): self.write(name+'/src/lib.rs','pub fn answer() {}\n')
        before = {path.relative_to(self.root).as_posix():path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        observed = discovery.discover(self.root,'rust')
        self.assertEqual(observed,['app/Cargo.toml','helper/Cargo.toml','leaf/Cargo.toml'])
        self.assertEqual(before,{path.relative_to(self.root).as_posix():path.read_bytes() for path in self.root.rglob('*') if path.is_file()})
        if not shutil.which('cargo'):
            return
        run = subprocess.run(['cargo','metadata','--offline','--no-deps','--format-version','1'],cwd=self.root,capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)
        data = json.loads(run.stdout); members = set(data['workspace_members'])
        native = sorted(Path(row['manifest_path']).relative_to(self.root).as_posix() for row in data['packages'] if row['id'] in members)
        self.assertEqual(observed,native)

    def test_workspace_membership_control_without_cargo(self):
        with patch.object(shutil, 'which', return_value=None):
            self.test_transitive_workspace_members_and_native_parity_when_available()

    def test_python_native_workspace_and_existing_catalogue(self):
        self.write('pyproject.toml','[tool.uv.workspace]\nmembers=["packages/*"]\n[tool.reader]\npackages=["one"]\nbadge_packages=["one"]\n')
        self.write('packages/one/pyproject.toml','[project]\nname="one"\n')
        self.assertEqual(discovery.discover(self.root,'python'),['packages/one/pyproject.toml'])
        self.assertEqual(discovery.discover(self.root,'python',workspace_key='reader'),['packages/one/pyproject.toml'])
        self.assertEqual(discovery.python_public(self.root,['packages/one/pyproject.toml'],'reader'),['packages/one/pyproject.toml'])
        self.assertEqual(discovery.python_public(self.root,['packages/one/pyproject.toml'],None),[])
        self.assertEqual(discovery.discover(self.root,'docs'),[])

    def test_python_catalogue_uses_existing_badge_fallback_without_publishing_docs_package(self):
        self.write('pyproject.toml','[tool.reader]\npackages=["one","docs"]\ndocs_package="docs"\n')
        self.write('packages/one/pyproject.toml','[project]\nname="one"\n')
        self.write('packages/docs/pyproject.toml','[project]\nname="docs"\n')
        manifests=discovery.discover(self.root,'python',workspace_key='reader')
        self.assertEqual(discovery.python_public(self.root,manifests,'reader'),['packages/one/pyproject.toml'])

    def test_missing_escaping_recursive_and_aliased_members_refuse(self):
        for member in ('missing/*','../outside','**/crate'):
            self.write('Cargo.toml','[workspace]\nmembers=["'+member+'"]\n')
            with self.subTest(member=member),self.assertRaises(ValueError):discovery.discover(self.root,'rust')
        self.write('physical/Cargo.toml','[package]\nname="one"\n')
        (self.root/'alias').symlink_to('physical',target_is_directory=True)
        self.write('Cargo.toml','[workspace]\nmembers=["alias"]\n')
        with self.assertRaises(ValueError):discovery.discover(self.root,'rust')
