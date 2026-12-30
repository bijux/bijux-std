import json
import os
import stat
from pathlib import Path
import shutil
import subprocess
from unittest.mock import patch

from .fixtures import ConsumerError, ConsumerFixture
from consumer import declaration, ownership, source, transaction


class UpdateTests(ConsumerFixture):
    def setUp(self):
        super().setUp()
        cache = source.cache_path(self.root, self.revision)
        cache.parent.mkdir(parents=True)
        self.source.rename(cache)
        self.source = cache

    def plan(self):
        value = declaration.load(self.root)
        files, effective = source.payload(source.cache_path(self.root, value['source']['revision']),
                                          value['source']['revision'], value['capabilities'])
        return ownership.plan(self.root, value, files, effective)

    def update(self, plan=None):
        record, payload = self.plan()
        return transaction.apply(self.root, record, payload, expected_plan=plan or record['plan_sha256'],
                                 reobserve=lambda: self.plan()[0])

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): (p.read_bytes(), p.stat().st_mode & 0o777)
                for p in self.root.rglob('*') if p.is_file() and not p.is_relative_to(self.root / 'artifacts')
                and not p.is_relative_to(self.root / '.git')}

    def upgrade(self):
        candidate = self.base / 'changed-source'
        shutil.copytree(self.source, candidate)
        self.source = candidate
        (self.source / 'shared/bijux-makes-rs/contract.txt').write_text('upgraded contract\n')
        self.commit_source()
        destination = source.cache_path(self.root, self.revision)
        self.source.rename(destination)
        self.source = destination

    def test_plan_is_read_only_update_is_reviewed_and_repeat_is_noop(self):
        before = self.snapshot()
        first, _ = self.plan(); second, _ = self.plan()
        self.assertEqual(first, second)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(first['status'], 'drift')
        with self.assertRaisesRegex(ConsumerError, 'reviewed plan'):
            self.update('a' * 64)
        self.assertEqual(self.snapshot(), before)
        result = self.update(first['plan_sha256'])
        self.assertEqual(result['status'], 'updated')
        after = self.snapshot()
        self.assertEqual(self.plan()[0]['status'], 'matched')
        self.assertEqual(self.update(first['plan_sha256'])['status'], 'unchanged')
        self.assertEqual(after, self.snapshot())

    def test_rename_and_arbitrary_names_do_not_change_output_or_plan_identity(self):
        first, _ = self.plan()
        renamed = self.root.with_name('unrelated-manifestless-tool')
        self.root.rename(renamed); self.root = renamed
        self.assertEqual(self.plan()[0], first)
        self.update()
        self.assertEqual(self.plan()[0]['status'], 'matched')

    def test_existing_and_modified_managed_files_are_never_overwritten(self):
        path = self.root / '.bijux/shared/bijux-makes-rs/contract.txt'
        path.parent.mkdir(parents=True); path.write_text('consumer-owned')
        before = self.snapshot()
        self.assertEqual(self.plan()[0]['status'], 'blocked')
        with self.assertRaisesRegex(ConsumerError, 'conflicts'):
            self.update()
        self.assertEqual(self.snapshot(), before)
        path.unlink()
        self.update()
        path.write_text('local work')
        self.assertEqual(self.plan()[0]['status'], 'blocked')
        with self.assertRaises(ConsumerError):
            self.update()
        self.assertEqual(path.read_text(), 'local work')

    def test_unrelated_staged_unstaged_and_untracked_work_is_preserved(self):
        subprocess.run(['git', 'init', '--quiet', str(self.root)], check=True)
        staged = self.root / 'notes.txt'; staged.write_text('staged note\n')
        subprocess.run(['git', '-C', str(self.root), 'add', 'notes.txt'], check=True)
        staged.write_text('unstaged note\n')
        (self.root / 'untracked.txt').write_text('untracked\n')
        index = (self.root / '.git/index').read_bytes()
        before = self.snapshot()
        self.update()
        self.assertEqual((self.root / '.git/index').read_bytes(), index)
        for name, data in before.items():
            self.assertEqual(self.snapshot()[name], data)
        managed = '.bijux/shared/bijux-makes-rs/contract.txt'
        subprocess.run(['git', '-C', str(self.root), 'add', managed], check=True)
        self.assertEqual(self.plan()[0]['status'], 'matched')
        self.upgrade()
        self.assertEqual(self.plan()[0]['status'], 'blocked')

    def test_corrupt_receipt_cannot_omit_an_owned_file(self):
        self.update()
        path = self.root / ownership.LEDGER
        record = json.loads(path.read_text()); record['files'].pop(next(iter(record['files'])))
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(ConsumerError, 'membership'):
            self.plan()

    def test_upgrade_and_explicit_source_rollback_preserve_older_verified_cache(self):
        self.update()
        original = self.snapshot(); old = self.value
        self.upgrade(); self.update()
        self.assertEqual((self.root / '.bijux/shared/bijux-makes-rs/contract.txt').read_text(), 'upgraded contract\n')
        self.write_declaration(old); self.update()
        self.assertEqual(self.snapshot(), original)

    def test_historical_docs_catalogue_allows_rollback_without_installing_docs(self):
        self.update()
        original = self.value.copy()
        candidate = self.base / 'historical-source'
        shutil.copytree(self.source, candidate)
        self.source = candidate
        config = self.source / 'shared/bijux-checks/bijux-std-checks.yml'
        body = config.read_text().replace('  - shared/bijux-ci\n',
            '  - shared/bijux-ci\n  - shared/bijux-docs\n', 1)
        body = body.replace('  python:\n', '  docs:\n    - shared/bijux-docs\n  python:\n', 1)
        config.write_text(body)
        docs = self.source / 'shared/bijux-docs/contract.txt'
        docs.parent.mkdir(parents=True)
        docs.write_text('historical UI owner\n')
        self.directories += ('bijux-docs',)
        self.commit_source()
        destination = source.cache_path(self.root, self.revision)
        self.source.rename(destination)
        self.source = destination
        self.assertEqual(self.update()['status'], 'updated')
        self.assertFalse((self.root / '.bijux/shared/bijux-docs').exists())
        self.assertEqual(self.plan()[0]['status'], 'matched')
        self.write_declaration(original)
        self.assertEqual(self.update()['status'], 'updated')
        self.assertEqual(self.plan()[0]['status'], 'matched')
        self.assertEqual(self.update()['status'], 'unchanged')
        self.assertFalse((self.root / '.bijux/shared/bijux-docs').exists())

    def test_historical_catalogue_refuses_unknown_or_rebound_capabilities(self):
        config = self.source / 'shared/bijux-checks/bijux-std-checks.yml'
        original = config.read_text()
        for entry in ('  docs:\n    - shared/bijux-makes\n',
                      '  unknown:\n    - shared/bijux-makes\n'):
            with self.subTest(entry=entry):
                config.write_text(original.replace('  python:\n', entry + '  python:\n', 1))
                self.commit_source()
                with self.assertRaisesRegex(ConsumerError, 'incomplete or incompatible'):
                    source.inventory(self.source, self.revision)

    def test_caught_application_failure_restores_exact_content_and_permissions(self):
        self.update()
        path = self.root / '.bijux/shared/bijux-makes-rs/contract.txt'; path.chmod(0o640)
        self.upgrade()
        before = self.snapshot()
        original = transaction.install
        count = 0
        def failing(staged, destination):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError('represented replacement failure')
            return original(staged, destination)
        with patch.object(transaction, 'install', failing), self.assertRaises(OSError):
            self.update()
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.root / transaction.JOURNAL).exists())

    def test_interrupted_update_blocks_checks_until_explicit_recovery(self):
        before = self.snapshot(); original = transaction.install
        count = 0
        def interrupted(staged, destination):
            nonlocal count
            count += 1
            if count == 2:
                raise KeyboardInterrupt()
            return original(staged, destination)
        with patch.object(transaction, 'install', interrupted), self.assertRaises(KeyboardInterrupt):
            self.update()
        with self.assertRaisesRegex(ConsumerError, 'explicit recover'):
            self.plan()
        result = transaction.recover(self.root)
        self.assertEqual(result['status'], 'restored')
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.root / '.bijux').exists())

    def test_recovery_refuses_overwriting_work_created_after_interruption(self):
        original = transaction.install
        count = 0
        def interrupted(staged, destination):
            nonlocal count
            count += 1
            if count == 2:
                raise KeyboardInterrupt()
            return original(staged, destination)
        with patch.object(transaction, 'install', interrupted), self.assertRaises(KeyboardInterrupt):
            self.update()
        journal = json.loads((self.root / transaction.JOURNAL / 'journal.json').read_text())
        path = self.root / journal['changes'][0]['path']; path.write_text('new independent work')
        with self.assertRaisesRegex(ConsumerError, 'independently changed'):
            transaction.recover(self.root)
        self.assertEqual(path.read_text(), 'new independent work')
        self.assertTrue((self.root / transaction.JOURNAL / 'journal.json').is_file())

    def test_source_or_declaration_change_before_application_is_nonmutating(self):
        record, payload = self.plan(); before = self.snapshot()
        def changed():
            return dict(record, plan_sha256='a' * 64)
        with self.assertRaisesRegex(ConsumerError, 'changed before application'):
            transaction.apply(self.root, record, payload, expected_plan=record['plan_sha256'], reobserve=changed)
        self.assertEqual(self.snapshot(), before)

    def test_recovery_intent_and_backups_are_durable_before_first_replacement(self):
        self.update(); self.upgrade()
        events = []
        sync_directory = transaction.sync_directory
        install = transaction.install
        def synced(path):
            events.append(('directory', path.relative_to(self.root).as_posix()))
            return sync_directory(path)
        def installed(staged, destination):
            events.append(('replacement', destination.relative_to(self.root).as_posix()))
            return install(staged, destination)
        with patch.object(transaction, 'sync_directory', synced), patch.object(transaction, 'install', installed):
            self.update()
        boundary = next(index for index, event in enumerate(events) if event[0] == 'replacement')
        durable = [path for kind, path in events[:boundary] if kind == 'directory']
        self.assertTrue(any(path.endswith('/before') for path in durable))
        self.assertTrue(any(path.endswith('/after') for path in durable))
        self.assertEqual(durable[-4:], ['artifacts/bijux-std/transactions', 'artifacts/bijux-std', 'artifacts', '.'])
        self.assertTrue(any('/preparing-' in path and path.rsplit('/', 1)[-1].startswith('preparing-') for path in durable))

    def test_staged_file_execute_metadata_precedes_its_durable_file_sync(self):
        observed = []; fsync = os.fsync
        def synced(descriptor):
            info = os.fstat(descriptor)
            if stat.S_ISREG(info.st_mode):
                observed.append(info.st_mode & 0o777)
            return fsync(descriptor)
        with patch.object(transaction.os, 'fsync', synced):
            transaction.store(self.base / 'staged-executable', b'executable bytes\n', True)
        self.assertEqual(observed, [0o755])

    def test_new_package_entry_is_durable_in_existing_parent_before_commit(self):
        self.value['capabilities'] = ['common']; self.write_declaration(); self.update()
        self.value['capabilities'] = ['rust']; self.write_declaration()
        events = []; sync_directory = transaction.sync_directory
        install = transaction.install; rename = Path.rename
        def synced(path):
            events.append(('directory', path.relative_to(self.root).as_posix()))
            return sync_directory(path)
        def installed(staged, destination):
            events.append(('replacement', destination.relative_to(self.root).as_posix()))
            return install(staged, destination)
        def renamed(path, destination):
            if path.name == 'active' and destination.name.startswith('committed-'):
                events.append(('commit', 'retire-active-intent'))
            return rename(path, destination)
        with patch.object(transaction, 'sync_directory', synced), patch.object(transaction, 'install', installed), patch.object(Path, 'rename', renamed):
            self.update()
        replaced = events.index(('replacement', '.bijux/shared/bijux-makes-rs/contract.txt'))
        committed = events.index(('commit', 'retire-active-intent'))
        self.assertIn(('directory', '.bijux/shared'), events[replaced + 1:committed])
