"""Image execution cannot select its own trust or broaden the read-only profile."""
from __future__ import annotations

import copy
import hashlib
import json
import unittest

from .fixtures import ROOT
from consumer import ConsumerError
from consumer.runtime import contracts, resolver


def graph(platform='linux/amd64', configuration='sha256:' + 'e' * 64):
    manifest = json.dumps({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.manifest.v1+json',
                           'config': {'mediaType': 'application/vnd.oci.image.config.v1+json',
                                      'digest': configuration, 'size': 100},
                           'layers': [{'mediaType': 'application/vnd.oci.image.layer.v1.tar+gzip',
                                       'digest': 'sha256:' + '7' * 64, 'size': 200}]}, separators=(',', ':'))
    digest = 'sha256:' + hashlib.sha256(manifest.encode()).hexdigest()
    os_name, architecture = platform.split('/')
    index = json.dumps({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.index.v1+json',
                        'manifests': [{'digest': digest, 'mediaType': 'application/vnd.oci.image.manifest.v1+json',
                                       'size': len(manifest.encode()), 'platform': {'os': os_name, 'architecture': architecture}}]},
                       separators=(',', ':'))
    return {'manifest_digest': digest, 'configuration_digest': configuration,
            'oci_index': index, 'oci_manifest': manifest}, 'sha256:' + hashlib.sha256(index.encode()).hexdigest()


def bind_graph(row, configuration='sha256:' + 'e' * 64):
    fields, digest = graph(row['reference']['platform'], configuration)
    row.update(fields)
    row['reference']['image'] = contracts.PROFILES[row['reference']['profile']]['image'] + '@' + digest
    return row


def reference(profile='standards', platform='linux/amd64'):
    return {'schema_version': 1, 'profile': profile,
            'image': contracts.PROFILES[profile]['image'] + '@' + graph(platform)[1],
            'platform': platform, 'source_revision': 'b' * 40, 'interface': 1}


def release(profile='standards', *, state='released'):
    producer = {'repository': contracts.PROFILES[profile]['repository'],
                'repository_id': contracts.PROFILES[profile]['repository_id'], 'owner_id': contracts.OWNER_ID,
                'source_revision': 'b' * 40}
    if state == 'released':
        producer.update(kind='github-actions', workflow=contracts.PRODUCER, revision='c' * 40,
                        run_id=71, attempt=1, app_id=15368)
    else:
        producer.update(kind='local-source-build', context_sha256='sha256:' + '9' * 64,
                        builder='Docker 29.9.2; represented local fixture')
    return bind_graph({'reference': reference(profile), 'version': '0.1.0', 'state': state,
            'source_repository': contracts.PROFILES[profile]['repository'],
            'source_repository_id': contracts.PROFILES[profile]['repository_id'], 'producer': producer,
            'evidence': {key: 'sha256:' + 'f' * 64 for key in ('provenance', 'sbom', 'qualification')}})


class RuntimeResolutionTests(unittest.TestCase):
    def test_previous_and_current_records_resolve_without_execution_or_writes(self):
        old = release(); current = release()
        current['reference'].update(image=contracts.PROFILES['standards']['image'] + '@sha256:' + '1' * 64,
                                    source_revision='2' * 40)
        current['producer']['source_revision'] = '2' * 40
        current['version'] = '0.2.0'
        bind_graph(current, 'sha256:' + '1' * 64)
        catalogue = {'schema_version': 1, 'releases': [old, current]}
        before = copy.deepcopy(catalogue)
        for row in catalogue['releases']:
            result = resolver.resolve(row['reference'], catalogue, command='check',
                                      source_revision=row['reference']['source_revision'])
            self.assertEqual(result['version'], row['version'])
            self.assertFalse(result['execution_authorized'])
            self.assertEqual(result['configuration_digest'], row['configuration_digest'])
        self.assertEqual(catalogue, before)

    def test_tag_short_digest_wrong_package_platform_schema_and_extra_inputs_refuse(self):
        for field, wrong in [('image', 'ghcr.io/bijux/bijux-std:latest'),
                             ('image', 'ghcr.io/bijux/bijux-std@sha256:abc'),
                             ('image', 'ghcr.io/someone/bijux-std@sha256:' + 'a' * 64),
                             ('platform', 'linux/386'), ('schema_version', True),
                             ('interface', 1.0), ('source_revision', 'main'), ('extra', False)]:
            value = reference(); value[field] = wrong
            with self.subTest(field=field, wrong=wrong), self.assertRaises(ConsumerError):
                contracts.reference(value)

    def test_wrong_attested_source_repository_workflow_and_producer_identity_refuse(self):
        original = release()
        corruptions = [lambda row: row.__setitem__('source_repository', 'someone/bijux-std'),
                       lambda row: row['producer'].__setitem__('repository', 'someone/bijux-std'),
                       lambda row: row['producer'].__setitem__('workflow', '.github/workflows/arbitrary.yml'),
                       lambda row: row['producer'].__setitem__('source_revision', '0' * 40),
                       lambda row: row['producer'].__setitem__('run_id', True),
                       lambda row: row['producer'].__setitem__('attempt', 0),
                       lambda row: row['producer'].__setitem__('owner_id', float(contracts.OWNER_ID)),
                       lambda row: row['producer'].__setitem__('app_id', 1),
                       lambda row: row.__setitem__('source_repository_id', True),
                       lambda row: row['evidence'].pop('provenance'),
                       lambda row: row.__setitem__('configuration_digest', 'latest')]
        for index, corrupt in enumerate(corruptions):
            row = copy.deepcopy(original); corrupt(row)
            with self.subTest(corruption=index), self.assertRaises(ConsumerError):
                contracts.catalogue({'schema_version': 1, 'releases': [row]})

    def test_mismatched_old_new_source_and_unavailable_catalogue_do_not_fallback(self):
        catalogue = {'schema_version': 1, 'releases': [release()]}
        with self.assertRaisesRegex(ConsumerError, 'pin disagree'):
            resolver.resolve(reference(), catalogue, command='plan', source_revision='0' * 40)
        changed = reference(); changed['source_revision'] = '0' * 40
        with self.assertRaisesRegex(ConsumerError, 'unavailable'):
            resolver.resolve(changed, catalogue, command='check')
        with self.assertRaisesRegex(ConsumerError, 'unavailable'):
            resolver.resolve(reference(), {'schema_version': 1, 'releases': []}, command='check')

    def test_iac_profile_has_only_its_fixed_package_and_read_only_commands(self):
        catalogue = {'schema_version': 1, 'releases': [release('governance-read-only')]}
        for command in ('version', 'validate', 'compare'):
            self.assertEqual(resolver.resolve(reference('governance-read-only'), catalogue,
                                              command=command)['command'], command)
        for command in ('update', 'apply', 'recover', 'publish'):
            with self.subTest(command=command), self.assertRaisesRegex(ConsumerError, 'read-only'):
                resolver.resolve(reference('governance-read-only'), catalogue, command=command)

    def test_candidate_needs_separate_explicit_trust_and_is_never_a_release(self):
        catalogue = {'schema_version': 1, 'releases': [release(state='local-candidate')]}
        with self.assertRaisesRegex(ConsumerError, 'reviewed release'):
            resolver.resolve(reference(), catalogue, command='plan')
        result = resolver.resolve(reference(), catalogue, command='plan', allow_candidate=True)
        self.assertEqual(result['scope'], 'local-candidate')
        self.assertFalse(result['execution_authorized'])
        self.assertEqual(result['producer']['kind'], 'local-source-build')
        self.assertNotIn('run_id', result['producer'])
        with self.assertRaises(ConsumerError):
            resolver.resolve(reference(), catalogue, command='plan', allow_candidate=1)

    def test_duplicate_binding_and_missing_or_unexpected_catalogue_fields_refuse(self):
        for catalogue in ({'schema_version': True, 'releases': []},
                          {'schema_version': 1, 'releases': [release(), release()]},
                          {'schema_version': 1, 'releases': [], 'approved': True}):
            with self.assertRaises(ConsumerError):
                contracts.catalogue(catalogue)

    def test_exact_index_platform_leaf_and_configuration_graph_refuses_relabeling(self):
        for corruption in ('index-bytes', 'manifest-bytes', 'platform', 'config', 'leaf', 'duplicate-platform'):
            row = release()
            if corruption == 'index-bytes':
                row['oci_index'] += '\n'
            elif corruption == 'manifest-bytes':
                row['oci_manifest'] += '\n'
            elif corruption == 'platform':
                row['reference']['platform'] = 'linux/arm64'
            elif corruption == 'config':
                row['configuration_digest'] = 'sha256:' + '8' * 64
            elif corruption == 'leaf':
                row['manifest_digest'] = 'sha256:' + '8' * 64
            else:
                index = json.loads(row['oci_index'])
                index['manifests'].append(index['manifests'][0])
                row['oci_index'] = json.dumps(index, separators=(',', ':'))
                row['reference']['image'] = contracts.PROFILES['standards']['image'] + '@sha256:' + hashlib.sha256(row['oci_index'].encode()).hexdigest()
            with self.subTest(corruption=corruption), self.assertRaises(ConsumerError):
                contracts.release(row)
        direct = release()
        direct['reference']['image'] = contracts.PROFILES['standards']['image'] + '@' + direct['manifest_digest']
        direct['oci_index'] = None
        self.assertEqual(contracts.release(direct), direct)

    def test_source_catalogue_does_not_claim_any_existing_release(self):
        import json
        value = json.loads((ROOT / 'shared/bijux-checks/consumer/runtime/releases.json').read_text())
        self.assertEqual(contracts.catalogue(value), {'schema_version': 1, 'releases': []})
