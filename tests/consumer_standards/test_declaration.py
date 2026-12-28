import copy
from unittest.mock import patch

from .fixtures import ConsumerError, ConsumerFixture
from consumer import declaration


class DeclarationTests(ConsumerFixture):
    def test_manifestless_rust_python_and_node_roots_share_one_declaration(self):
        self.assertEqual(declaration.load(self.root), self.value)
        for path, body in (('Cargo.toml', '[package]\nname="arbitrary-tool"\nversion="0.1.0"\n'),
                           ('pyproject.toml', '[project]\nname="arbitrary-tool"\nversion="0.1.0"\n'),
                           ('package.json', '{"name":"arbitrary-tool"}')):
            (self.root / path).write_text(body)
            self.assertEqual(declaration.load(self.root), self.value)

    def test_unknown_conflicting_and_mutable_inputs_refuse(self):
        cases = [dict(self.value, schema=True), dict(self.value, schema=2), dict(self.value, extra=True),
                 dict(self.value, capabilities=[]), dict(self.value, capabilities=['rust', 'rust']),
                 dict(self.value, capabilities=['unknown']), dict(self.value, capabilities='rust')]
        for revision in ('main', 'a' * 12, 'A' * 40, 'sha256:' + 'a' * 64):
            value = copy.deepcopy(self.value); value['source']['revision'] = revision; cases.append(value)
        for url in ('https://gitlab.com/bijux/bijux-std.git', 'https://github.com/other/standards.git',
                    'https://github.com@untrusted.invalid/bijux/bijux-std.git'):
            value = copy.deepcopy(self.value); value['source']['url'] = url; cases.append(value)
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ConsumerError):
                self.write_declaration(value); declaration.load(self.root)
        self.write_declaration()
        for filename, body in (('bijux-std.toml', ''), ('.bijux/standards.json', '{}'),
                               ('Cargo.toml', '[package.metadata.bijux.std]\nschema=1\n'),
                               ('pyproject.toml', '[tool.bijux.std]\nschema=1\n'),
                               ('package.json', '{"bijux":{"std":{"schema":1}}}')):
            path = self.root / filename; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(body)
            with self.subTest(filename=filename), self.assertRaises(ConsumerError):
                declaration.load(self.root)
            path.unlink()

    def test_existing_sha_pin_must_agree_independent_docs_pin_is_preserved(self):
        pin = self.root / declaration.PIN; pin.parent.mkdir(parents=True)
        docs = pin.with_name('bijux-docs.sha'); docs.write_text('a' * 40 + '\n')
        pin.write_text(self.revision + '\n')
        self.assertEqual(declaration.load(self.root), self.value)
        self.assertEqual(docs.read_text(), 'a' * 40 + '\n')
        pin.write_text('b' * 40 + '\n')
        with self.assertRaisesRegex(ConsumerError, 'never silently rewritten'):
            declaration.load(self.root)

    def test_duplicate_json_aliases_and_unsupported_platform_refuse(self):
        path = self.root / declaration.DECLARATION
        path.write_text('{"schema":1,"schema":1}')
        with self.assertRaisesRegex(ConsumerError, 'duplicate'):
            declaration.load(self.root)
        self.write_declaration()
        with patch.object(declaration.platform, 'system', return_value='Windows'):
            with self.assertRaisesRegex(ConsumerError, 'supported runtime'):
                declaration.load(self.root)
        path.rename(path.with_suffix('.real')); path.symlink_to(path.with_suffix('.real').name)
        with self.assertRaisesRegex(ConsumerError, 'symbolic'):
            declaration.load(self.root)
