import json
import os
import subprocess
import sys
from pathlib import Path

from .fixtures import ConsumerFixture, ROOT
from consumer import source

ENTRYPOINT = ROOT / 'shared/bijux-checks/bijux-std.py'


class CliTests(ConsumerFixture):
    def test_version_discovers_actual_commands_without_consumer_or_cache_writes(self):
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        status, result = self.call('version')
        self.assertEqual(status, 0)
        self.assertEqual(result['version'], '0.1.0')
        self.assertEqual(result['interface']['consumer_schemas'], [1, 2, 3])
        self.assertIn('version', result['interface']['commands'])
        self.assertIn('update', result['interface']['commands'])
        self.assertEqual(len(result['content_sha256']), 64)
        self.assertEqual({p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}, before)
        self.assertFalse((self.root / 'artifacts').exists())

    def call(self, *arguments):
        environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        # No user-specific token, inventory service or upstream registration is supplied.
        for key in list(environment):
            if key.startswith(('GH_', 'GITHUB_', 'GLAB_', 'GITLAB_', 'BIJUX_')):
                del environment[key]
        result = subprocess.run([sys.executable, '-B', str(ENTRYPOINT), '--root', str(self.root), *arguments],
                                env=environment, capture_output=True, text=True)
        self.assertEqual(result.stderr, '')
        return result.returncode, json.loads(result.stdout)

    def test_public_interface_works_for_unregistered_manifestless_and_renamed_rust_roots(self):
        cache = source.cache_path(self.root, self.revision); cache.parent.mkdir(parents=True)
        self.source.rename(cache)
        status, discovered = self.call('discover')
        self.assertEqual(status, 0); self.assertEqual(discovered['source_status'], 'verified')
        self.assertEqual(self.call('check')[0], 1)
        status, first = self.call('plan')
        self.assertEqual(status, 0)
        self.assertEqual(self.call('update', '--plan-sha256', first['plan_sha256'])[1]['status'], 'updated')
        self.assertEqual(self.call('update', '--plan-sha256', first['plan_sha256'])[1]['status'], 'unchanged')
        self.assertEqual(self.call('check')[0], 0)
        (self.root / 'Cargo.toml').write_text('[package]\nname="arbitrary-crate"\nversion="0.1.0"\n')
        self.assertEqual(self.call('check')[0], 0)
        renamed = self.root.with_name('unregistered-other-name'); self.root.rename(renamed); self.root = renamed
        self.assertEqual(self.call('discover')[1], discovered)
        self.assertEqual(self.call('check')[0], 0)

    def test_missing_source_check_plan_and_offline_materialization_do_not_write(self):
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(self.call('discover')[1]['source_status'], 'unavailable')
        for command in [('check',), ('plan',), ('materialize', '--offline')]:
            status, result = self.call(*command)
            self.assertEqual(status, 2); self.assertIn('unavailable', result['error'])
        self.assertEqual({p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}, before)
        self.assertFalse((self.root / 'artifacts').exists())

    def test_materialized_read_only_commands_preserve_all_files_including_git_index(self):
        cache = source.cache_path(self.root, self.revision); cache.parent.mkdir(parents=True)
        self.source.rename(cache)
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(self.call('discover')[0], 0)
        self.assertEqual(self.call('check')[0], 1)
        self.assertEqual(self.call('plan')[0], 0)
        self.assertEqual({p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}, before)

    def test_declare_is_explicit_and_invalid_or_existing_input_never_replaced(self):
        path = self.root / 'bijux-std.json'; before = path.read_bytes()
        self.assertEqual(self.call('declare', '--revision', self.revision, '--capability', 'rust')[0], 2)
        self.assertEqual(path.read_bytes(), before)
        path.unlink()
        self.assertEqual(self.call('declare', '--revision', 'main', '--capability', 'rust')[0], 2)
        self.assertFalse(path.exists())
        self.assertEqual(self.call('declare', '--revision', self.revision, '--capability', 'rust')[0], 0)
        self.assertEqual(json.loads(path.read_text()), self.value)
