import json
import os
import shlex
import shutil
import subprocess
import sys

from .fixtures import ROOT, ConsumerFixture
from consumer import components, declaration, rust_workflow, source


class NativeComponentTests(ConsumerFixture):
    def setUp(self):
        super().setUp()
        self.directories = tuple('bijux-' + name for name in
                                 ('ci', 'checks', 'makes', 'makes-rs', 'makes-py', 'makes-node', 'gh', 'gitlab', 'readme'))
        for name in self.directories:
            path = self.source / 'shared' / name
            if name in ('bijux-makes', 'bijux-makes-rs', 'bijux-ci', 'bijux-gh', 'bijux-readme'):
                shutil.rmtree(path, ignore_errors=True)
                shutil.copytree(ROOT / 'shared' / name, path,
                                ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            else:
                path.mkdir(parents=True, exist_ok=True)
                (path / 'contract.txt').write_text('fixture ' + name + '\n')
        (self.source / components.CATALOGUE).write_bytes((ROOT / components.CATALOGUE).read_bytes())
        self.commit_source()
        destination = source.cache_path(self.root, self.revision)
        destination.parent.mkdir(parents=True)
        self.source.rename(destination); self.source = destination
        (self.root / declaration.DECLARATION).unlink()

    def command(self, *arguments, expected=0):
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'shared/bijux-checks/bijux-std.py'),
                                 '--root', str(self.root), *arguments], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def install(self, component):
        self.command('declare', '--revision', self.revision, '--component', component + '@1')
        self.command('materialize', '--offline')
        discover = self.command('discover'); before = self.command('plan'); self.command('check', expected=1)
        self.command('update', '--plan-sha256', before['plan_sha256'])
        self.assertEqual(self.command('check')['status'], 'matched')
        self.assertEqual(self.command('update')['status'], 'unchanged')
        return discover

    def test_documented_rust_make_entrypoint_runs_available_formatter_or_refuses_missing_runtime(self):
        make = shutil.which('gmake') or shutil.which('make')
        self.assertIsNotNone(make, 'the component control requires GNU Make')
        make_version = subprocess.check_output([make, '--version'], text=True).splitlines()[0]
        self.assertTrue(make_version.startswith('GNU Make '), make_version)
        discover = self.install('make-rust')
        self.assertEqual([x['id'] for x in discover['effective_components']], ['make', 'make-rust'])
        for name in ('bijux-gh', 'bijux-ci', 'bijux-docs', 'bijux-makes-py', 'bijux-makes-node'):
            self.assertFalse((self.root / '.bijux/shared' / name).exists())
        (self.root / 'Makefile').write_text('BIJUX_MAKE_COMPONENTS := rust\ninclude .bijux/shared/bijux-makes/bijux.mk\n')
        (self.root / 'Cargo.toml').write_text('[package]\nname="unregistered-component-control"\nversion="0.1.0"\nedition="2024"\n')
        path = self.root / 'src/lib.rs'; path.parent.mkdir(); path.write_text('pub fn answer() -> u32 {\n    42\n}\n')
        environment = dict(os.environ, CARGO_NET_OFFLINE='true', RUSTUP_AUTO_INSTALL='0')
        help_result = subprocess.run([make, '--no-print-directory', 'help'], cwd=self.root, env=environment,
                                     capture_output=True, text=True, timeout=30)
        self.assertEqual(help_result.returncode, 0, help_result.stdout + help_result.stderr)
        self.assertIn('fmt-rs', help_result.stdout)
        before = path.read_bytes()
        missing_runtime = self.base / 'without-cargo'
        missing_runtime.mkdir()
        for name in ('bash', 'mkdir'):
            tool = shutil.which(name)
            self.assertIsNotNone(tool)
            (missing_runtime / name).symlink_to(tool)
        unavailable = subprocess.run([make, '--no-print-directory', 'fmt'], cwd=self.root,
                                     env=dict(environment, PATH=str(missing_runtime)),
                                     capture_output=True, text=True, timeout=30)
        self.assertNotEqual(unavailable.returncode, 0)
        self.assertIn('required tool is unavailable: cargo', unavailable.stderr)
        self.assertEqual(path.read_bytes(), before)
        if not (shutil.which('cargo') and shutil.which('rustfmt')):
            print(json.dumps({'qualification': 'real-make-missing-runtime-refusal',
                              'fixture_source': self.revision, 'make': make_version,
                              'help_status': help_result.returncode,
                              'missing_cargo_status': unavailable.returncode,
                              'native_format_qualified': False,
                              'authored_source_preserved': True}, sort_keys=True))
            return
        formatted = subprocess.run([make, '--no-print-directory', 'fmt'], cwd=self.root, env=environment,
                                    capture_output=True, text=True, timeout=30)
        self.assertEqual(formatted.returncode, 0, formatted.stdout + formatted.stderr)
        self.assertIn('cargo fmt --all -- --check', formatted.stdout)
        self.assertEqual(path.read_bytes(), before)
        path.write_text('pub fn answer()->u32{42}\n'); changed = path.read_bytes()
        drift = subprocess.run([make, '--no-print-directory', 'fmt'], cwd=self.root, env=environment,
                               capture_output=True, text=True, timeout=30)
        self.assertNotEqual(drift.returncode, 0); self.assertEqual(path.read_bytes(), changed)
        tools = {'make': make_version, **{name: subprocess.check_output([name, '--version'], text=True).splitlines()[0]
                                          for name in ('cargo', 'rustfmt')}}
        print(json.dumps({'qualification': 'real-local-rust-component', 'fixture_source': self.revision,
                          'tools': tools, 'help_status': help_result.returncode, 'clean_fmt_status': formatted.returncode,
                          'drift_fmt_status': drift.returncode, 'missing_cargo_status': unavailable.returncode,
                          'native_format_qualified': True, 'network_mode': 'cargo-offline',
                          'authored_source_preserved': True}, sort_keys=True))

    def test_proposed_rust_workflow_executes_the_installed_component_without_publication(self):
        self.install('make-rust')
        (self.root / 'Cargo.toml').write_text('[package]\nname="independent-rust-check"\nversion="0.1.0"\nedition="2024"\n')
        code = self.root / 'src/lib.rs'
        code.parent.mkdir()
        code.write_text('pub fn answer() -> u32 {\n    42\n}\n')
        value = declaration.load(self.root)
        proposed = rust_workflow.plan(self.root, value, '1.85.0')
        workflow = json.loads(proposed['content'])
        command = workflow['jobs']['rust']['steps'][-1]['run']
        environment = dict(os.environ, CARGO_NET_OFFLINE='true', RUSTUP_AUTO_INSTALL='0')
        environment.pop('RUSTUP_TOOLCHAIN', None)
        clean = subprocess.run(shlex.split(command), cwd=self.root, env=environment, capture_output=True, text=True, timeout=30)
        if not (shutil.which('cargo') and shutil.which('rustfmt')):
            self.assertNotEqual(clean.returncode, 0)
            if not shutil.which('cargo'):
                self.assertIn('required tool is unavailable: cargo', clean.stderr)
            self.assertEqual(code.read_text(), 'pub fn answer() -> u32 {\n    42\n}\n')
            self.assertFalse((self.root / '.github').exists())
            return
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        code.write_text('pub fn answer()->u32{42}\n')
        changed = code.read_bytes()
        drift = subprocess.run(shlex.split(command), cwd=self.root, env=environment, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(drift.returncode, 0)
        self.assertEqual(code.read_bytes(), changed)
        self.assertFalse((self.root / '.github').exists())

    def test_github_library_has_exact_independent_membership_without_make_docs_or_activation(self):
        discover = self.install('github')
        self.assertEqual([x['id'] for x in discover['effective_components']], ['ci', 'github'])
        expected = set(self.git('ls-tree', '-r', '--name-only', 'HEAD', '--', 'shared/bijux-ci', 'shared/bijux-gh').splitlines())
        expected = {'.bijux/' + path for path in expected}
        actual = {path.relative_to(self.root).as_posix() for path in (self.root / '.bijux/shared').rglob('*') if path.is_file()}
        self.assertEqual(actual, expected)
        for name in ('bijux-makes', 'bijux-makes-rs', 'bijux-docs'):
            self.assertFalse((self.root / '.bijux/shared' / name).exists())
        self.assertFalse((self.root / '.github').exists())
        first = self.command('plan'); second = self.command('plan')
        self.assertEqual(first, second)
        print(json.dumps({'qualification': 'inert-github-library', 'fixture_source': self.revision,
                          'owned_files': len(actual), 'workflow_entrypoints_created': False,
                          'rust_make_installed': False, 'docs_installed': False}, sort_keys=True))

    def test_selected_readme_component_runs_its_installed_entrypoint(self):
        discover = self.install('readme')
        self.assertEqual([row['id'] for row in discover['effective_components']], ['readme'])
        self.assertFalse((self.root / '.bijux/shared/bijux-makes').exists())
        (self.root / 'README.md').write_text('# Reader\n\nAuthored prose.\n')
        (self.root / 'bijux-readme.json').write_text(json.dumps({
            'schema': 1, 'kind': 'docs', 'repository': 'https://github.com/example/reader',
            'purpose': 'Read the documentation.', 'capabilities': ['Find the guides.'],
        }))
        command = [sys.executable, '-I', '-B', str(self.root / '.bijux/shared/bijux-readme/readme.py'),
                   '--root', str(self.root), 'plan']
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)['status'], 'drift')
