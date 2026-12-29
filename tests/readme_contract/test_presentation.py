"""README generation owns one block, with explicit destination availability."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT/'shared/bijux-readme'
with patch.object(sys, 'path', [str(PATH), *sys.path]):
    from bijux_readme import presentation as MODULE

class PresentationTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'artifacts/readme-contract').mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=ROOT/'artifacts/readme-contract'); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name); self.path = self.root/'README.md'
        self.path.write_text('# Reader\n\nAuthored purpose stays.\n\n## Examples\n\nOwned examples.\n')
        self.config = {'schema': 1, 'kind':'docs', 'purpose':'Read scientific evidence.',
            'capabilities':['Inspect local records.'], 'repository':'https://github.com/example/reader',
            'verification':[{'label':'CI', 'url':'https://github.com/example/reader/actions/workflows/ci.yml'}],
            'documentation':'https://example.com/docs/'}

    def test_first_and_second_plan_preserve_prose_and_are_readonly(self):
        before = self.path.read_bytes(); report, original, after = MODULE.plan(self.root, self.config, [])
        self.assertEqual(before, original); self.assertEqual(self.path.read_bytes(), before)
        self.assertIn('Authored purpose stays.', after.decode())
        self.assertIn('Owned examples.', after.decode()); self.assertFalse(report['remote_writes'])
        self.path.write_bytes(after)
        repeated, _, again = MODULE.plan(self.root, self.config, [])
        self.assertEqual(after, again); self.assertEqual(repeated['before_sha256'],repeated['after_sha256'])

    def test_state_order_and_no_inferred_distribution_for_docs(self):
        value, observations = MODULE.block(self.config, [], observe=lambda url: 'verified' if '/actions/' in url else 'unavailable')
        self.assertLess(value.index('Read scientific'), value.index('Verification'))
        self.assertLess(value.index('Verification'), value.index('Documentation'))
        self.assertNotIn('Distribution', value); self.assertNotIn('pypi.org',value); self.assertNotIn('crates.io',value)
        self.assertIn(': verified',value);self.assertIn(': unavailable',value)
        self.assertEqual(set(observations.values()), {'verified','unavailable'})

    def test_malformed_foreign_and_duplicate_verification_destinations_refuse(self):
        for row in ({'label':'CI','url':'https://github.com/other/reader/actions/'},
                    {'label':'CI','url':'https://github.com/example/reader/actions/','planned':'true'}):
            with self.subTest(row=row),self.assertRaises(ValueError): MODULE.block({**self.config,'verification':[row]},[])
        with self.assertRaises(ValueError): MODULE.block({**self.config,'verification':self.config['verification']*2},[])

    def test_foreign_package_and_unsafe_text_refuse(self):
        package={'name':'one','repository':'https://github.com/other/reader','distribution':None,'documentation':None}
        with self.assertRaises(ValueError): MODULE.block(self.config,[package])
        with self.assertRaises(ValueError): MODULE.block({**self.config,'purpose':'bad\ntext'},[])
        value,_=MODULE.block({**self.config,'purpose':'<script>not markup</script>'},[])
        self.assertIn('&lt;script&gt;',value);self.assertNotIn('<script>',value)

    def test_url_punctuation_cannot_escape_markdown_destination(self):
        value, _ = MODULE.block({**self.config, 'documentation': 'https://example.com/docs/)injected'}, [])
        self.assertIn('https://example.com/docs/%29injected', value)
        self.assertNotIn('docs/)injected', value)

    def test_shared_package_docs_are_grouped_without_inventing_destinations(self):
        packages = [{'name': name, 'repository': self.config['repository'], 'distribution': None,
                     'documentation': 'https://example.com/docs/'} for name in ('one', 'two')]
        value, _ = MODULE.block(self.config, packages)
        self.assertEqual(value.count('](https://example.com/docs/)'), 1)
        self.assertIn('Repository and package docs', value)

    def test_explicit_legacy_marker_migration_preserves_surroundings_and_repeats(self):
        original = '# Reader\n\n<!-- reader-badges:generated:start -->\nOld badges\n<!-- reader-badges:generated:end -->\n\nAuthored prose.\n'
        self.path.write_text(original)
        with self.assertRaises(ValueError): MODULE.plan(self.root, self.config, [])
        config = {**self.config, 'legacy_marker': 'reader-badges'}
        _, _, after = MODULE.plan(self.root, config, [])
        self.assertIn('Authored prose.', after.decode()); self.assertNotIn('Old badges', after.decode())
        self.path.write_bytes(after)
        self.assertEqual(MODULE.plan(self.root, config, [])[2], after)
        self.path.write_text(original + '\n<!-- reader-badges:generated:start -->')
        with self.assertRaises(ValueError): MODULE.plan(self.root, config, [])

    def test_ownership_conflicts_and_readme_alias_refuse(self):
        for body in ('# Reader\n<!-- prior:generated:start -->', '# Reader\n'+MODULE.START,
                     '# Reader\n'+MODULE.END+'\n'+MODULE.START):
            self.path.write_text(body)
            with self.subTest(body=body),self.assertRaises(ValueError):MODULE.plan(self.root,self.config,[])
        self.path.unlink();(self.root/'authored.md').write_text('# Reader\n')
        self.path.symlink_to('authored.md')
        with self.assertRaises(ValueError):MODULE.plan(self.root,self.config,[])
