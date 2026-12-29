"""Only the foundation pair can produce bounded executable-image requests."""
import copy
import json
import sys
import subprocess
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-checks'))
sys.path.insert(0,str(ROOT/'shared/bijux-gh/scripts'))
from foundation_image import contracts


def candidate():
    return {'operation':'candidate','accepted_commit':'a'*40,'release_tag':'v0.1.0',
            'candidate_run':'','candidate_attempt':'','image_digest':'',
            'platform_manifests_json':'','candidate_evidence_sha256':''}


def promotion():
    value=candidate();value.update(operation='promote',candidate_run='741',candidate_attempt='2',
        image_digest='sha256:'+'b'*64,candidate_evidence_sha256='c'*64,
        platform_manifests_json=json.dumps({'linux/amd64':'sha256:'+'d'*64,'linux/arm64':'sha256:'+'e'*64}))
    return value


class FoundationImageContractTests(unittest.TestCase):
    def test_source_version_command_imports_its_owned_adjacent_consumer(self):
        result = subprocess.run(contracts.profile('bijux/bijux-std')['source_version'],
                                cwd=ROOT, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(json.loads(result.stdout)['version'], '0.1.0')

    def test_exact_pair_profiles_are_derived_and_return_independent_closed_values(self):
        for name,repo_id in [('bijux/bijux-std',1212849789),('bijux/bijux-iac',1223469411)]:
            p=contracts.profile(name,repo_id);self.assertEqual(p['source_url'],'https://github.com/'+name)
            self.assertEqual(p['destination'],'ghcr.io/'+name);self.assertEqual(p['workflow'],'.github/workflows/release-foundation-image.yml')
            self.assertEqual(p['user'],'65532:65532');p['context']['command'].append('untrusted')
            self.assertNotIn('untrusted',contracts.profile(name)['context']['command'])
        for args in [('bijux/bijux-atlas',None),('someone/bijux-std',None),('bijux/bijux-std',True),('bijux/bijux-std',1223469411)]:
            with self.subTest(args=args),self.assertRaises(ValueError):contracts.profile(*args)
        with self.assertRaises(ValueError):contracts.profile('bijux/bijux-std',owner_id=True)

    def test_candidate_and_promotion_have_disjoint_authority_and_exact_inputs(self):
        a=contracts.inputs(candidate(),'bijux/bijux-std');self.assertNotIn('candidate_run',a)
        b=contracts.inputs(promotion(),'bijux/bijux-iac');self.assertEqual(b['candidate_attempt'],2)
        self.assertEqual(b['version'],'0.1.0');self.assertEqual(len(b['platform_manifests']),2)
        for key in contracts.PROMOTION_FIELDS:
            value=candidate();value[key]=promotion()[key]
            with self.subTest(key=key),self.assertRaises(ValueError):contracts.inputs(value,'bijux/bijux-std')

    def test_bad_source_tag_identity_digest_platform_and_extra_authority_refuse(self):
        corruptions=[lambda v:v.update(accepted_commit='main'),lambda v:v.update(release_tag='v01.0.0'),
            lambda v:v.update(candidate_run='0741'),lambda v:v.update(candidate_attempt=True),
            lambda v:v.update(image_digest='latest'),lambda v:v.update(candidate_evidence_sha256='sha256:'+'c'*64),
            lambda v:v.update(destination='ghcr.io/someone/target'),
            lambda v:v.update(platform_manifests_json='{"linux/amd64":"sha256:'+'d'*64+'"}'),
            lambda v:v.update(platform_manifests_json=json.dumps({'linux/amd64':'sha256:'+'d'*64,'linux/arm64':'sha256:'+'d'*64})),
            lambda v:v.update(platform_manifests_json='{"linux/amd64":"sha256:'+'d'*64+'","linux/amd64":"sha256:'+'e'*64+'"}')]
        for i,corrupt in enumerate(corruptions):
            value=promotion();corrupt(value)
            with self.subTest(corruption=i),self.assertRaises(ValueError):contracts.inputs(value,'bijux/bijux-std')

    def test_dispatch_roster_and_native_artifact_names_have_one_owner(self):
        self.assertEqual(set(contracts.dispatch_inputs()),set(contracts.FIELDS))
        self.assertEqual(contracts.dispatch_inputs()['operation']['options'],['candidate','bootstrap','promote','repair-mapping'])
        self.assertEqual(contracts.artifact_names(741,2),{'evidence':'foundation-image-evidence-741-2','layout':'foundation-image-layout-741-2'})
        for run,attempt in [(True,1),(1,0),('1',1)]:
            with self.assertRaises(ValueError):contracts.artifact_names(run,attempt)
        for name in ('../outside','/etc/passwd','a\\b','a/../b','a\nb'):
            with self.assertRaises(ValueError):contracts.relative_file(name)

    def test_history_identity_has_one_exact_owning_dispatch_serialization(self):
        for raw in (candidate(),promotion()):
            request=contracts.inputs(raw,'bijux/bijux-std')
            identity=contracts.request_identity(request)
            self.assertEqual(identity['repository'],'bijux-std')
            self.assertEqual(identity['workflow'],contracts.WORKFLOW)
            self.assertEqual(contracts.inputs(identity['inputs'],'bijux/bijux-std'),request)
            self.assertEqual(len(contracts.request_sha256(request)),64)
            changed=copy.deepcopy(request);changed['owner_id']=True
            with self.assertRaises(ValueError):contracts.request_identity(changed)
