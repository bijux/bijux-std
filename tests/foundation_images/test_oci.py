"""Synthetic graph controls do not substitute for actual runnable-image qualification."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
from consumer import ConsumerError
SPEC = importlib.util.spec_from_file_location('foundation_image_oci', ROOT / 'shared/bijux-gh/scripts/foundation_image/oci.py')
OCI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(OCI)
REVISION = 'a' * 40
INDEX = 'application/vnd.oci.image.index.v1+json'
MANIFEST = 'application/vnd.oci.image.manifest.v1+json'
CONFIG = 'application/vnd.oci.image.config.v1+json'
LAYER = 'application/vnd.oci.image.layer.v1.tar+gzip'


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


class LayoutTests(unittest.TestCase):
    def setUp(self):
        artifacts = ROOT / 'artifacts/foundation-images/oci-controls'
        artifacts.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=artifacts)
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / 'layout'
        self.root.mkdir()
        (self.root / 'blobs/sha256').mkdir(parents=True)
        (self.root / 'oci-layout').write_bytes(raw({'imageLayoutVersion': '1.0.0'}))
        self.expect = {'expected_repository': 'bijux/bijux-std', 'expected_source': REVISION,
                       'expected_version': '0.1.0', 'expected_platforms': ('linux/arm64', 'linux/amd64')}

    def blob(self, value, kind):
        body = value if isinstance(value, bytes) else raw(value)
        digest = hashlib.sha256(body).hexdigest()
        (self.root / 'blobs/sha256' / digest).write_bytes(body)
        return {'mediaType': kind, 'digest': 'sha256:' + digest, 'size': len(body)}

    def configuration(self, platform, repository):
        return {'os': 'linux', 'architecture': platform.split('/')[1],
                'rootfs': {'type': 'layers', 'diff_ids': ['sha256:' + 'b' * 64]},
                'config': {'User': '65532:65532', 'WorkingDir': '/work', 'Cmd': ['version'],
                           'Entrypoint': OCI.PROFILES[repository]['entrypoint'],
                           'Env': ['PATH=/usr/local/bin:/usr/bin:/bin', 'PYTHONDONTWRITEBYTECODE=1',
                                   'PYTHONUNBUFFERED=1', 'GPG_KEY=' + 'C' * 40,
                                   'PYTHON_SHA256=' + 'd' * 64],
                           'Labels': {'org.opencontainers.image.source': 'https://github.com/' + repository,
                                      'org.opencontainers.image.revision': REVISION,
                                      'org.opencontainers.image.version': '0.1.0',
                                      'org.opencontainers.image.licenses': 'MIT', 'io.bijux.interface': '1'}}}

    def layout(self, *, platforms=None, repository='bijux/bijux-std', change_config=None,
               change_manifest=None, change_index=None, nested=True):
        platforms = platforms or self.expect['expected_platforms']
        members = []
        for platform in platforms:
            config = self.configuration(platform, repository)
            if change_config:
                change_config(config)
            config_row = self.blob(config, CONFIG)
            layer = self.blob(('authenticated fixture layer ' + platform).encode(), LAYER)
            manifest = {'schemaVersion': 2, 'mediaType': MANIFEST, 'config': config_row, 'layers': [layer]}
            if change_manifest:
                change_manifest(manifest)
            member = self.blob(manifest, MANIFEST)
            member['platform'] = {'os': 'linux', 'architecture': platform.split('/')[1]}
            members.append(member)
        index = {'schemaVersion': 2, 'mediaType': INDEX, 'manifests': members}
        if change_index:
            change_index(index)
        if nested:
            row = self.blob(index, INDEX)
            top = {'schemaVersion': 2, 'mediaType': INDEX, 'manifests': [row]}
            expected = row['digest']
        else:
            top = index
            expected = members[0]['digest'] if len(members) == 1 else 'sha256:' + hashlib.sha256(raw(index)).hexdigest()
        (self.root / 'index.json').write_bytes(raw(top))
        return expected

    def inspect(self, **kwargs):
        return OCI.inspect_layout(self.root, **{**self.expect, **kwargs})

    def test_complete_multi_platform_graph_retains_exact_bytes_and_separate_licence_scope(self):
        digest = self.layout()
        report = self.inspect(expected_index=digest)
        self.assertEqual(report['image_digest'], digest)
        self.assertEqual(set(report['platforms']), set(self.expect['expected_platforms']))
        for platform, row in report['platforms'].items():
            self.assertEqual(row['manifest_digest'], 'sha256:' + hashlib.sha256(row['manifest_json'].encode()).hexdigest())
            self.assertEqual(row['configuration_digest'], 'sha256:' + hashlib.sha256(row['configuration_json'].encode()).hexdigest())
            self.assertEqual(row['version_argv'][-1], 'version')
        self.assertFalse(report['licence']['physical_payload_verified'])
        self.assertFalse(report['execution_performed'])
        self.assertFalse(report['registry_verified'])

    def test_single_direct_manifest_and_parent_index_are_both_supported(self):
        self.expect['expected_platforms'] = ('linux/arm64',)
        digest = self.layout(nested=False)
        self.assertIsNone(self.inspect(expected_index=digest)['index_json'])
        top = (self.root / 'index.json').read_bytes()
        digest = 'sha256:' + hashlib.sha256(top).hexdigest()
        self.assertEqual(self.inspect(expected_index=digest)['index_json'], top.decode())

    def test_only_two_source_owned_repository_profiles_are_admitted_before_layout_reads(self):
        with self.assertRaisesRegex(ConsumerError, 'two owning'):
            OCI.inspect_layout(self.root / 'unavailable', **{**self.expect, 'expected_repository': 'bijux/bijux-cli'})
        self.expect['expected_repository'] = 'bijux/bijux-iac'
        digest = self.layout(repository='bijux/bijux-iac')
        report = self.inspect(expected_index=digest)
        self.assertEqual(report['platforms']['linux/arm64']['entrypoint'], ['python', '-I', '-m', 'scripts.consumer'])

    def test_source_version_index_and_platform_expectations_cannot_be_learned_from_candidate(self):
        digest = self.layout()
        for altered in ({'expected_source': 'e' * 40}, {'expected_version': '1.0.0'},
                        {'expected_index': 'sha256:' + 'f' * 64}, {'expected_platforms': ('linux/arm64',)},
                        {'expected_platforms': ('linux/amd64', 'linux/amd64')}, {'expected_source': 'abc'},
                        {'expected_version': 'latest'}, {'expected_platforms': ('darwin/arm64',)}):
            with self.subTest(altered=altered), self.assertRaises(ConsumerError):
                self.inspect(**altered)
        self.assertEqual(self.inspect(expected_index=digest)['status'], 'verified')

    def test_missing_or_corrupt_stored_blob_refuses(self):
        self.layout()
        file = next((self.root / 'blobs/sha256').iterdir())
        body = file.read_bytes()
        file.write_bytes(body + b'corruption')
        with self.assertRaises(ConsumerError):
            self.inspect()
        file.write_bytes(body)
        file.unlink()
        with self.assertRaises(ConsumerError):
            self.inspect()

    def test_unreferenced_blobs_and_unexpected_members_refuse(self):
        self.layout()
        extra = self.blob(b'unreferenced bytes', LAYER)
        with self.assertRaisesRegex(ConsumerError, 'unreferenced'):
            self.inspect()
        (self.root / 'blobs/sha256' / extra['digest'].split(':')[1]).unlink()
        (self.root / 'secret.txt').write_text('not part of executable graph')
        with self.assertRaisesRegex(ConsumerError, 'unexpected'):
            self.inspect()

    def test_symlink_hardlink_and_directory_aliases_refuse(self):
        self.layout()
        path = next((self.root / 'blobs/sha256').iterdir())
        original = path.read_bytes()
        external = self.root.parent / 'other'
        external.write_bytes(original)
        path.unlink();path.symlink_to(external)
        with self.assertRaises(ConsumerError):
            self.inspect()
        path.unlink();path.hardlink_to(external)
        with self.assertRaises(ConsumerError):
            self.inspect()
        path.unlink();path.write_bytes(original)
        alias = self.root.parent / 'alias';alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ConsumerError):
            OCI.inspect_layout(alias, **self.expect)

    def test_archive_media_and_external_descriptor_routes_refuse(self):
        for mutate in (lambda v: v.update(mediaType='application/vnd.oci.artifact.manifest.v1+json'),
                       lambda v: v.update(artifactType='application/vnd.bijux.archive'),
                       lambda v: v['config'].update(urls=['https://example.invalid/object']),
                       lambda v: v['layers'][0].update(mediaType='application/gzip')):
            with self.subTest(mutate=mutate):
                self.clear_blobs();self.layout(change_manifest=mutate)
                with self.assertRaises(ConsumerError):
                    self.inspect()

    def clear_blobs(self):
        for path in (self.root / 'blobs/sha256').iterdir():
            path.unlink()

    def test_architecture_substitution_duplicate_platform_and_size_mismatch_refuse(self):
        mutations = (lambda v: v['manifests'][1]['platform'].update(architecture='arm64'),
                     lambda v: v['manifests'][0].update(size=1),
                     lambda v: v['manifests'][0]['platform'].update(architecture='s390x'))
        for mutate in mutations:
            self.clear_blobs();self.layout(change_index=mutate)
            with self.subTest(mutate=mutate), self.assertRaises(ConsumerError):
                self.inspect()
        self.clear_blobs();self.layout(change_config=lambda v: v.update(architecture='amd64'))
        with self.assertRaisesRegex(ConsumerError, 'substitutes'):
            self.inspect()

    def test_executable_identity_and_source_labels_are_closed(self):
        mutations = (lambda v: v['config'].update(User='0'),
                     lambda v: v['config'].update(Entrypoint=['/bin/sh']),
                     lambda v: v['config'].update(Cmd=['plan']),
                     lambda v: v['config']['Labels'].update({'org.opencontainers.image.revision': 'b' * 40}),
                     lambda v: v['config']['Labels'].pop('io.bijux.interface'),
                     lambda v: v['config'].update(Volumes={'/input': {}}),
                     lambda v: v['config'].update(OnBuild=['RUN unwanted']))
        for mutate in mutations:
            self.clear_blobs();self.layout(change_config=mutate)
            with self.subTest(mutate=mutate), self.assertRaises(ConsumerError):
                self.inspect()

    def test_environment_hygiene_rejects_tokens_duplicates_and_writable_search_paths(self):
        for value in ('GH_TOKEN=credential', 'PYTHONPATH=/input', 'PATH=.:/usr/bin',
                      'PATH=/var/tmp:/usr/bin', 'GPG_KEY=not-a-public-key', 'PYTHONUNBUFFERED=0'):
            def alter(config):
                if value.startswith('PATH='):
                    config['config']['Env'] = [entry for entry in config['config']['Env'] if not entry.startswith('PATH=')]
                config['config']['Env'].append(value)
            self.clear_blobs();self.layout(change_config=alter)
            with self.subTest(value=value), self.assertRaises(ConsumerError):
                self.inspect()

    def test_json_duplicates_nonfinite_invalid_members_and_bounds_refuse(self):
        self.layout()
        for body in (b'{"schemaVersion":2,"schemaVersion":2}', b'{"schemaVersion":NaN}',
                     raw({'schemaVersion': 2, 'mediaType': INDEX, 'manifests': [None]}), b'\xff'):
            (self.root / 'index.json').write_bytes(body)
            with self.subTest(body=body), self.assertRaises(ConsumerError):
                self.inspect()
        self.clear_blobs();self.layout()
        with patch.object(OCI, 'MAX_TOTAL', 10), self.assertRaises(ConsumerError):
            self.inspect()
        with patch.object(OCI, 'MAX_BLOBS', 1), self.assertRaises(ConsumerError):
            self.inspect()

    def test_both_owned_profiles_produce_identical_reports_on_repeated_reads(self):
        for repository in OCI.PROFILES:
            self.clear_blobs()
            self.layout(repository=repository)
            with self.subTest(repository=repository):
                first = self.inspect(expected_repository=repository)
                second = self.inspect(expected_repository=repository)
                self.assertEqual(first, second)

    def test_post_census_membership_change_cannot_receive_verified_report(self):
        self.layout()
        original = OCI.configuration
        def mutate(*args, **kwargs):
            result = original(*args, **kwargs)
            (self.root / 'unexpected').write_text('changed after full blob read')
            return result
        with patch.object(OCI, 'configuration', side_effect=mutate), self.assertRaisesRegex(ConsumerError, 'membership changed'):
            self.inspect()

    def test_complete_graph_read_does_not_change_layout_bytes_or_modes(self):
        self.layout()
        def census():
            return {str(p.relative_to(self.root)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mode)
                    for p in self.root.rglob('*') if p.is_file()}
        before = census()
        self.inspect()
        self.assertEqual(census(), before)
