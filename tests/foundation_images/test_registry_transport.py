"""Real admitted OCI graphs retain their subject identity in ORAS transports."""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import evidence, oci, registry
from tests.foundation_images import test_oci as oci_fixtures


class RegistryTransportTests(unittest.TestCase):
    def fixture(self, nested, *, change_index=None):
        fixture = oci_fixtures.LayoutTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        digest = fixture.layout(nested=nested, change_index=change_index)
        graph = oci.inspect_layout(fixture.root, **{**fixture.expect, 'expected_index': digest})
        return fixture, digest, graph

    def test_parent_index_becomes_addressable_without_changing_source_or_payload(self):
        for nested in (False, True):
            with self.subTest(nested=nested):
                fixture,digest,graph = self.fixture(nested)
                before = {str(path.relative_to(fixture.root)): path.read_bytes()
                          for path in fixture.root.rglob('*') if path.is_file()}
                output = registry.transport_layout(fixture.root, digest, graph, fixture.root.parent / 'oras-layout')
                root = (output / 'blobs/sha256' / digest.split(':')[1]).read_bytes()
                self.assertEqual(root, graph['index_json'].encode())
                self.assertEqual('sha256:' + hashlib.sha256(root).hexdigest(), digest)
                projected = oci.inspect_layout(output, **{**fixture.expect, 'expected_index': digest})
                self.assertEqual(projected['platforms'], graph['platforms'])
                self.assertEqual(projected['image_digest'], digest)
                self.assertEqual({str(p.relative_to(fixture.root)): p.read_bytes()
                    for p in fixture.root.rglob('*') if p.is_file()}, before)
                for name,body in before.items():
                    if name != 'index.json':self.assertEqual((output / name).read_bytes(), body)
                descriptor = evidence.decode((output / 'index.json').read_bytes())['manifests'][0]
                self.assertEqual(descriptor['digest'], digest)
                self.assertEqual(descriptor['size'], len(root))

    def test_changed_parent_or_payload_refuses_before_registry_execution(self):
        fixture,digest,graph = self.fixture(False)
        changed = copy.deepcopy(graph);changed['index_json'] += '\n'
        with self.assertRaises(ValueError):
            registry.transport_layout(fixture.root, digest, changed, fixture.root.parent / 'changed-root')
        blob = next(path for path in (fixture.root / 'blobs/sha256').iterdir())
        blob.write_bytes(b'substituted')
        with self.assertRaises(ValueError):
            registry.transport_layout(fixture.root, digest, graph, fixture.root.parent / 'changed-payload')

    def test_source_alias_and_existing_transport_are_refused(self):
        fixture,digest,graph = self.fixture(False)
        destination = fixture.root.parent / 'existing';destination.mkdir()
        with self.assertRaises(ValueError):registry.transport_layout(fixture.root, digest, graph, destination)
        blob = next(path for path in (fixture.root / 'blobs/sha256').iterdir())
        body = blob.read_bytes();blob.unlink();other = fixture.root.parent / 'aliased';other.write_bytes(body);blob.symlink_to(other)
        with self.assertRaises(ValueError):registry.transport_layout(fixture.root, digest, graph, fixture.root.parent / 'alias-copy')

    def test_ingestion_alias_is_never_followed_or_removed(self):
        fixture,digest,_ = self.fixture(False)
        target = fixture.root.parent / 'private';target.mkdir()
        (fixture.root / 'ingest').symlink_to(target, target_is_directory=True)
        with self.assertRaises(ValueError):registry.complete_download(fixture.root, digest)
        self.assertTrue((fixture.root / 'ingest').is_symlink())
        self.assertTrue(target.is_dir())

    def download(self):
        fixture,digest,graph = self.fixture(True)
        index = evidence.decode((fixture.root / 'index.json').read_bytes())
        index.pop('mediaType')
        index['manifests'][0]['annotations'] = {'org.opencontainers.image.ref.name': 'subject'}
        index['manifests'].extend(evidence.decode(graph['index_json'].encode())['manifests'])
        (fixture.root / 'index.json').write_bytes(evidence.canonical(index))
        return fixture,digest,graph,index

    def test_oras_download_wrapper_is_normalized_while_every_subject_blob_stays_exact(self):
        fixture,digest,graph,_ = self.download()
        blobs = {p.name:p.read_bytes() for p in (fixture.root / 'blobs/sha256').iterdir()}
        (fixture.root / 'ingest').mkdir()
        registry.complete_download(fixture.root, digest)
        after = oci.inspect_layout(fixture.root, **{**fixture.expect, 'expected_index': digest})
        self.assertEqual(after['platforms'], graph['platforms'])
        self.assertEqual({p.name:p.read_bytes() for p in (fixture.root / 'blobs/sha256').iterdir()}, blobs)
        self.assertEqual(len(evidence.decode((fixture.root / 'index.json').read_bytes())['manifests']), 1)
        self.assertFalse((fixture.root / 'ingest').exists())

    def test_foreign_repeated_or_changed_download_descriptors_are_never_discarded(self):
        for mutation in ('foreign', 'duplicate', 'size', 'metadata', 'missing-parent',
                         'child-annotation', 'root-annotation', 'unknown-child-key', 'unknown-root-key'):
            with self.subTest(mutation=mutation):
                fixture,digest,_,index = self.download()
                if mutation == 'foreign':index['manifests'][-1]['digest'] = 'sha256:' + 'f' * 64
                elif mutation == 'duplicate':index['manifests'][-1] = copy.deepcopy(index['manifests'][0])
                elif mutation == 'size':index['manifests'][-1]['size'] += 1
                elif mutation == 'metadata':index['subject'] = {}
                elif mutation == 'missing-parent':index['manifests'].pop(0)
                elif mutation == 'child-annotation':index['manifests'][-1]['annotations'] = {'unrecognized.example/foreign': 'value'}
                elif mutation == 'root-annotation':index['manifests'][0]['annotations'] = {'org.opencontainers.image.ref.name': 'other'}
                elif mutation == 'unknown-child-key':index['manifests'][-1]['unexpected'] = None
                else:index['manifests'][0]['platform'] = None
                raw = evidence.canonical(index);(fixture.root / 'index.json').write_bytes(raw)
                with self.assertRaises(ValueError):registry.complete_download(fixture.root, digest)
                self.assertEqual((fixture.root / 'index.json').read_bytes(), raw)

    def test_requested_parent_substitution_never_normalizes_the_transport(self):
        fixture,digest,_,_ = self.download()
        parent = fixture.root / 'blobs/sha256' / digest.split(':')[1]
        parent.write_bytes(parent.read_bytes() + b'\n')
        before = (fixture.root / 'index.json').read_bytes()
        with self.assertRaises(ValueError):registry.complete_download(fixture.root, digest)
        self.assertEqual((fixture.root / 'index.json').read_bytes(), before)

    def test_complete_authenticated_extension_fields_must_match_including_scalar_types(self):
        for mutation in ('unchanged', 'changed', 'omitted', 'boolean'):
            with self.subTest(mutation=mutation):
                fixture,digest,graph = self.fixture(True, change_index=lambda index:
                    index['manifests'][0].update({'example-extra': 1}))
                index = evidence.decode((fixture.root / 'index.json').read_bytes())
                index['manifests'].extend(evidence.decode(graph['index_json'].encode())['manifests'])
                child = index['manifests'][1]
                if mutation == 'changed':child['example-extra'] = 2
                elif mutation == 'omitted':child.pop('example-extra')
                elif mutation == 'boolean':child['example-extra'] = True
                raw = evidence.canonical(index);(fixture.root / 'index.json').write_bytes(raw)
                if mutation == 'unchanged':
                    registry.complete_download(fixture.root, digest)
                    self.assertEqual(oci.inspect_layout(fixture.root, **{**fixture.expect,
                        'expected_index': digest})['platforms'], graph['platforms'])
                else:
                    with self.assertRaises(ValueError):registry.complete_download(fixture.root, digest)
                    self.assertEqual((fixture.root / 'index.json').read_bytes(), raw)


if __name__ == '__main__':
    unittest.main()
