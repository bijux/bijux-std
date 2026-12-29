import json
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

from .fixtures import ROOT, ConsumerError, ConsumerFixture
from consumer import cli, components, declaration, ownership, source, transaction


class ComponentSelectionTests(ConsumerFixture):
    def setUp(self):
        super().setUp()
        self.directories = tuple('bijux-' + name for name in
                                 ('ci', 'checks', 'makes', 'makes-rs', 'makes-py', 'makes-node', 'gh', 'docs', 'gitlab', 'readme'))
        for name in self.directories:
            path = self.source / 'shared' / name / 'contract.txt'
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                path.write_text('immutable ' + name + '\n')
        (self.source / components.CATALOGUE).write_bytes((ROOT / components.CATALOGUE).read_bytes())
        self.commit_source()
        destination = source.cache_path(self.root, self.revision)
        destination.parent.mkdir(parents=True)
        self.source.rename(destination); self.source = destination
        self.select('make-rust')

    def select(self, *names):
        self.value = {'schema': 2, 'source': {'url': declaration.SOURCE_URL, 'revision': self.revision},
                      'components': [{'id': name, 'version': 1} for name in names]}
        self.write_declaration()

    def plan(self):
        return cli.prepare(self.root)

    def update(self):
        record, payload = self.plan()
        return transaction.apply(self.root, record, payload, expected_plan=record['plan_sha256'],
                                 reobserve=lambda: self.plan()[0])

    def actual(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in (self.root / '.bijux').rglob('*') if p.is_file()}

    def test_selected_rust_does_not_install_github_docs_or_other_languages(self):
        record, payload = self.plan()
        self.assertEqual([x['id'] for x in record['effective_components']], ['make', 'make-rust'])
        expected = {'.bijux/shared/bijux-makes/contract.txt', '.bijux/shared/bijux-makes-rs/contract.txt'}
        self.assertEqual(set(record['owned_paths']), expected)
        before = self.actual(); self.assertEqual(self.plan()[0], record); self.assertEqual(self.actual(), before)
        self.update(); self.assertEqual(set(self.actual()), expected | {ownership.LEDGER})
        first = self.actual(); self.assertEqual(self.update()['status'], 'unchanged'); self.assertEqual(self.actual(), first)

    def test_readme_is_independent_and_legacy_capability_output_is_unchanged(self):
        self.select('readme')
        record, _ = self.plan()
        self.assertEqual([item['id'] for item in record['effective_components']], ['readme'])
        self.assertEqual(set(record['owned_paths']), {'.bijux/shared/bijux-readme/contract.txt'})
        self.update(); self.assertEqual(self.update()['status'], 'unchanged')
        self.value = {'schema': 1, 'source': self.value['source'], 'capabilities': ['rust']}
        self.write_declaration(); self.update()
        self.assertNotIn('.bijux/shared/bijux-readme/contract.txt', self.actual())

    def test_add_and_explicit_remove_preserve_consumer_prose_and_git_work(self):
        subprocess.run(['git', 'init', '--quiet', str(self.root)], check=True)
        notes = self.root / 'README.md'; notes.write_text('staged prose\n')
        subprocess.run(['git', '-C', str(self.root), 'add', 'README.md'], check=True)
        notes.write_text('authored unstaged prose\n'); (self.root / 'notes.txt').write_text('untracked\n')
        index = (self.root / '.git/index').read_bytes()
        self.update(); self.select('make-rust', 'github'); self.update()
        self.assertEqual([x['id'] for x in self.plan()[0]['effective_components']], ['ci', 'github', 'make', 'make-rust'])
        self.select('github'); self.update()
        self.assertEqual(set(self.actual()), {'.bijux/shared/bijux-ci/contract.txt', '.bijux/shared/bijux-gh/contract.txt', ownership.LEDGER})
        self.assertFalse((self.root / '.github/workflows').exists())
        self.assertEqual(notes.read_text(), 'authored unstaged prose\n')
        self.assertEqual((self.root / 'notes.txt').read_text(), 'untracked\n')
        self.assertEqual((self.root / '.git/index').read_bytes(), index)

    def test_modified_managed_file_and_consumer_owned_collision_refuse_removal_or_addition(self):
        self.update(); edited = self.root / '.bijux/shared/bijux-makes-rs/contract.txt'; edited.write_text('local edit')
        self.select('github'); before = self.actual()
        self.assertEqual(self.plan()[0]['status'], 'blocked')
        with self.assertRaisesRegex(ConsumerError, 'conflicts'):
            self.update()
        self.assertEqual(self.actual(), before)
        edited.write_text('immutable bijux-makes-rs\n')
        collision = self.root / '.bijux/shared/bijux-gh/notes.txt'; collision.parent.mkdir(parents=True); collision.write_text('owned by consumer')
        self.assertEqual(self.plan()[0]['status'], 'blocked'); self.assertEqual(collision.read_text(), 'owned by consumer')

    def test_reversible_broad_capability_migration_preserves_exact_prior_output(self):
        self.value = {'schema': 1, 'source': self.value['source'], 'capabilities': ['rust']}; self.write_declaration()
        self.update(); original = self.actual()
        self.select('make-rust'); self.update()
        self.assertNotIn('.bijux/shared/bijux-gh/contract.txt', self.actual())
        self.value = {'schema': 1, 'source': self.value['source'], 'capabilities': ['rust']}; self.write_declaration()
        self.update(); self.assertEqual(self.actual(), original)

    def test_interruption_preserves_explicit_recovery_and_stale_plan_refuses(self):
        before = self.actual(); original = transaction.install; calls = 0
        def interrupted(staged, destination):
            nonlocal calls
            calls += 1
            original(staged, destination)
            if calls == 1:
                raise KeyboardInterrupt()
        with patch.object(transaction, 'install', interrupted), self.assertRaises(KeyboardInterrupt):
            self.update()
        with self.assertRaisesRegex(ConsumerError, 'explicit recover'):
            self.plan()
        self.assertEqual(transaction.recover(self.root)['status'], 'restored'); self.assertEqual(self.actual(), before)
        record, payload = self.plan(); self.select('github')
        with self.assertRaisesRegex(ConsumerError, 'changed before application'):
            transaction.apply(self.root, record, payload, expected_plan=record['plan_sha256'], reobserve=lambda: self.plan()[0])
        self.assertEqual(self.actual(), before)

    def test_exact_component_checksum_membership_and_prior_file_population_are_independent(self):
        self.update(); ledger = self.root / ownership.LEDGER; original = ledger.read_bytes()
        for change in (lambda v: v['files'].clear(),
                       lambda v: v['files'].pop('.bijux/shared/bijux-makes/contract.txt'),
                       lambda v: v['files'].update({'.bijux/shared/unknown/extra': {'sha256': 'a' * 64, 'executable': False}})):
            value = json.loads(original); change(value); ledger.write_text(json.dumps(value))
            with self.subTest(change=change), self.assertRaisesRegex(ConsumerError, 'membership'):
                self.plan()
        ledger.write_bytes(original)

    def test_unknown_version_refuses_before_managed_changes(self):
        before = self.actual()
        for selected in ([{'id': 'missing', 'version': 1}], [{'id': 'make-rust', 'version': 999}]):
            self.value['components'] = selected; self.write_declaration()
            with self.assertRaisesRegex(ConsumerError, 'unknown or incompatible'):
                self.plan()
            self.assertEqual(self.actual(), before)

    def test_public_cli_declares_components_and_rejects_mixed_authorities(self):
        path = self.root / declaration.DECLARATION; path.unlink()
        command = [sys.executable, '-B', str(ROOT / 'shared/bijux-checks/bijux-std.py'), '--root', str(self.root), 'declare', '--revision', self.revision]
        result = subprocess.run([*command, '--component', 'make-rust@1'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(json.loads(path.read_text())['components'], [{'id': 'make-rust', 'version': 1}])
        before = path.read_bytes()
        result = subprocess.run([*command, '--component', 'make-rust@1', '--capability', 'rust'], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0); self.assertEqual(path.read_bytes(), before)

    def upgrade(self, *, change_manifest=None):
        candidate = self.base / ('source-' + str(len(list(self.base.iterdir()))))
        shutil.copytree(self.source, candidate); self.source = candidate
        (self.source / 'shared/bijux-makes-rs/contract.txt').write_text('upgraded Rust contract\n')
        self.commit_source()
        if change_manifest:
            path = self.source / 'shared/shared-dir-sha256.txt'
            path.write_text(change_manifest(path.read_text()))
            self.git('add', 'shared/shared-dir-sha256.txt')
            self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '--quiet', '-m', 'fixture manifest admission')
            self.revision = self.git('rev-parse', 'HEAD')
        destination = source.cache_path(self.root, self.revision)
        self.source.rename(destination); self.source = destination
        self.select('make-rust')

    def test_component_upgrade_source_rollback_and_staged_overlap(self):
        self.update(); original = self.actual(); old = self.value
        self.upgrade(); self.update()
        self.assertEqual((self.root / '.bijux/shared/bijux-makes-rs/contract.txt').read_text(), 'upgraded Rust contract\n')
        self.write_declaration(old); self.update(); self.assertEqual(self.actual(), original)
        subprocess.run(['git', 'init', '--quiet', str(self.root)], check=True)
        subprocess.run(['git', '-C', str(self.root), 'add', '.bijux/shared/bijux-makes-rs/contract.txt'], check=True)
        self.write_declaration(self.value)
        self.assertEqual(self.plan()[0]['status'], 'blocked')

    def test_empty_omitted_and_unexpected_component_checksum_rows_refuse(self):
        for change in (lambda text: '',
                       lambda text: '\n'.join(row for row in text.splitlines() if not row.endswith('shared/bijux-makes-rs')) + '\n',
                       lambda text: text + 'a' * 64 + ' shared/unexpected\n'):
            self.upgrade(change_manifest=change)
            with self.subTest(change=change), self.assertRaisesRegex(ConsumerError, 'checksum manifest'):
                self.plan()
            self.assertFalse((self.root / '.bijux').exists())

    def test_independent_docs_pin_is_preserved_and_selected_conflict_refuses(self):
        pin = self.root / '.github/standards/bijux-docs.sha'; pin.parent.mkdir(parents=True); pin.write_text('a' * 40 + '\n')
        self.update(); self.assertEqual(pin.read_text(), 'a' * 40 + '\n')
        self.select('docs')
        with self.assertRaisesRegex(ConsumerError, 'independent documentation pin'):
            self.plan()
        self.assertEqual(pin.read_text(), 'a' * 40 + '\n')

    def test_prior_receipt_scalar_types_are_exact_for_component_and_broad_modes(self):
        for schema in (2, 1):
            if schema == 1:
                self.value = {'schema': 1, 'source': self.value['source'], 'capabilities': ['rust']}
                self.write_declaration()
            self.update()
            ledger = self.root / ownership.LEDGER; original = ledger.read_bytes()
            mutations = [('integer-executable', lambda value: value['files'][next(iter(value['files']))].update(executable=0)),
                         ('float-executable', lambda value: value['files'][next(iter(value['files']))].update(executable=0.0))]
            if schema == 2:
                mutations += [('boolean-version', lambda value: value['effective_components'][0].update(version=True)),
                              ('float-version', lambda value: value['effective_components'][0].update(version=1.0)),
                              ('boolean-dependency-version', lambda value: value['effective_components'][1]['dependencies'][0].update(version=True))]
            for name, mutation in mutations:
                value = json.loads(original); mutation(value)
                ledger.write_bytes(ownership.canonical(value))
                before = self.actual()
                with self.subTest(schema=schema, mutation=name), self.assertRaisesRegex(ConsumerError, 'membership'):
                    self.plan()
                self.assertEqual(self.actual(), before)
                self.assertFalse((self.root / transaction.JOURNAL).exists())
            ledger.write_bytes(original)
            self.assertEqual(self.plan()[0]['status'], 'matched')
            self.assertEqual(self.update()['status'], 'unchanged')

    def test_public_cli_refuses_nonfinite_or_malformed_prior_receipts_without_writes(self):
        self.update(); ledger = self.root / ownership.LEDGER; original = ledger.read_bytes()
        values = []
        for number in (float('nan'), float('inf'), float('-inf')):
            value = json.loads(original); value['effective_components'][0]['version'] = number
            values.append(json.dumps(value, indent=2, sort_keys=True) + '\n')
        values += [values[1].replace('Infinity', '1e9999'), '{ malformed JSON']
        command = [sys.executable, '-B', str(ROOT / 'shared/bijux-checks/bijux-std.py'), '--root', str(self.root)]
        for body in values:
            ledger.write_text(body); before = self.actual()
            for operation in ('plan', 'update'):
                result = subprocess.run([*command, operation], capture_output=True, text=True, timeout=30)
                with self.subTest(body=body[:40], operation=operation):
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertEqual(json.loads(result.stdout)['status'], 'blocked')
                    self.assertNotIn('Traceback', result.stderr)
                self.assertEqual(self.actual(), before)
                self.assertFalse((self.root / transaction.JOURNAL).exists())
        ledger.write_bytes(original)
        self.assertEqual(self.plan()[0]['status'], 'matched')
