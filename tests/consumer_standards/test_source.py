from unittest.mock import patch

from .fixtures import ConsumerError, ConsumerFixture
from consumer import source


class SourceTests(ConsumerFixture):
    def test_fixture_manifest_matches_canonical_order_for_module_and_data_siblings(self):
        package = self.source / 'shared/bijux-gh'
        (package / 'trust.py').write_text('owned module\n')
        (package / 'trust').mkdir()
        (package / 'trust/root.jsonl').write_text('owned trust data\n')
        self.commit_source()
        files = source.package_payload(self.source, self.revision, ['shared/bijux-gh'])
        self.assertEqual(set(files), {'.bijux/shared/bijux-gh/' + name
                                    for name in ('contract.txt', 'trust.py', 'trust/root.jsonl')})

    def test_broad_capabilities_are_source_owned_and_do_not_generate_workflow_entrypoints(self):
        files, selected = source.payload(self.source, self.revision, ['rust'])
        self.assertEqual(selected, ['common', 'rust'])
        self.assertEqual(set(files), {'.bijux/shared/' + directory + '/contract.txt' for directory in self.directories}
                         | {'.bijux/shared/bijux-checks/bijux-std-checks.yml'})
        self.assertFalse(any(path.startswith('.github/') for path in files))

    def test_offline_missing_source_never_fetches_or_writes(self):
        with patch.object(source, 'git') as git:
            with self.assertRaisesRegex(ConsumerError, 'unavailable offline'):
                source.materialize(self.root, self.revision, offline=True)
            git.assert_not_called()
        self.assertFalse((self.root / 'artifacts').exists())

    def test_existing_exact_cache_is_verified_without_network(self):
        cache = source.cache_path(self.root, self.revision); cache.parent.mkdir(parents=True)
        self.source.rename(cache)
        self.assertEqual(source.materialize(self.root, self.revision, offline=True), cache)
        self.assertEqual(source.materialize(self.root, self.revision), cache)

    def test_index_assume_unchanged_cannot_hide_modified_selected_source(self):
        self.git('update-index', '--assume-unchanged', 'shared/bijux-makes-rs/contract.txt')
        (self.source / 'shared/bijux-makes-rs/contract.txt').write_text('poisoned\n')
        self.assertEqual(self.git('status', '--porcelain'), '')
        with self.assertRaisesRegex(ConsumerError, 'immutable commit'):
            source.payload(self.source, self.revision, ['rust'])

    def test_dirty_wrong_revision_wrong_origin_and_source_aliases_refuse(self):
        with self.assertRaisesRegex(ConsumerError, 'HEAD'):
            source.payload(self.source, 'a' * 40, ['rust'])
        self.git('remote', 'set-url', 'origin', 'https://github.com/other/source.git')
        with self.assertRaisesRegex(ConsumerError, 'canonical'):
            source.payload(self.source, self.revision, ['rust'])
        self.git('remote', 'set-url', 'origin', source.SOURCE_URL)
        extra = self.source / 'extra'; extra.write_text('untracked')
        with self.assertRaisesRegex(ConsumerError, 'untracked'):
            source.payload(self.source, self.revision, ['rust'])
        extra.unlink()
        alias = self.base / 'alias'; alias.symlink_to(self.source, target_is_directory=True)
        with self.assertRaisesRegex(ConsumerError, 'symbolic'):
            source.payload(alias, self.revision, ['rust'])

    def test_ignored_uncommitted_source_cannot_expand_managed_membership(self):
        self.git('config', 'core.excludesFile', str(self.base / 'ignore'))
        (self.base / 'ignore').write_text('hidden-input\n')
        (self.source / 'shared/bijux-makes-rs/hidden-input').write_text('poisoned')
        self.assertEqual(self.git('status', '--porcelain'), '')
        with self.assertRaisesRegex(ConsumerError, 'hidden files'):
            source.payload(self.source, self.revision, ['rust'])
