import json
import os
import subprocess
import sys

from .fixtures import ConsumerFixture, ROOT
from .test_runtime_resolution import release
from consumer import ConsumerError, source, rust_workflow


class RustWorkflowTests(ConsumerFixture):
    def setUp(self):
        super().setUp()
        destination = source.cache_path(self.root, self.revision)
        destination.parent.mkdir(parents=True)
        self.source.rename(destination)
        self.source = destination

    def test_read_only_plan_uses_consumer_pin_and_only_read_permissions(self):
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        first = rust_workflow.plan(self.root, self.value, '1.85.0')
        self.assertEqual(first, rust_workflow.plan(self.root, self.value, '1.85.0'))
        self.assertEqual(before, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        self.assertEqual(first['path'], '.github/workflows/bijux-std-rust.yml')
        workflow = json.loads(first['content'])
        self.assertEqual(set(workflow['on']), {'pull_request', 'merge_group'})
        self.assertEqual(workflow['permissions'], {'contents': 'read'})
        self.assertIn('origin ' + self.revision, workflow['jobs']['rust']['steps'][1]['run'])
        self.assertEqual(workflow['jobs']['rust']['steps'][2]['with']['toolchain'], '1.85.0')
        self.assertEqual(workflow['jobs']['rust']['steps'][-1]['env'],
                         {'RUSTUP_TOOLCHAIN': '1.85.0', 'CARGO_NET_OFFLINE': 'true'})
        self.assertNotIn('packages: write', first['content'])
        self.assertNotIn('secrets.', first['content'])
        self.assertNotIn('workflow_dispatch', first['content'])
        self.assertFalse((self.root / '.github').exists())

    def test_unknown_selection_mutable_toolchain_and_unavailable_source_are_refused(self):
        for toolchain in ('stable', 'nightly', '1.85', '1.85.0; echo bad', '01.85.0', '0.0.0'):
            with self.subTest(toolchain=toolchain), self.assertRaises(ConsumerError):
                rust_workflow.plan(self.root, self.value, toolchain)
        value = dict(self.value, capabilities=['common'])
        with self.assertRaises(ConsumerError):
            rust_workflow.plan(self.root, value, '1.85.0')
        row = release(state='local-candidate')
        row['reference']['source_revision'] = self.revision
        image = {'schema': 3, 'selection': self.value, 'runtimes': {'standards': row['reference']}}
        with self.assertRaisesRegex(ConsumerError, 'image-mode'):
            rust_workflow.plan(self.root, image, '1.85.0')
        self.source.rename(self.source.with_name('unavailable'))
        with self.assertRaises(ConsumerError):
            rust_workflow.plan(self.root, self.value, '1.85.0')

    def test_cli_needs_no_provider_credentials_and_does_not_write(self):
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith(('GH_', 'GITHUB_', 'GLAB_', 'GITLAB_', 'BIJUX_'))}
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'shared/bijux-checks/bijux-std.py'),
                                 '--root', str(self.root), 'rust-workflow-plan', '--toolchain', '1.85.0'],
                                capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout), rust_workflow.plan(self.root, self.value, '1.85.0'))
        self.assertEqual(before, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_bootstrap_refuses_cache_aliases_and_existing_sources_before_git(self):
        workflow = json.loads(rust_workflow.plan(self.root, self.value, '1.85.0')['content'])
        bootstrap = workflow['jobs']['rust']['steps'][1]['run']
        syntax = subprocess.run(['bash', '-n'], input=bootstrap, text=True, capture_output=True)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)
        runner = self.base / 'runner'
        runner.mkdir()
        external = self.base / 'outside'
        external.mkdir()
        (runner / 'artifacts').symlink_to(external, target_is_directory=True)
        refused = subprocess.run(['bash', '-c', bootstrap], cwd=runner, text=True, capture_output=True)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('unaliased', refused.stderr)
        self.assertEqual(list(external.iterdir()), [])
        (runner / 'artifacts').unlink()
        cached = runner / 'artifacts/bijux-std/sources' / self.revision
        cached.mkdir(parents=True)
        (cached / 'preserve').write_text('existing')
        refused = subprocess.run(['bash', '-c', bootstrap], cwd=runner, text=True, capture_output=True)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('already exists', refused.stderr)
        self.assertEqual((cached / 'preserve').read_text(), 'existing')

    def test_plan_never_overwrites_an_existing_consumer_workflow(self):
        existing = self.root / '.github/workflows/bijux-std-rust.yml'
        existing.parent.mkdir(parents=True)
        existing.write_text('consumer-owned content\n')
        planned = rust_workflow.plan(self.root, self.value, '1.85.0')
        self.assertEqual(existing.read_text(), 'consumer-owned content\n')
        self.assertNotEqual(planned['content'], existing.read_text())


if __name__ == '__main__':
    import unittest
    unittest.main()
