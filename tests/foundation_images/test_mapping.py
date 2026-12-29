"""External mapping bytes remain inert until maintained origin verification."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-checks'))
sys.path.insert(0,str(ROOT/'shared/bijux-gh/scripts'))
from foundation_image import contracts,evidence,mapping,mapping_recovery
from tests.foundation_images.test_contracts import candidate
from tests.foundation_images import test_oci as graph_fixture


class ReleaseMappingTests(unittest.TestCase):
    def setUp(self):
        self.fixture=graph_fixture.LayoutTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        digest=self.fixture.layout();self.graph=self.fixture.inspect(expected_index=digest)
        self.request=contracts.inputs(candidate(),'bijux/bijux-std')
        self.producer={'kind':'github-actions','repository':'bijux/bijux-std','repository_id':1212849789,
            'owner_id':222414480,'source_revision':'a'*40,'revision':'a'*40,
            'workflow':'.github/workflows/release-foundation-image.yml','run_id':71,'attempt':2,
            'app_id':15368,'event':'workflow_dispatch','ref':'refs/heads/main'}
        self.subject={key:self.request[key] for key in evidence.SUBJECT_FIELDS}
        self.candidate={'schema_version':1,'kind':evidence.KIND,'subject':self.subject,'producer':self.producer,
            'image_digest':digest,'platform_manifests':{key:row['manifest_digest'] for key,row in self.graph['platforms'].items()},
            'artifacts':{name:{'sha256':'c'*64} for name in evidence.ARTIFACTS}}
        self.publisher={**self.producer,'run_id':72,'attempt':1}
        self.registry={'schema_version':1,'state':'present','authenticated':True,'complete':True,'digest':digest,
            'target':'ghcr.io/bijux/bijux-std:v0.1.0','media_type':graph_fixture.INDEX}
        self.value=mapping.create(self.candidate,self.graph,publisher_identity=self.publisher,registry=self.registry)
        self.path=self.fixture.root.parent/'release.json';self.bundle=self.fixture.root.parent/'bundle.json'
        self.path.write_bytes(evidence.canonical(self.value));self.bundle.write_text('{"represented":"bundle"}')
        self.reference=self.value['catalogue']['releases'][0]['reference'];self.calls=[]

    def origin(self,subject,bundle,expected):
        self.calls.append(expected)
        return {'status':'verified','repository_id':1212849789,'owner_id':222414480,
            'subject_sha256':expected['subject_sha256'],'context_source':{'revision':'a'*40},
            'root_source':{'revision':'a'*40,'path':contracts.PRODUCER},
            'signer':{'repository':'bijux/bijux-std','revision':'a'*40,'path':contracts.PRODUCER},
            'execution':{'run_id':72,'attempt':1,'event':'workflow_dispatch'},'closure':{'status':'verified','represented':True}}

    def verify(self,**kwargs):
        return mapping.verify(self.path,self.bundle,expected_reference=self.reference,expected_version='0.1.0',
            expected_publisher=self.publisher,verify_origin=kwargs.get('verify_origin',self.origin))

    def test_signed_mapping_returns_two_closed_runtime_rows_only_after_live_verifier(self):
        result=self.verify();self.assertEqual(result['status'],'verified');self.assertEqual(len(self.calls),1)
        self.assertEqual(len(result['catalogue']['releases']),2);self.assertFalse(result['execution_authorized'])
        self.assertEqual(mapping.asset_names('0.1.0',run=72,attempt=1)['mapping'],'foundation-image-0.1.0.json')

    def test_no_saved_verification_or_missing_live_verifier_can_enable_runtime(self):
        for callback in (None,{'status':'verified'},lambda *args:True,lambda *args:{'status':'verified'}):
            with self.subTest(callback=type(callback).__name__),self.assertRaises(ValueError):self.verify(verify_origin=callback)

    def test_origin_subject_source_publisher_and_closure_all_must_match(self):
        for key,value in [('repository_id',True),('subject_sha256','f'*64),('context_source',{'revision':'f'*40}),
            ('execution',{'run_id':71,'attempt':2,'event':'workflow_dispatch'}),('closure',None),
            ('signer',{'repository':'foreign/repo','revision':'a'*40,'path':contracts.PRODUCER})]:
            def changed(*args):
                result=self.origin(*args);result[key]=value;return result
            with self.subTest(key=key),self.assertRaises(ValueError):self.verify(verify_origin=changed)

    def test_changed_version_digest_platform_or_producer_refuses_before_verification(self):
        corruptions=[lambda v:v['subject'].update(version='0.2.0'),
            lambda v:v.update(image_digest='sha256:'+'f'*64),
            lambda v:v['catalogue']['releases'].pop(),
            lambda v:v['catalogue']['releases'][0]['producer'].update(attempt=3),
            lambda v:v.update(kind='oras-archive')]
        for corrupt in corruptions:
            value=copy.deepcopy(self.value);corrupt(value);self.path.write_bytes(evidence.canonical(value))
            with self.assertRaises(ValueError):self.verify()
            self.assertEqual(self.calls,[])

    def test_unavailable_partial_or_archive_registry_does_not_create_release(self):
        for key,value in [('state','unavailable'),('complete',False),('authenticated',False),
                          ('digest','sha256:'+'f'*64),('media_type','application/vnd.oci.artifact.manifest.v1+json')]:
            registry={**self.registry,key:value}
            with self.subTest(key=key),self.assertRaises(ValueError):
                mapping.create(self.candidate,self.graph,publisher_identity=self.publisher,registry=registry)

    def test_mapping_and_bundle_aliases_and_mutation_are_refused(self):
        alias=self.path.with_name('alias.json');alias.symlink_to(self.path)
        with self.assertRaises(ValueError):mapping.ordinary(alias)
        def changed(*args):
            result=self.origin(*args);self.path.write_text('{}');return result
        with self.assertRaisesRegex(ValueError,'changed during'):self.verify(verify_origin=changed)

    def test_all_supported_versions_have_distinct_assets_and_no_latest_alias(self):
        a=mapping.asset_names('0.1.0',run=72,attempt=1);b=mapping.asset_names('0.2.0',run=73,attempt=1)
        self.assertTrue(set(a.values()).isdisjoint(b.values()))
        for version in ('latest','01.0.0','1.2.3-rc1'):
            with self.assertRaises(ValueError):mapping.asset_names(version,run=72,attempt=1)

    def test_retry_publisher_keeps_version_mapping_bytes_and_adds_distinct_signature_asset(self):
        second=mapping.create(self.candidate,self.graph,publisher_identity={**self.publisher,'run_id':73,'attempt':2},registry=self.registry)
        self.assertEqual(evidence.canonical(second),evidence.canonical(self.value))
        first=mapping.asset_names('0.1.0',run=72,attempt=1);retry=mapping.asset_names('0.1.0',run=73,attempt=2)
        self.assertEqual(first['mapping'],retry['mapping']);self.assertNotEqual(first['bundle'],retry['bundle'])
        self.assertEqual(mapping.release_tag('0.1.0'),'foundation-image-v0.1.0')

    def test_explicit_repair_signer_has_separate_source_and_cannot_change_the_image(self):
        original = {**self.publisher, 'run_id': 52502302334, 'attempt': 1}
        signer = {**self.publisher, 'source_revision': 'd' * 40, 'revision': 'd' * 40,
                  'run_id': 99, 'attempt': 1}
        def repaired(*arguments):
            value = self.origin(*arguments)
            value['context_source']['revision'] = 'd' * 40
            value['root_source']['revision'] = 'd' * 40
            value['signer']['revision'] = 'd' * 40
            value['execution'].update(run_id=99, attempt=1)
            return value
        with patch.object(mapping_recovery, 'IMAGE_SOURCE', 'a' * 40), \
                patch.object(mapping_recovery, 'MAPPING_SHA256', evidence.sha256(self.path.read_bytes())):
            result = mapping.verify(self.path, self.bundle, expected_reference=self.reference,
                expected_version='0.1.0', expected_publisher=original,
                expected_repair_signer=signer, verify_origin=repaired)
            self.assertEqual(result['status'], 'verified')
            self.assertEqual(self.calls[-1]['source_revision'], 'd' * 40)
            self.assertEqual(result['catalogue']['releases'][0]['reference']['source_revision'], 'a' * 40)
            with self.assertRaises(ValueError):
                mapping.verify(self.path, self.bundle, expected_reference=self.reference,
                    expected_version='0.1.0', expected_publisher=original, verify_origin=repaired)
            with self.assertRaises(ValueError):
                mapping.verify(self.path, self.bundle, expected_reference=self.reference,
                    expected_version='0.1.0', expected_publisher=original,
                    expected_repair_signer={**signer, 'source_revision': 'a' * 40, 'revision': 'a' * 40},
                    verify_origin=repaired)

    def test_repair_signer_cannot_authorize_another_mapping_or_original_promoter(self):
        signer = {**self.publisher, 'source_revision': 'd' * 40, 'revision': 'd' * 40}
        with self.assertRaisesRegex(ValueError, 'exact recorded'):
            mapping.verify(self.path, self.bundle, expected_reference=self.reference,
                expected_version='0.1.0', expected_publisher=self.publisher,
                expected_repair_signer=signer, verify_origin=self.origin)
        self.assertEqual(self.calls, [])
