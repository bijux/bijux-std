"""Committed image context, locked bytes and read-only update staging boundaries."""
from __future__ import annotations

import base64
import copy
import hashlib
import importlib.util
import json
import io
import os
from pathlib import Path
import shutil
import stat
import unittest
from unittest.mock import patch

from .fixtures import ConsumerFixture, ROOT


def load(name):
    spec = importlib.util.spec_from_file_location('image_' + name, ROOT / 'images/standards' / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


class ImageContextTests(ConsumerFixture):
    def setUp(self):
        super().setUp()
        self.module = load('context')
        self.entry = load('entrypoint')
        images = self.source / 'images/standards'; images.mkdir(parents=True)
        for name in self.module.FILES:
            shutil.copyfile(ROOT / 'images/standards' / name, images / name)
        self.lock = json.loads((images / 'runtime.lock.json').read_bytes())
        self.cache = self.source / 'artifacts/apks'
        for architecture, row in self.lock['platforms'].items():
            parent = self.cache / architecture; parent.mkdir(parents=True)
            for item in row['packages']:
                # These are controlled hash fixtures, never APK installation/signature proof.
                body = ('represented archive ' + architecture + '/' + item['filename']).encode()
                item['size'], item['sha256'] = len(body), hashlib.sha256(body).hexdigest()
                (parent / item['filename']).write_bytes(body)
        (images / 'runtime.lock.json').write_text(json.dumps(self.lock))
        (self.source / 'LICENSE').write_text('fixture license\n')
        (self.source / 'NOTICE').write_text('fixture notice\n')
        path = self.source / 'shared/bijux-checks/consumer/source.py'; path.parent.mkdir()
        path.write_text('# Source bytes only; the host reviewed verifier is used.\n')
        (self.source / 'unshipped.txt').write_text('outside shared source\n')
        self.git('add', 'images', 'shared', 'LICENSE', 'NOTICE', 'unshipped.txt')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '--quiet', '-m', 'fixture image contract')
        self.revision = self.git('rev-parse', 'HEAD')
        self.output = self.source / 'artifacts/context'

    def build(self):
        return self.module.build(self.source, self.revision, self.output, self.cache)

    def test_committed_sparse_source_ignores_dirty_and_untracked_inputs(self):
        original = (self.source / 'shared/bijux-makes/contract.txt').read_bytes()
        (self.source / 'shared/bijux-makes/contract.txt').write_text('uncommitted edit')
        (self.source / 'images/standards/Dockerfile').write_text('FROM untrusted:mutable\n')
        (self.source / 'private-untracked').write_text('must not enter the context')
        result = self.build()
        self.assertEqual(result['source_revision'], self.revision)
        self.assertTrue((self.output / 'source/.git').is_dir())
        self.module.verify_source(self.output / 'source', self.revision)
        self.assertEqual((self.output / 'source/shared/bijux-makes/contract.txt').read_bytes(), original)
        self.assertFalse((self.output / 'source/unshipped.txt').exists())
        self.assertFalse((self.output / 'source/private-untracked').exists())
        self.assertIn(self.module.BASE, (self.output / 'Dockerfile').read_text())
        self.assertIn(self.revision, (self.output / 'Dockerfile').read_text())
        for name, digest in result['files'].items():
            self.assertEqual(hashlib.sha256((self.output / name).read_bytes()).hexdigest(), digest)

    def test_native_checkout_origin_without_suffix_exports_canonical_sparse_source(self):
        self.git('remote','set-url','origin','https://github.com/bijux/bijux-std')
        before=self.git('config','--get','remote.origin.url')
        result=self.build()
        self.assertEqual(result['source_revision'],self.revision)
        self.module.verify_source(self.output/'source',self.revision)
        self.assertEqual(self.git('config','--get','remote.origin.url'),before)

    def test_short_revision_foreign_origin_and_missing_recipe_refuse(self):
        for revision in ('HEAD', self.revision[:12]):
            with self.subTest(revision=revision), self.assertRaises(ValueError):
                self.module.build(self.source, revision, self.output, self.cache)
        self.git('remote', 'set-url', 'origin', 'https://foreign.invalid/std.git')
        with self.assertRaisesRegex(ValueError, 'canonical Std'):
            self.build()
        self.assertFalse(self.output.exists())

    def test_ambient_git_redirection_cannot_change_context_identity(self):
        with patch.dict(os.environ, {'GIT_DIR': str(self.root / '.git'), 'GIT_WORK_TREE': str(self.root),
                                    'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'core.worktree',
                                    'GIT_CONFIG_VALUE_0': str(self.root)}):
            value = self.build()
        self.assertEqual(value['source_revision'], self.revision)
        self.module.verify_source(self.output / 'source', self.revision)

    def test_poisoned_or_missing_archive_refuses_before_publishing_context(self):
        first = self.lock['platforms']['arm64']['packages'][0]
        path = self.cache / 'arm64' / first['filename']; old = path.read_bytes()
        path.write_bytes(b'x' * len(old))
        with self.assertRaisesRegex(ValueError, 'poisoned'):
            self.build()
        self.assertEqual(path.read_bytes(), b'x' * len(old))
        self.assertFalse(self.output.exists())
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            self.build()
        self.assertFalse(self.output.exists())

    def test_aliased_context_and_committed_source_refuse(self):
        alias = self.source / 'artifacts/alias'; alias.symlink_to(self.base, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'symbolic'):
            self.module.build(self.source, self.revision, alias / 'context', self.cache)
        link = self.source / 'shared/bijux-makes/alias'; link.symlink_to('contract.txt')
        self.git('add', 'shared'); self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '--quiet', '-m', 'fixture source alias')
        self.revision = self.git('rev-parse', 'HEAD')
        with self.assertRaisesRegex(ValueError, 'ordinary canonical'):
            self.build()

    def test_runtime_lock_rejects_wrong_platform_url_duplicates_and_mutable_base(self):
        for mutation in (lambda v: v['base'].update(image='python:latest'),
                         lambda v: v['platforms']['arm64'].update(apk_architecture='x86_64'),
                         lambda v: v['platforms']['arm64']['packages'][0].update(url='https://foreign.invalid/package.apk'),
                         lambda v: v['platforms']['arm64']['packages'].append(v['platforms']['arm64']['packages'][0]),
                         lambda v: v['platforms']['arm64']['packages'][0].update(size=True)):
            value = copy.deepcopy(self.lock); mutation(value)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.module.runtime_lock(json.dumps(value).encode())

    def test_export_source_returns_exact_json_contract_and_refuses_corruption(self):
        self.build()
        with patch.object(self.entry, 'INSTALL', self.output):
            value = self.entry.export_source()
            self.assertEqual(set(value), {'schema_version', 'source_revision', 'pack_sha256', 'pack_base64'})
            self.assertEqual(base64.b64decode(value['pack_base64']), (self.output / 'source.pack').read_bytes())
            (self.output / 'source.pack').write_bytes(b'changed pack')
            with self.assertRaisesRegex(ValueError, 'differs'):
                self.entry.export_source()


class ImageStageTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        owner = ROOT / 'artifacts/tests/image-staging'; owner.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=owner); self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name); self.root = self.base / 'input'; self.root.mkdir()
        (self.root / 'authored.txt').write_text('preserved author input\n')
        self.output = self.base / 'output/stage'; self.entry = load('entrypoint')
        self.digest = 'a' * 64
        self.files = {'.bijux/shared/run.sh': (b'#!/bin/sh\nexit 0\n', True),
                      '.bijux/shared/unchanged': (b'unchanged', False),
                      '.bijux/standards/managed.json': (b'{"schema":1}\n', False)}
        self.record = {'schema': 1, 'status': 'drift', 'conflicts': [], 'plan_sha256': self.digest,
                       'changes': [{'path': name, 'operation': 'create', 'before': None,
                                    'after': {'sha256': hashlib.sha256(body).hexdigest(), 'executable': executable}}
                                   for name, (body, executable) in self.files.items() if not name.endswith('unchanged')]
                                  + [{'path': '.bijux/shared/removed', 'operation': 'remove',
                                      'before': {'sha256': 'b' * 64, 'executable': False}, 'after': None}]}

    def prepare(self, root, *, embedded):
        self.assertEqual(root, self.root); self.assertEqual(embedded, Path('/opt/bijux-std/source'))
        return copy.deepcopy(self.record), self.files

    def test_stage_contains_only_changed_owned_after_images_and_explicit_removals(self):
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        value = self.entry.stage_update(self.root, self.output, self.digest, self.prepare)
        self.assertEqual(value, json.loads((self.output / 'stage.json').read_bytes()))
        expected = {name for name in self.files if not name.endswith('unchanged')}
        self.assertEqual({r['path'] for r in value['staged_files']}, expected)
        self.assertEqual(value['removed_paths'], ['.bijux/shared/removed'])
        self.assertFalse((self.output / 'after/.bijux/shared/unchanged').exists())
        for row in value['staged_files']:
            path = self.output / 'after' / row['path']
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), row['sha256'])
            self.assertEqual(bool(path.stat().st_mode & stat.S_IXUSR), row['executable'])
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})

    def test_wrong_digest_conflict_alias_and_existing_output_preserve_input(self):
        with self.assertRaisesRegex(ValueError, 'differs'):
            self.entry.stage_update(self.root, self.output, 'b' * 64, self.prepare)
        self.record['conflicts'] = ['local edit']
        with self.assertRaisesRegex(ValueError, 'conflicts'):
            self.entry.stage_update(self.root, self.output, self.digest, self.prepare)
        self.record['conflicts'] = []
        for output in (self.root / 'output', self.base):
            with self.assertRaises(ValueError):
                self.entry.stage_update(self.root, output, self.digest, self.prepare)
        alias = self.base / 'alias'; alias.symlink_to(self.output.parent, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'physical'):
            self.entry.stage_update(self.root, alias / 'stage', self.digest, self.prepare)
        self.assertFalse(self.output.exists())

    def test_interrupted_stage_has_no_success_marker_or_input_write(self):
        with patch.object(Path, 'rename', side_effect=OSError('simulated publication interruption')):
            with self.assertRaisesRegex(OSError, 'interruption'):
                self.entry.stage_update(self.root, self.output, self.digest, self.prepare)
        self.assertFalse(self.output.exists())
        self.assertEqual((self.root / 'authored.txt').read_text(), 'preserved author input\n')
        self.assertEqual(list(self.output.parent.iterdir()), [])

    def test_untrusted_changed_path_or_descriptor_cannot_escape_stage(self):
        self.record['changes'][0]['path'] = '../escaped'
        with self.assertRaisesRegex(ValueError, 'canonical'):
            self.entry.stage_update(self.root, self.output, self.digest, self.prepare)
        self.assertFalse(self.output.exists())

    def test_wrapper_uses_fixed_python_api_and_refuses_public_source_override(self):
        from consumer import cli
        with patch.object(cli, 'main', return_value=0) as delegate:
            self.assertEqual(self.entry.main(['version']), 0)
        delegate.assert_called_once_with(['version'], embedded_source=Path('/opt/bijux-std/source'))
        with patch.object(cli, 'main') as delegate, patch('sys.stdout', new_callable=io.StringIO):
            self.assertEqual(self.entry.main(['--embedded-source=/foreign', 'version']), 2)
        delegate.assert_not_called()

    def test_wrapper_honors_host_stage_argument_order(self):
        from consumer import cli
        with patch.object(cli, 'prepare', side_effect=self.prepare), patch('sys.stdout', new_callable=io.StringIO) as output:
            code = self.entry.main(['--root', str(self.root), '--output', str(self.output),
                                    'update', '--plan-sha256', self.digest])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue()), json.loads((self.output / 'stage.json').read_bytes()))

    def test_host_writers_are_not_exposed_by_the_image_wrapper(self):
        from consumer import cli
        for command in ('declare', 'materialize', 'recover'):
            for options in ([], ['--engine', 'docker'], ['--candidate-catalogue', str(self.base / 'record.json')],
                            ['--engine=docker', '--candidate-catalogue=' + str(self.base / 'record.json')]):
                with self.subTest(command=command, options=options), patch.object(cli, 'main') as delegate, patch('sys.stdout', new_callable=io.StringIO):
                    self.assertEqual(self.entry.main(['--root', str(self.root), *options, command]), 2)
                delegate.assert_not_called()

    def test_actual_public_writer_refusal_with_global_options_preserves_input(self):
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        with patch('sys.stdout', new_callable=io.StringIO) as output:
            code = self.entry.main(['--root', str(self.root), '--engine', 'docker',
                                    '--candidate-catalogue', str(self.base / 'unavailable.json'),
                                    'declare', '--revision', 'a' * 40, '--capability', 'rust'])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(output.getvalue())['status'], 'blocked')
        self.assertFalse((self.root / 'bijux-std.json').exists())
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})

    def test_noarch_database_reuse_never_admits_foreign_executable_architecture(self):
        runtime = load('verify_runtime')
        native = {'version': '2.56.1-r0', 'architecture': 'aarch64'}
        self.assertTrue(runtime.installed_matches(native, {'V': '2.56.1-r0', 'A': 'aarch64'}, 'aarch64'))
        self.assertFalse(runtime.installed_matches(native, {'V': '2.56.1-r0', 'A': 'x86_64'}, 'aarch64'))
        noarch = {'version': '20261020-r0', 'architecture': 'noarch'}
        self.assertTrue(runtime.installed_matches(noarch, {'V': '20261020-r0', 'A': 'aarch64'}, 'aarch64'))
        self.assertFalse(runtime.installed_matches(noarch, {'V': '20261020-r0', 'A': 'x86_64'}, 'aarch64'))
        self.assertFalse(runtime.installed_matches(noarch, {'V': 'older', 'A': 'aarch64'}, 'aarch64'))
