"""Policy interpretation of real maintained-verifier output; fixtures authenticate nothing."""
import copy
import importlib
import json
import hashlib
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
ATTESTATION=importlib.import_module('bijux_ci.provenance.attestation')


class VerifiedCertificatePolicyTests(unittest.TestCase):
    def fixture(self):
        data=json.loads((Path(__file__).with_name('fixtures')/'verified-manual.json').read_bytes())
        certificate=data['verification'][0]['verificationResult']['signature']['certificate']
        policy=dict(repository='bijux/bijux-iac-qualification',repository_id=1513781654,owner_id=222414480,
            signer_repository='bijux/bijux-std-qualification',signer_path='.github/workflows/reusable-proof.yml',
            signer_revision=certificate['buildSignerDigest'],root_path='.github/workflows/root-proof.yml',
            source_ref='refs/heads/main',role='existing-main',accepted_policy_revision='c'*40,
            signer_job_name=data['jobs']['jobs'][0]['name'],workflow_id=data['run']['workflow_id'])
        digest=data['verification'][0]['verificationResult']['statement']['subject'][0]['digest']['sha256']
        return data,policy,digest

    def verify(self,data,policy,digest):
        return ATTESTATION._checked_origin(data['verification'],digest,policy,data['run'],data['jobs'],data['checks'])

    def test_actual_certificate_mapping_keeps_distinct_root_and_signer_roles(self):
        data,policy,digest=self.fixture();origin=self.verify(data,policy,digest)
        self.assertNotEqual(origin['root_source']['revision'],origin['signer']['revision'])
        self.assertIn('no signed check_run_id',origin['signer']['job_claim_scope'])
        self.assertEqual(origin['execution']['native_head_sha'],data['run']['head_sha'])

    def test_missing_or_substituted_certificate_claims_refuse(self):
        for field in ('issuer','sourceRepositoryIdentifier','sourceRepositoryOwnerIdentifier','buildSignerURI',
                'buildSignerDigest','buildConfigURI','buildConfigDigest','runInvocationURI','buildTrigger','runnerEnvironment'):
            data,policy,digest=self.fixture();data['verification'][0]['verificationResult']['signature']['certificate'].pop(field)
            with self.subTest(field=field),self.assertRaises(ValueError):self.verify(data,policy,digest)
        data,policy,digest=self.fixture();certificate=data['verification'][0]['verificationResult']['signature']['certificate']
        certificate['buildConfigDigest'],certificate['buildSignerDigest']=certificate['buildSignerDigest'],certificate['buildConfigDigest']
        with self.assertRaises(ValueError):self.verify(data,policy,digest)

    def test_wrong_native_attempt_app_suite_workflow_or_subject_refuse(self):
        for mutation in ('attempt','app','suite','workflow','subject','ambiguous-signer','missing-check','incomplete-jobs'):
            data,policy,digest=self.fixture()
            if mutation=='attempt':data['run']['run_attempt']+=1
            elif mutation=='app':data['checks']['check_runs'][0]['app']['id']=1
            elif mutation=='suite':data['checks']['check_runs'][0]['check_suite']['id']=1
            elif mutation=='workflow':data['run']['workflow_id']+=1
            elif mutation=='subject':digest='f'*64
            elif mutation=='ambiguous-signer':
                row=copy.deepcopy(data['jobs']['jobs'][0]);row['id']+=1;data['jobs']['jobs'].append(row);data['jobs']['total_count']+=1
            elif mutation=='missing-check':data['checks']={'total_count':0,'check_runs':[]}
            else:data['jobs']['total_count']+=1
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):self.verify(data,policy,digest)

    def test_synthetic_merge_context_is_separate_from_native_pr_attachment(self):
        data,policy,digest=self.fixture();certificate=data['verification'][0]['verificationResult']['signature']['certificate']
        policy.update(role='accepted-pull-request',source_ref='refs/pull/12/merge');data['run']['event']='pull_request'
        certificate.update(buildTrigger='pull_request',sourceRepositoryRef=policy['source_ref'],
            buildConfigURI='https://github.com/'+policy['repository']+'/'+policy['root_path']+'@'+policy['source_ref'])
        data['run']['head_sha']='d'*40;data['jobs']['jobs'][0]['head_sha']='d'*40;data['checks']['check_runs'][0]['head_sha']='d'*40
        origin=self.verify(data,policy,digest)
        self.assertNotEqual(origin['execution']['native_head_sha'],origin['context_source']['revision'])


class MaintainedVerifierBoundaryTests(unittest.TestCase):
    fixture=VerifiedCertificatePolicyTests.fixture
    def test_public_entrypoint_runs_maintained_verifier_and_checks_fresh_sources(self):
        data,policy,_=self.fixture()
        certificate=data['verification'][0]['verificationResult']['signature']['certificate']
        root_document={'jobs':{'proof':{'uses':policy['signer_repository']+'/'+policy['signer_path']+'@'+policy['signer_revision']}}}
        signer_document={'jobs':{'sign':{'steps':[{'run':'true'}]}}}
        source={policy['root_path']:json.dumps(root_document).encode(),policy['signer_path']:json.dumps(signer_document).encode()}
        root_revision=certificate['buildConfigDigest']
        leaf_key=policy['signer_repository']+'@'+policy['signer_revision']+':'+policy['signer_path']
        policy.update(signer_repository_id=1513781568,signer_owner_id=222414480,
            context_source_revision=certificate['sourceRepositoryDigest'],
            root_sha256=hashlib.sha256(source[policy['root_path']]).hexdigest(),
            signer_sha256=hashlib.sha256(source[policy['signer_path']]).hexdigest())
        policy['closure']={'nodes':[
            dict(kind='root',repository=policy['repository'],revision=root_revision,path=policy['root_path'],sha256=policy['root_sha256']),
            dict(kind='workflow',repository=policy['signer_repository'],revision=policy['signer_revision'],path=policy['signer_path'],sha256=policy['signer_sha256'])],
            'edges':[['$root',leaf_key]]}
        data['run']['referenced_workflows']=[dict(path=policy['signer_repository']+'/'+policy['signer_path']+'@'+policy['signer_revision'],sha=policy['signer_revision'])]
        current=dict(run=data['run'],jobs=data['jobs'],checks=data['checks'])
        def metadata(name):
            return dict(full_name=name,id=policy['repository_id'] if name==policy['repository'] else policy['signer_repository_id'],owner=dict(id=222414480))
        storage=ROOT/'artifacts/native-ci-provenance'
        storage.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=storage) as directory:
            directory=Path(directory);subject=directory/'subject.json';bundle=directory/'bundle.json';trust=directory/'trust.json'
            subject.write_bytes(b'public subject');bundle.write_bytes(b'public bundle');trust.write_bytes(b'accepted roots')
            policy['trusted_root_sha256']=hashlib.sha256(trust.read_bytes()).hexdigest()
            data['verification'][0]['verificationResult']['statement']['subject'][0]['digest']['sha256']=hashlib.sha256(subject.read_bytes()).hexdigest()
            output=json.dumps(data['verification']).encode();reads=[]
            def read(repository,revision,path):
                reads.append((repository,revision,path));return source[path]
            def invoke():
                return ATTESTATION.verify(subject,bundle,policy,run=data['run'],jobs=data['jobs'],checks=data['checks'],
                    metadata=metadata,source_bytes=read,trusted_root=trust,reobserve=lambda:current,parser=json.loads)
            with patch.object(ATTESTATION.subprocess,'check_output',return_value='gh version 2.107.0 (2026-12-01)\n'),patch.object(ATTESTATION.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=output)) as runner:
                self.assertEqual(invoke()['status'],'verified')
                command=runner.call_args.args[0]
                for flag in ('--deny-self-hosted-runners','--signer-digest','--source-digest','--custom-trusted-root','--cert-oidc-issuer'):
                    self.assertIn(flag,command)
                self.assertIn((policy['repository'],root_revision,policy['root_path']),reads)
                runner.return_value=SimpleNamespace(returncode=1,stdout=output)
                with self.assertRaises(ValueError):invoke()
                runner.return_value=SimpleNamespace(returncode=0,stdout=output)
                source[policy['root_path']]+=b' '
                with self.assertRaises(ValueError):invoke()


class InlineRootSignerTests(unittest.TestCase):
    def fixture(self):
        policy={'signer_mode':'inline-root','repository':'bijux/bijux-std','repository_id':1212849789,'owner_id':222414480,
            'root_path':'.github/workflows/release-foundation-image.yml','root_sha256':'b'*64,
            'signer_repository':'bijux/bijux-std','signer_repository_id':1212849789,'signer_owner_id':222414480,
            'signer_path':'.github/workflows/release-foundation-image.yml','signer_sha256':'b'*64,'signer_revision':'a'*40,
            'closure':{'nodes':[{'kind':'root','repository':'bijux/bijux-std','revision':'a'*40,
                'path':'.github/workflows/release-foundation-image.yml','sha256':'b'*64}],'edges':[]}}
        origin={'root_source':{'revision':'a'*40},'context_source':{'revision':'a'*40}}
        return policy,origin

    def test_inline_signer_is_exact_authenticated_root_without_duplicate_workflow_node(self):
        policy,origin=self.fixture()
        self.assertIs(ATTESTATION.accepted_signer_closure(policy,origin),policy['closure'])

    def test_inline_source_identity_context_hash_and_duplicate_signer_all_refuse(self):
        for key,value in [('signer_repository_id',1223469411),('signer_owner_id',1),
                          ('signer_revision','f'*40),('signer_sha256','f'*64),('root_sha256','f'*64)]:
            policy,origin=self.fixture();policy[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):ATTESTATION.accepted_signer_closure(policy,origin)
        policy,origin=self.fixture();origin['context_source']['revision']='f'*40
        with self.assertRaises(ValueError):ATTESTATION.accepted_signer_closure(policy,origin)
        policy,origin=self.fixture();node=copy.deepcopy(policy['closure']['nodes'][0]);node['kind']='workflow'
        policy['closure']['nodes'].append(node)
        with self.assertRaises(ValueError):ATTESTATION.accepted_signer_closure(policy,origin)

    def test_foreign_or_different_path_still_requires_exact_reusable_workflow(self):
        for key,value in [('signer_repository','other/owner'),('signer_path','.github/workflows/other.yml')]:
            policy,origin=self.fixture();policy[key]=value
            with self.assertRaises(ValueError):ATTESTATION.accepted_signer_closure(policy,origin)


class InlineCertificatePolicyTests(unittest.TestCase):
    fixture=VerifiedCertificatePolicyTests.fixture
    verify=VerifiedCertificatePolicyTests.verify
    def test_explicit_inline_manual_mode_uses_ref_URI_and_exact_source_digest(self):
        data,policy,digest=self.fixture()
        certificate=data['verification'][0]['verificationResult']['signature']['certificate']
        revision=certificate['sourceRepositoryDigest'];certificate['buildConfigDigest']=revision
        policy.update(signer_mode='inline-root',signer_repository=policy['repository'],
            signer_path=policy['root_path'],signer_revision=revision,context_source_revision=revision)
        uri='https://github.com/'+policy['repository']+'/'+policy['root_path']+'@refs/heads/main'
        certificate.update(buildSignerURI=uri,subjectAlternativeName=uri,buildSignerDigest=revision)
        self.assertEqual(self.verify(data,policy,digest)['status'],'verified')
        policy.pop('signer_mode')
        with self.assertRaises(ValueError):self.verify(data,policy,digest)
        policy['signer_mode']='inline-root';policy['context_source_revision']='f'*40
        with self.assertRaises(ValueError):self.verify(data,policy,digest)
