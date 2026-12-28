"""Represented platform artifacts exercise actual OCI transport and evidence assembly."""
from __future__ import annotations

import copy
import hashlib
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import assembly, contracts, evidence, layout, oci, qualification
from tests.foundation_images import test_oci as fixtures


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'artifacts/foundation-images/assembly-controls'
        parent.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=parent);self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        raw = {key: '' for key in contracts.FIELDS}
        raw.update(operation='candidate', accepted_commit=fixtures.REVISION, release_tag='v0.1.0')
        self.request = contracts.inputs(raw, 'bijux/bijux-std')
        profile = contracts.profile(self.request['repository'])
        self.producer = {'kind': 'github-actions', 'repository': self.request['repository'],
            'repository_id': profile['repository_id'], 'owner_id': profile['owner_id'],
            'source_revision': fixtures.REVISION, 'workflow': profile['workflow'], 'revision': fixtures.REVISION,
            'run_id': 123, 'attempt': 1, 'app_id': 15368, 'event': 'workflow_dispatch', 'ref': 'refs/heads/main'}
        self.outputs = {platform: self.platform(platform) for platform in profile['platforms']}

    def platform(self, platform):
        fixture = fixtures.LayoutTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        fixture.expect['expected_platforms'] = [platform]
        image = fixture.layout(nested=True)
        graph = oci.inspect_layout(fixture.root, **{**fixture.expect, 'expected_index': image})
        leaf = graph['platforms'][platform]['manifest_digest']
        root = self.root / platform.split('/')[1];root.mkdir()
        layout.archive(fixture.root, root / 'image.tar')
        source = {'version': '0.1.0', 'digest_kind': 'consumer-implementation', 'content_sha256': 'd' * 64,
                  'interface': {'schema_version': 1, 'commands': sorted(qualification.HOST_COMMANDS)}}
        sbom = {'bomFormat': 'CycloneDX', 'specVersion': '1.6', 'version': 1,
                'metadata': {'component': {'type': 'application', 'name': 'bijux-std', 'version': '0.1.0',
                             'bom-ref': self.request['repository'] + '@' + fixtures.REVISION,
                             'externalReferences': [{'type': 'vcs', 'url': 'https://github.com/' + self.request['repository'] + '/commit/' + fixtures.REVISION}]}},
                'components': [{'type': 'library', 'bom-ref': 'fixture-common', 'name': 'common', 'version': '1'}]}
        prefix = platform.replace('/', '-');fixture_hashes = {'fixture': {'sha256': 'e' * 64, 'mode': 420}}
        observations = [{'name': prefix + '-' + name, 'platform': platform, 'exit_status': status,
                         'input_hashes': fixture_hashes} for name, status in
                        [('version', 0), ('licences', 0), ('plan', 0), ('check', 1)]]
        source_observations = [{'name': prefix + '-' + name, 'command': name, 'exit_status': status,
                                'input_hashes': fixture_hashes} for name, status in [('plan', 0), ('check', 1)]]
        qualified = {'status': 'qualified', 'repository': self.request['repository'],
            'source_revision': fixtures.REVISION, 'version': '0.1.0', 'image_digest': image, 'platforms': [platform],
            'source_plan_parity_verified': True, 'oci_graph_sha256': evidence.sha256(evidence.canonical(graph)),
            'source_version_sha256': evidence.sha256(evidence.canonical(source)),
            'project_license_hashes': {path: 'f' * 64 for path in contracts.profile(self.request['repository'])['license_paths']},
            'observations': observations, 'source_observations': source_observations}
        payload = {'status': 'observed', 'repository': self.request['repository'], 'source_revision': fixtures.REVISION,
            'version': '0.1.0', 'image_digest': image, 'platform': platform,
            'forbidden_runtime': {'commands': [], 'modules': [], 'apk_packages': [], 'python_distributions': []},
            'sbom': sbom, 'sbom_sha256': evidence.sha256(evidence.canonical(sbom))}
        files = {'context': b'context for ' + platform.encode(), 'graph': evidence.canonical(graph),
                 'qualification': evidence.canonical(qualified), 'source_version': evidence.canonical(source),
                 'payload': evidence.canonical(payload), 'sbom': evidence.canonical(sbom)}
        descriptions = {}
        for name, relative in assembly.FILES.items():
            body = files[name];path = root / relative;path.parent.mkdir(parents=True, exist_ok=True);path.write_bytes(body)
            descriptions[name] = {'path': relative, 'sha256': hashlib.sha256(body).hexdigest(), 'size': len(body)}
        result = {'schema_version': 1, 'status': 'qualified', 'repository': self.request['repository'],
            'source_revision': fixtures.REVISION, 'version': '0.1.0', 'platform': platform,
            'image_digest': image, 'platform_manifest': leaf, 'context_sha256': descriptions['context']['sha256'],
            'files': descriptions, 'build_invocations': 1, 'executed_subject_digest': image,
            'final_multi_platform_index_executed': False, 'registry_publication': False}
        (root / 'result.json').write_bytes(evidence.canonical(result))
        return root

    def test_two_real_oci_graphs_become_one_unexecuted_index_with_platform_evidence(self):
        result = assembly.assemble(self.request, self.outputs, self.root / 'output', producer=self.producer)
        self.assertTrue(result['parent_index_verified']);self.assertFalse(result['parent_index_executed'])
        self.assertFalse(result['rebuild_performed'])
        evidence_dir = Path(result['evidence'])
        self.assertEqual({path.name for path in evidence_dir.iterdir()},
                         {'candidate.json', 'context.tar', 'graph.json', 'qualification.json', 'source_version.json', 'sbom.json', 'provenance.json'})
        candidate = evidence.decode((evidence_dir / 'candidate.json').read_bytes())
        files = {name: (evidence_dir / (name + ('.tar' if name == 'context' else '.json'))).read_bytes()
                 for name in evidence.ARTIFACTS}
        evidence.candidate(candidate, request=self.request, expected_producer=self.producer, files=files)
        qualification = evidence.decode(files['qualification'])
        for platform, root in self.outputs.items():
            original = evidence.decode((root / 'result.json').read_bytes())
            self.assertEqual(qualification['platform_executions'][platform]['executed_subject_digest'], original['image_digest'])
            self.assertNotEqual(original['image_digest'], original['platform_manifest'])
        refs = [row['bom-ref'] for row in evidence.decode(files['sbom'])['components']]
        self.assertEqual(len(refs), len(set(refs)))
        self.assertTrue(any('linux/arm64' in value for value in refs))
        self.assertTrue(any('linux/amd64' in value for value in refs))
        with tarfile.open(fileobj=io.BytesIO(files['context'])) as archive:
            self.assertEqual(archive.getnames(), ['amd64/context.tar', 'arm64/context.tar'])
        restored = layout.extract(result['layout'], self.root / 'independent')
        verified = oci.inspect_layout(restored, expected_repository=self.request['repository'],
            expected_source=fixtures.REVISION, expected_version='0.1.0',
            expected_platforms=contracts.profile(self.request['repository'])['platforms'], expected_index=result['image_digest'])
        self.assertEqual({name: row['manifest_digest'] for name, row in verified['platforms'].items()}, result['platform_manifests'])

    def test_mutated_artifact_missing_platform_and_forged_producer_refuse(self):
        with self.assertRaises(ValueError):
            assembly.assemble(self.request, {'linux/arm64': self.outputs['linux/arm64']}, self.root / 'missing', producer=self.producer)
        with self.assertRaises(ValueError):
            assembly.assemble(self.request, self.outputs, self.root / 'forged', producer={**self.producer, 'app_id': 1})
        path = self.outputs['linux/arm64'] / 'context.tar';path.write_bytes(path.read_bytes() + b'changed')
        with self.assertRaises(ValueError):
            assembly.assemble(self.request, self.outputs, self.root / 'corrupt', producer=self.producer)

    def test_mismatched_executed_subject_and_modified_oci_archive_refuse(self):
        root = self.outputs['linux/arm64'];result = evidence.decode((root / 'result.json').read_bytes())
        result['executed_subject_digest'] = result['platform_manifest']
        (root / 'result.json').write_bytes(evidence.canonical(result))
        with self.assertRaisesRegex(ValueError, 'actual executed image subject'):
            assembly.assemble(self.request, self.outputs, self.root / 'wrong-subject', producer=self.producer)
        result['executed_subject_digest'] = result['image_digest']
        (root / 'result.json').write_bytes(evidence.canonical(result))
        (root / 'image.tar').write_bytes(b'not an OCI archive')
        with self.assertRaises(tarfile.ReadError):
            assembly.assemble(self.request, self.outputs, self.root / 'bad-archive', producer=self.producer)

    def test_self_consistent_but_unqualified_or_unlicensed_evidence_refuses(self):
        root = self.outputs['linux/arm64'];result_path = root / 'result.json'
        for key, mutate in [('missing-parity', lambda value: value.update(source_plan_parity_verified=False)),
                            ('missing-licence', lambda value: value.update(project_license_hashes={})),
                            ('missing-source-observation', lambda value: value.update(source_observations=[]))]:
            result = evidence.decode(result_path.read_bytes())
            path = root / assembly.FILES['qualification'];original = path.read_bytes()
            value = evidence.decode(original);mutate(value);body = evidence.canonical(value);path.write_bytes(body)
            result['files']['qualification']['size'] = len(body)
            result['files']['qualification']['sha256'] = evidence.sha256(body)
            result_path.write_bytes(evidence.canonical(result))
            with self.subTest(case=key), self.assertRaises(ValueError):
                assembly.assemble(self.request, self.outputs, self.root / key, producer=self.producer)
            path.write_bytes(original);result['files']['qualification']['size'] = len(original)
            result['files']['qualification']['sha256'] = evidence.sha256(original)
            result_path.write_bytes(evidence.canonical(result))

    def test_matching_foreign_sbom_roots_cannot_replace_the_admitted_source(self):
        for root in self.outputs.values():
            result_path = root / 'result.json';result = evidence.decode(result_path.read_bytes())
            sbom_path = root / assembly.FILES['sbom'];sbom = evidence.decode(sbom_path.read_bytes())
            sbom['metadata']['component'] = {'type': 'application', 'name': 'foreign', 'version': '9.9.9',
                'bom-ref': 'foreign/project@' + 'f' * 40,
                'externalReferences': [{'type': 'vcs', 'url': 'https://github.com/foreign/project/commit/' + 'f' * 40}]}
            sbom_body = evidence.canonical(sbom);sbom_path.write_bytes(sbom_body)
            payload_path = root / assembly.FILES['payload'];payload = evidence.decode(payload_path.read_bytes())
            payload['sbom'] = sbom;payload['sbom_sha256'] = evidence.sha256(sbom_body)
            payload_body = evidence.canonical(payload);payload_path.write_bytes(payload_body)
            for name, body in [('sbom', sbom_body), ('payload', payload_body)]:
                result['files'][name]['sha256'] = evidence.sha256(body)
                result['files'][name]['size'] = len(body)
            result_path.write_bytes(evidence.canonical(result))
        with self.assertRaisesRegex(ValueError, 'SBOM source component differs'):
            assembly.assemble(self.request, self.outputs, self.root / 'foreign-sbom', producer=self.producer)


if __name__ == '__main__':
    unittest.main()
