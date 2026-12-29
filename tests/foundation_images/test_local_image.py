"""Exercise tag-free classic-store import of previously admitted OCI bytes."""
import hashlib
import json
from pathlib import Path
import sys
import tarfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'shared/bijux-checks'), str(ROOT / 'shared/bijux-gh/scripts')]
from foundation_image import local_image
from tests.foundation_images import test_oci


class LocalImageTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_oci.LayoutTests('test_complete_multi_platform_graph_retains_exact_bytes_and_separate_licence_scope')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        digest = self.fixture.layout()
        self.graph = self.fixture.inspect(expected_index=digest)
        self.output = self.fixture.root.parent / 'docker-image.tar'
        self.calls = []

    def run_command(self, name, argv):
        self.calls.append((name, argv))
        if name == 'docker-store':
            return b'[]'
        if name == 'load-image':
            self.assertEqual(argv, ['docker', 'load', '--input', str(self.output)])
            return b''
        digest = argv[-1]
        for platform, row in self.graph['platforms'].items():
            if row['configuration_digest'] == digest:
                config = json.loads(row['configuration_json'])['config']
                return json.dumps([{'Id': digest, 'Os': 'linux', 'Architecture': platform.split('/')[1],
                                    'Config': config}]).encode()
        self.fail('unexpected image inspect')

    def test_imports_exact_config_and_layers_without_tags(self):
        platforms = ['linux/amd64', 'linux/arm64']
        result = local_image.load(self.fixture.root, self.graph, platforms, self.output,
                                  engine='docker', run=self.run_command)
        self.assertEqual(result, {key: self.graph['platforms'][key]['configuration_digest'] for key in platforms})
        with tarfile.open(self.output) as archive:
            manifest = json.load(archive.extractfile('manifest.json'))
            self.assertEqual(len(manifest), 2)
            for row in manifest:
                self.assertEqual(row['RepoTags'], [])
                for name in [row['Config'], *row['Layers']]:
                    body = archive.extractfile(name).read()
                    expected = name.split('/')[0].removesuffix('.json')
                    self.assertEqual(hashlib.sha256(body).hexdigest(), expected)
        self.assertEqual([name for name, _ in self.calls], ['docker-store', 'load-image', 'inspect-loaded-amd64', 'inspect-loaded-arm64'])

    def test_containerd_imports_original_oci_layout_and_inspects_manifest(self):
        calls = []
        def containerd(name, argv):
            calls.append((name, argv))
            if name == 'docker-store':
                return b'[["driver-type","io.containerd.snapshotter.v1"]]'
            if name == 'load-image':
                return b''
            self.assertEqual(argv[3:5], ['--platform', 'linux/amd64'])
            row = self.graph['platforms']['linux/amd64']
            self.assertEqual(argv[-1], row['manifest_digest'])
            return json.dumps([{'Id': row['manifest_digest'], 'Os': 'linux', 'Architecture': 'amd64',
                                'Config': json.loads(row['configuration_json'])['config']}]).encode()
        result = local_image.load(self.fixture.root, self.graph, ['linux/amd64'], self.output,
                                  engine='docker', run=containerd)
        self.assertEqual(result['linux/amd64'], self.graph['platforms']['linux/amd64']['manifest_digest'])
        with tarfile.open(self.output) as archive:
            self.assertEqual(set(archive.getnames()), set(self.graph['members']))
        self.assertEqual([name for name, _ in calls], ['docker-store', 'load-image', 'inspect-loaded-amd64'])

    def test_changed_blob_refuses_before_engine_load(self):
        row = self.graph['platforms']['linux/amd64']
        path = self.fixture.root / 'blobs/sha256' / row['layers'][0]['digest'].split(':')[1]
        path.write_bytes(b'x' * path.stat().st_size)
        with self.assertRaises(ValueError):
            local_image.load(self.fixture.root, self.graph, ['linux/amd64'], self.output,
                             engine='docker', run=self.run_command)
        self.assertEqual([name for name, _ in self.calls], ['docker-store'])

    def test_wrong_loaded_configuration_refuses_execution_identity(self):
        def wrong(name, argv):
            if name == 'docker-store':
                return b'[]'
            if name == 'load-image':
                return b''
            return json.dumps([{'Id': argv[-1], 'Os': 'linux', 'Architecture': 'arm64', 'Config': {}}]).encode()
        with self.assertRaisesRegex(ValueError, 'configuration'):
            local_image.load(self.fixture.root, self.graph, ['linux/amd64'], self.output,
                             engine='docker', run=wrong)

    def test_output_cannot_change_the_verified_layout_or_replace_prior_archive(self):
        with self.assertRaises(ValueError):
            local_image.load(self.fixture.root, self.graph, ['linux/amd64'], self.fixture.root / 'archive.tar',
                             engine='docker', run=self.run_command)
        self.output.write_bytes(b'prior')
        with self.assertRaises(ValueError):
            local_image.load(self.fixture.root, self.graph, ['linux/amd64'], self.output,
                             engine='docker', run=self.run_command)
        self.assertEqual(self.output.read_bytes(), b'prior')


if __name__ == '__main__':
    unittest.main()
