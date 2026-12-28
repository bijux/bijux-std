import copy
import json
from pathlib import Path

from .fixtures import ROOT, ConsumerError, ConsumerFixture
from consumer import components


class ComponentCatalogueTests(ConsumerFixture):
    def setUp(self):
        super().setUp()
        self.catalogue = self.source / components.CATALOGUE
        self.catalogue.write_bytes((ROOT / components.CATALOGUE).read_bytes())
        self.commit_source()

    def changed(self, change):
        value = json.loads((ROOT / components.CATALOGUE).read_bytes())
        change(value)
        self.catalogue.write_text(json.dumps(value))
        self.commit_source()

    def test_rust_and_github_have_distinct_explicit_dependencies(self):
        rust = components.resolve(self.source, self.revision, [{'id': 'make-rust', 'version': 1}])
        github = components.resolve(self.source, self.revision, [{'id': 'github', 'version': 1}])
        self.assertEqual([x['id'] for x in rust], ['make', 'make-rust'])
        self.assertEqual([x['id'] for x in github], ['ci', 'github'])
        self.assertEqual(rust, components.resolve(self.source, self.revision, [{'id': 'make-rust', 'version': 1}]))
        self.assertTrue(all(x['validation'] and x['directories'] for x in rust + github))

    def test_unknown_incompatible_duplicate_and_malformed_requests_refuse(self):
        for value in ([], [{'id': 'unknown', 'version': 1}], [{'id': 'make', 'version': 2}],
                      [{'id': 'make', 'version': True}], [{'id': 'make', 'version': 1}] * 2,
                      [{'id': '../make', 'version': 1}], [{'id': 'make', 'version': 1, 'source': 'other'}]):
            with self.subTest(value=value), self.assertRaises(ConsumerError):
                components.resolve(self.source, self.revision, value)

    def test_independent_inventory_rejects_empty_omitted_duplicate_and_foreign_ownership(self):
        mutations = [lambda v: v['components']['make'].update(directories=[]),
                     lambda v: v['components'].pop('docs'),
                     lambda v: v['components']['docs'].update(directories=['shared/bijux-makes']),
                     lambda v: v['components']['docs'].update(directories=['shared/unknown'])]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                self.changed(mutation)
                with self.assertRaisesRegex(ConsumerError, 'ownership|inventory'):
                    components.resolve(self.source, self.revision, [{'id': 'make-rust', 'version': 1}])

    def test_missing_incompatible_and_cyclic_dependencies_refuse_even_unselected(self):
        for dependency in ({'id': 'unknown', 'version': 1}, {'id': 'make', 'version': 2}, {'id': 'docs', 'version': 1}):
            self.changed(lambda v: v['components']['docs'].update(dependencies=[dependency]))
            with self.subTest(dependency=dependency), self.assertRaisesRegex(ConsumerError, 'dependency'):
                components.resolve(self.source, self.revision, [{'id': 'make-rust', 'version': 1}])
