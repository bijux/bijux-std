"""Candidate metadata never replaces independent producer or exact artifact bytes."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import contracts, evidence
from tests.foundation_images.test_contracts import candidate


class CandidateEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.request = contracts.inputs(candidate(), 'bijux/bijux-std')
        self.producer = {'kind': 'github-actions', 'repository': 'bijux/bijux-std',
            'repository_id': 1212849789, 'owner_id': 222414480, 'source_revision': 'a'*40,
            'revision': 'a'*40, 'workflow': '.github/workflows/release-foundation-image.yml',
            'run_id': 71, 'attempt': 2, 'app_id': 15368, 'event': 'workflow_dispatch', 'ref': 'refs/heads/main'}
        self.image = 'sha256:'+'b'*64
        self.platforms = {'linux/amd64': {'manifest_digest': 'sha256:'+'c'*64},
                          'linux/arm64': {'manifest_digest': 'sha256:'+'d'*64}}
        self.graph = {'status': 'verified', 'repository': 'bijux/bijux-std', 'source_revision': 'a'*40,
                      'version': '0.1.0', 'image_digest': self.image, 'platforms': self.platforms}
        self.version = {'version': '0.1.0', 'content_sha256': 'e'*64}
        self.qualified = {'status': 'qualified', 'source_plan_parity_verified': True,
            'repository': 'bijux/bijux-std', 'source_revision': 'a'*40, 'version': '0.1.0',
            'image_digest': self.image, 'platforms': list(self.platforms),
            'oci_graph_sha256': evidence.sha256(evidence.canonical(self.graph)),
            'source_version_sha256': evidence.sha256(evidence.canonical(self.version))}
        self.value, self.files = evidence.create(request=self.request, expected_producer=self.producer,
            graph=self.graph, qualification=self.qualified, source_version=self.version,
            context=b'exact context tar bytes', sbom={'bomFormat': 'CycloneDX', 'components': []})

    def validate(self, value=None, files=None, request=None, producer=None):
        return evidence.candidate(value or self.value, request=request or self.request,
            expected_producer=producer or self.producer, files=files or self.files)

    def replace(self, name, value):
        files=copy.deepcopy(self.files);record=copy.deepcopy(self.value)
        files[name]=evidence.canonical(value)
        record['artifacts'][name]=evidence.descriptor(record['artifacts'][name]['path'],files[name],evidence.ARTIFACTS[name])
        return record,files

    def test_complete_candidate_and_exact_promotion_request_bind_same_retained_bytes(self):
        self.assertEqual(self.validate(),self.value)
        inputs=candidate();inputs.update(operation='promote',candidate_run='71',candidate_attempt='2',
            image_digest=self.image,platform_manifests_json=json.dumps({p:r['manifest_digest'] for p,r in self.platforms.items()}),
            candidate_evidence_sha256=evidence.sha256(evidence.canonical(self.value)))
        promotion=contracts.inputs(inputs,'bijux/bijux-std')
        self.assertEqual(self.validate(request=promotion),self.value)
        promotion['candidate_evidence_sha256']='f'*64
        with self.assertRaisesRegex(ValueError,'semantic JSON'):self.validate(request=promotion)

    def test_self_reported_foreign_or_boolean_producer_is_not_independent_authority(self):
        for key,value in [('run_id',True),('app_id',True),('repository_id',True),('revision','f'*40),
                          ('workflow','.github/workflows/release-ghcr.yml'),('event','pull_request'),('ref','refs/heads/other')]:
            changed=copy.deepcopy(self.producer);changed[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):self.validate(producer=changed)
        record=copy.deepcopy(self.value);record['producer']['run_id']=72
        with self.assertRaisesRegex(ValueError,'independently verified'):self.validate(record)

    def test_artifact_omission_extra_reuse_bytes_and_boolean_size_refuse(self):
        corruptions=[lambda r:r['artifacts'].pop('provenance'),lambda r:r['artifacts']['context'].update(size=True),
            lambda r:r['artifacts']['sbom'].update(path='../sbom.json'),
            lambda r:r['artifacts']['sbom'].update(path='graph.json'),
            lambda r:r['artifacts']['sbom'].update(media_type='application/x-tar')]
        for corrupt in corruptions:
            record=copy.deepcopy(self.value);corrupt(record)
            with self.assertRaises(ValueError):self.validate(record)
        files=copy.deepcopy(self.files);files['context']+=b'changed'
        with self.assertRaises(ValueError):self.validate(files=files)

    def test_partial_or_tarbundle_cannot_supply_executable_whole_platform_proof(self):
        for key,value in [('status','partial'),('source_plan_parity_verified',False),
                          ('source_plan_parity_verified',1),('image_digest','sha256:'+'f'*64),
                          ('platforms',['linux/amd64']),('oci_graph_sha256','0'*64)]:
            changed=copy.deepcopy(self.qualified);changed[key]=value
            record,files=self.replace('qualification',changed)
            with self.subTest(key=key),self.assertRaises(ValueError):self.validate(record,files)
        record=copy.deepcopy(self.value);record['kind']='oras-archive'
        with self.assertRaisesRegex(ValueError,'artifact domain'):self.validate(record)

    def test_provenance_source_context_and_image_are_exact(self):
        provenance=evidence.decode(self.files['provenance'])
        for key in ('subject','producer','context_sha256'):
            changed=copy.deepcopy(provenance);changed['predicate'][key]='unbound'
            record,files=self.replace('provenance',changed)
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'provenance'):self.validate(record,files)
        changed=copy.deepcopy(provenance);changed['subject'][0]['digest']['sha256']='f'*64
        record,files=self.replace('provenance',changed)
        with self.assertRaises(ValueError):self.validate(record,files)

    def test_duplicate_nonfinite_oversized_and_unserializable_json_refuse(self):
        for raw in (b'{"x":1,"x":2}',b'{"x":NaN}',b'[]',b' '*(contracts.MAX_EVIDENCE_BYTES+1)):
            with self.assertRaises(ValueError):evidence.decode(raw)
        for value in ({'x':float('inf')},{'x':b'not-json'}):
            with self.assertRaises(ValueError):evidence.canonical(value)

    def test_wrong_source_and_platform_manifest_with_self_consistent_artifact_hash_refuse(self):
        graph=copy.deepcopy(self.graph);graph['source_revision']='f'*40
        record,files=self.replace('graph',graph)
        with self.assertRaisesRegex(ValueError,'source/version'):self.validate(record,files)
        record=copy.deepcopy(self.value);record['platform_manifests']['linux/arm64']='sha256:'+'f'*64
        with self.assertRaisesRegex(ValueError,'platform manifests'):self.validate(record)
