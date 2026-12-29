"""Native metadata remains the only package fact source across stack adapters."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('readme_metadata', ROOT/'shared/bijux-readme/bijux_readme/metadata.py')
MODULE = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(MODULE)

class MetadataTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'artifacts/readme-contract').mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=ROOT/'artifacts/readme-contract'); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, path, body):
        file = self.root/path; file.parent.mkdir(parents=True, exist_ok=True); file.write_text(body)

    def test_rust_inherited_metadata_and_private_package_have_no_registry_claim(self):
        self.write('Cargo.toml', '[workspace.package]\nrepository="https://github.com/example/reader"\n')
        self.write('crates/tool/Cargo.toml', '[package]\nname="tool"\nrepository.workspace=true\npublish=false\n')
        value = MODULE.rust(self.root, ['crates/tool/Cargo.toml'])[0]
        self.assertEqual(value['repository'], 'https://github.com/example/reader')
        self.assertIsNone(value['distribution']); self.assertIsNone(value['container'])
        self.assertEqual(value['availability'], 'unverified')

    def test_python_reads_native_name_and_documentation_without_fabricating_links(self):
        self.write('pyproject.toml', '[project]\nname="reader"\n[project.urls]\nDocumentation="https://example.com/reader/"\n')
        value = MODULE.python(self.root, ['pyproject.toml'])[0]
        self.assertEqual(value['documentation'], 'https://example.com/reader/')
        self.assertIsNone(value['repository']); self.assertIsNone(value['container'])
        self.assertIsNone(value['distribution'])
        self.assertEqual(MODULE.python(self.root, ['pyproject.toml'], public_manifests=['pyproject.toml'])[0]['distribution'], 'pypi')

    def test_duplicate_unknown_and_aliased_manifests_refuse(self):
        self.write('one.toml', '[project]\nname="reader"\n'); self.write('two.toml', '[project]\nname="reader"\n')
        for paths in (['one.toml','one.toml'], ['one.toml','two.toml'], ['../outside.toml']):
            with self.subTest(paths=paths), self.assertRaises(ValueError): MODULE.python(self.root, paths)
        (self.root/'alias.toml').symlink_to('one.toml')
        with self.assertRaises(ValueError): MODULE.python(self.root, ['alias.toml'])

    def test_documentation_consumer_never_gets_registry_or_container_badges(self):
        value = MODULE.documentation('https://github.com/example/docs', 'https://example.com/docs/')
        self.assertEqual(value['packages'], []); self.assertIsNone(value['container'])
        for url in ('http://example.com/', 'https://name:password@example.com/', 'https://example.com/a\nb'):
            with self.subTest(url=url), self.assertRaises(ValueError): MODULE.documentation(url, None)

    def test_private_registry_and_python_classifier_do_not_invent_public_distribution(self):
        self.write('Cargo.toml', '[workspace]\n')
        self.write('package.toml', '[package]\nname="internal"\npublish=["company"]\n')
        self.assertIsNone(MODULE.rust(self.root, ['package.toml'])[0]['distribution'])
        self.write('pyproject.toml', '[project]\nname="internal"\nclassifiers=["Private :: Do Not Upload"]\n')
        self.assertIsNone(MODULE.python(self.root, ['pyproject.toml'])[0]['distribution'])
        self.assertIsNone(MODULE.python(self.root, ['pyproject.toml'], public_manifests=['pyproject.toml'])[0]['distribution'])
        self.write('other.toml', '[project]\nname="internal"\nclassifiers="invalid"\n')
        with self.assertRaises(ValueError): MODULE.python(self.root, ['other.toml'])

    def test_python_normalized_duplicate_names_are_refused(self):
        self.write('one.toml', '[project]\nname="reader.extra"\n')
        self.write('two.toml', '[project]\nname="reader-extra"\n')
        with self.assertRaises(ValueError): MODULE.python(self.root, ['one.toml', 'two.toml'])
