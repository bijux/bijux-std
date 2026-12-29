"""Synthetic data controls for a signer that never loads candidate executable code."""
import base64
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'shared/bijux-ci'),str(ROOT/'shared/bijux-gh/ci'),str(ROOT/'shared/bijux-gh/policy')]
import trusted_collector as TRUSTED
import render_signing as RENDER
from bijux_ci.contracts import coverage
from bijux_ci.reporting.browser import verify_inputs
from bijux_ci.reporting.family import native_owners,report
from native import NativeAPI


def zipped(files):
    result=io.BytesIO()
    with zipfile.ZipFile(result,'w') as archive:
        for name,row in files.items():archive.writestr(name,json.dumps(row))
    return result.getvalue()


class FakeAPI(NativeAPI):
    def __init__(self,native,artifacts,*,historical_artifacts=0):
        super().__init__('owner/repository','read-example');self.native=native;self.artifacts=artifacts;self.snapshots=0;self.historical_artifacts=historical_artifacts
    def snapshot(self,run_id):
        for _ in range(4+(len(self.native['jobs']['jobs'])+99)//100+(len(self.native['checks']['check_runs'])+99)//100):self.reserve()
        self.snapshots+=1;return copy.deepcopy(self.native)
    def pages(self,path,collection):
        rows=[dict(id=index,name=name) for index,name in enumerate(self.artifacts,1)]+[dict(id=1000+index,name='historical-'+str(index)) for index in range(self.historical_artifacts)]
        for _ in range((len(rows)+99)//100):self.reserve()
        return {'artifacts':rows}
    def artifact(self,identity,*,run,name,observed_metadata=None):
        if observed_metadata is not None:assert observed_metadata['id']==identity and observed_metadata['name']==name
        for _ in range(3 if observed_metadata is None else 2):self.reserve()
        return dict(id=identity),self.artifacts[name]


class TrustedCollectorTests(unittest.TestCase):
    def fixture(self,*,include_github_policy=False):
        expected=native_owners(ROOT,include_github_policy=include_github_policy);jobs=[];checks=[]
        for index,name in enumerate([*expected,'std / origin / execution origin'],1):
            pending=name=='std / origin / execution origin';url='https://api.github.com/repos/owner/repository/check-runs/'+str(index)
            jobs.append(dict(id=index,name=name,run_id=12,run_attempt=1,head_sha='b'*40,check_run_url=url,
                status='in_progress' if pending else 'completed',conclusion=None if pending else 'success',
                created_at='2026-12-27T10:00:00Z',started_at='2026-12-27T10:00:01Z',completed_at=None if pending else '2026-12-27T10:00:10Z'))
            checks.append(dict(id=index,url=url,name=name,head_sha='b'*40,status=jobs[-1]['status'],conclusion=jobs[-1]['conclusion'],check_suite=dict(id=66),app=dict(id=15368,slug='github-actions')))
        run=dict(id=12,run_attempt=1,workflow_id=55,check_suite_id=66,head_sha='b'*40,repository=dict(id=77))
        native=dict(repository=dict(id=77,full_name='owner/repository'),run=run,attempt={**run,'run_started_at':'2026-12-27T10:00:00Z'},jobs=dict(total_count=len(jobs),jobs=jobs),checks=dict(total_count=len(checks),check_runs=checks))
        universe=['fixture.Cases.test_'+str(index) for index in range(24)];discovery=coverage.discovery_record(universe,'a'*40);partitions=[]
        for index in range(6):
            ids=[name for name in universe if coverage.assigned_partition(name)==index]
            partitions.append(dict(schema_version=1,status='passed',source_head='a'*40,partition_index=index,partition_count=6,
                layout_sha256=discovery['layout_sha256'],universe_ids=universe,universe_sha256=discovery['universe_sha256'],expected_ids=ids,executed_ids=ids,
                case_results=[dict(id=name,status='passed',duration_ns=1) for name in ids],**{key:[] for key in ('failures','errors','skips','expected_failures','unexpected_successes','discovery_errors')}))
        cases=[dict(id='one',project='desktop',title='first')];projects=[dict(name='desktop',engine='chromium',count=1)]
        junit=b'<testsuites tests="1" failures="0" errors="0" skipped="0"><testsuite hostname="desktop" tests="1"><testcase name="first"/></testsuite></testsuites>'
        inventory=dict(qualification_scope='navigation',fixture_identity='fixture',canonical_projects=projects,cases=cases)
        shard={key:copy.deepcopy(inventory[key]) for key in ('qualification_scope','fixture_identity','canonical_projects')}
        shard.update(status='passed',qualification_kind='assigned_engine_shard',assigned_project_names=['desktop'],expected_cases=cases,projects=dict(desktop=dict(expected=1,executed=1,passed=1,failed=0,skipped=0)),
            results=[dict(case_id='one',project='desktop',status='passed',retry=0,errors=[],annotations=[dict(type='browser-version',description='qualified')])],junit=dict(path='owned.xml',sha256=hashlib.sha256(junit).hexdigest()))
        frontend_inputs=dict(source_identity=dict(head='a'*40),inventories=[inventory],reports=[shard],junit={'owned.xml':base64.b64encode(junit).decode()})
        frontend={**verify_inputs(frontend_inputs),'owned_controls':dict(status='passed',_verification='producer-asserted-unverified')}
        values={'contract-discovery-12-1':{'discovery.json':discovery},**{'contracts-12-1-'+str(index):{'unit-results.json':value} for index,value in enumerate(partitions)},
                'frontend-coverage-12-1':{'frontend-coverage.json':frontend,'frontend-inputs.json':frontend_inputs}}
        artifacts={name:zipped(files) for name,files in values.items()};physical=[]
        owners=['std / contract discovery']+['std / contracts'+(' / partition '+str(index+1) if index else '') for index in range(6)]+['std / navigation']
        for identity,((name,files),owner) in enumerate(zip(values.items(),owners),1):
            job=next(row for row in jobs if row['name']==owner);member=next(iter(files));body=json.dumps(files[member]).encode()
            physical.append(dict(owner=owner,job_id=job['id'],check_run_url=job['check_run_url'],artifact_id=identity,
                archive_sha256=hashlib.sha256(artifacts[name]).hexdigest(),member=member,member_sha256=hashlib.sha256(body).hexdigest()))
        candidate_native=TRUSTED.without_signer(copy.deepcopy(native),'std / origin / execution origin')
        report_job=next(row for row in candidate_native['jobs']['jobs'] if row['name']=='std / report');report_job.update(status='in_progress',conclusion=None,completed_at=None)
        next(row for row in candidate_native['checks']['check_runs'] if row['name']=='std / report').update(status='in_progress',conclusion=None)
        candidate=report(expected,candidate_native,source='a'*40,discovery=discovery,repeated_discovery=discovery,partitions=partitions,frontend=frontend);candidate['artifacts']=physical
        inputs=dict(discovery=discovery,repeated_discovery=discovery,partitions=partitions,frontend=frontend,frontend_inputs=frontend_inputs)
        artifacts['native-producer-report-12-1']=zipped({'family.json':candidate,'inputs.json':inputs,'discovery.json':discovery})
        return native,artifacts,dict(owners=expected,runtime_contract=dict(supply_lock_sha256='c'*64))

    def standards_only_fixture(self):
        native,artifacts,config=self.fixture(include_github_policy=True)
        expected={name:row for name,row in config['owners'].items() if not row['frontend']}
        keep=set(expected)|{'std / origin / execution origin'}
        native['jobs']['jobs']=[row for row in native['jobs']['jobs'] if row['name'] in keep]
        native['checks']['check_runs']=[row for row in native['checks']['check_runs'] if row['name'] in keep]
        native['jobs']['total_count']=len(native['jobs']['jobs'])
        native['checks']['total_count']=len(native['checks']['check_runs'])
        with zipfile.ZipFile(io.BytesIO(artifacts['native-producer-report-12-1'])) as archive:
            files={name:json.loads(archive.read(name)) for name in archive.namelist()}
        inputs=files['inputs.json']
        plain=TRUSTED.without_signer(copy.deepcopy(native),'std / origin / execution origin')
        next(row for row in plain['jobs']['jobs'] if row['name']=='std / report').update(status='in_progress',conclusion=None,completed_at=None)
        next(row for row in plain['checks']['check_runs'] if row['name']=='std / report').update(status='in_progress',conclusion=None)
        candidate=report(expected,plain,source='a'*40,discovery=inputs['discovery'],
                         repeated_discovery=inputs['repeated_discovery'],partitions=inputs['partitions'],frontend=None)
        candidate['artifacts']=[row for row in files['family.json']['artifacts'] if row['owner']!='std / navigation']
        reduced={key:inputs[key] for key in ('discovery','partitions','repeated_discovery')}
        artifacts.pop('frontend-coverage-12-1')
        artifacts['native-producer-report-12-1']=zipped({'family.json':candidate,'inputs.json':reduced,'discovery.json':inputs['repeated_discovery']})
        return native,artifacts,{**config,'standards_only_enabled':True}

    def test_standards_only_signer_verifies_complete_units_without_claiming_frontend(self):
        native,artifacts,config=self.standards_only_fixture()
        value=TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)
        self.assertEqual(value['frontend_coverage'],{'status':'not-owned'})
        self.assertEqual(value['unit_coverage']['executed_cases'],24)
        self.assertFalse(value['publication_authorization'])
        self.assertFalse(any(row['owner']=='std / navigation' for row in value['native_owners']))

    def test_compatible_signer_still_requires_existing_frontend_evidence(self):
        native,artifacts,config=self.fixture(include_github_policy=True)
        config['standards_only_enabled']=True
        value=TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)
        self.assertEqual(value['frontend_coverage']['executed_cases'],1)
        artifacts.pop('frontend-coverage-12-1')
        with self.assertRaises(ValueError):
            TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)

    def test_standards_only_requires_accepted_profile_and_complete_owners(self):
        native,artifacts,config=self.standards_only_fixture()
        with self.assertRaises(ValueError):
            TRUSTED.standard(FakeAPI(native,artifacts),native,{**config,'standards_only_enabled':False},'a'*40)
        missing=copy.deepcopy(native)
        missing['jobs']['jobs']=[row for row in missing['jobs']['jobs'] if row['name']!='std / standard']
        missing['jobs']['total_count']=len(missing['jobs']['jobs'])
        with self.assertRaises(ValueError):
            TRUSTED.standard(FakeAPI(missing,artifacts),missing,config,'a'*40)
        with zipfile.ZipFile(io.BytesIO(artifacts['native-producer-report-12-1'])) as archive:
            files={name:json.loads(archive.read(name)) for name in archive.namelist()}
        files['family.json']['frontend_coverage']={'status':'passed'}
        artifacts['native-producer-report-12-1']=zipped(files)
        with self.assertRaises(ValueError):
            TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)

    def test_original_physical_inputs_and_complete_85_job_frame_fit_one_budget(self):
        native,artifacts,config=self.fixture();api=FakeAPI(native,artifacts)
        value=TRUSTED.standard(api,api.snapshot(12),config,'a'*40)
        self.assertEqual(value['report_completion'],'verified-success');self.assertEqual(value['signer_completion'],'pending')
        self.assertEqual(len(value['native_owners']),84);self.assertEqual(value['unit_coverage']['executed_cases'],24)
        self.assertEqual(value['frontend_coverage']['executed_cases'],1);self.assertEqual(api.requests,31)
        self.assertFalse(value['publication_authorization'])

    def test_owning_policy_is_authenticated_without_borrowing_legacy_family_success(self):
        native,artifacts,config=self.fixture(include_github_policy=True)
        value=TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)
        self.assertEqual(len(value['native_owners']),85)
        self.assertIn('policy / github',{row['owner'] for row in value['native_owners']})
        for outcome in ['failure','cancelled','skipped',None,'missing']:
            changed=copy.deepcopy(native)
            if outcome=='missing':
                changed['jobs']['jobs']=[row for row in changed['jobs']['jobs'] if row['name']!='policy / github']
                changed['jobs']['total_count']-=1
            else:
                for row in changed['jobs']['jobs']:
                    if row['name']=='policy / github':row['conclusion']=outcome
                for row in changed['checks']['check_runs']:
                    if row['name']=='policy / github':row['conclusion']=outcome
            with self.subTest(outcome=outcome),self.assertRaises(ValueError):
                TRUSTED.standard(FakeAPI(changed,artifacts),changed,config,'a'*40)
        old_native,old_artifacts,_=self.fixture()
        with self.assertRaises(ValueError):
            TRUSTED.standard(FakeAPI(old_native,old_artifacts),old_native,config,'a'*40)

    def test_owned_signer_embeds_the_stronger_closed_namespace_and_owner_population(self):
        legacy=json.loads(RENDER.source_inputs()['accepted-contract.json'])
        owned=json.loads(RENDER.source_inputs(include_github_policy=True)['accepted-contract.json'])
        self.assertEqual((legacy['schema_version'],len(legacy['owners'])),(1,84))
        self.assertEqual((owned['schema_version'],len(owned['owners'])),(2,85))
        self.assertEqual(owned['family_profile'],'standards-with-github-policy')
        self.assertIs(owned['standards_only_enabled'],True)
        self.assertEqual(set(owned['admissions']),{'bijux/bijux-std'})
        self.assertIn('policy / github',owned['owners'])

    def test_complete_historical_check_and_artifact_pages_fit_the_same_family_budget(self):
        native,artifacts,config=self.fixture()
        historical=copy.deepcopy(native['checks']['check_runs'])
        for row in historical:
            row['id']+=1000;row['url']=row['url'].rsplit('/',1)[0]+'/'+str(row['id'])
        native['checks']['check_runs'].extend(historical);native['checks']['total_count']+=len(historical)
        api=FakeAPI(native,artifacts,historical_artifacts=100)
        value=TRUSTED.standard(api,api.snapshot(12),config,'a'*40)
        self.assertEqual(value['report_completion'],'verified-success')
        self.assertEqual(api.requests,34);self.assertEqual(api.request_limit,40)
        self.assertEqual(len(value['native_owners']),84)

    def test_missing_signer_missing_original_receipt_and_changed_report_inputs_refuse(self):
        for mutation in ('signer','receipt','unit-case','frontend-junit','candidate-body'):
            native,artifacts,config=self.fixture()
            if mutation=='signer':native['jobs']['jobs'].pop();native['jobs']['total_count']-=1
            elif mutation=='receipt':artifacts.pop('contracts-12-1-0')
            elif mutation=='unit-case':
                with zipfile.ZipFile(io.BytesIO(artifacts['contracts-12-1-0'])) as archive:value=json.loads(archive.read('unit-results.json'))
                value['executed_ids']=[];artifacts['contracts-12-1-0']=zipped({'unit-results.json':value})
            elif mutation=='frontend-junit':
                with zipfile.ZipFile(io.BytesIO(artifacts['frontend-coverage-12-1'])) as archive:files={name:json.loads(archive.read(name)) for name in archive.namelist()}
                files['frontend-inputs.json']['junit']['owned.xml']=base64.b64encode(b'forged').decode();artifacts['frontend-coverage-12-1']=zipped(files)
            else:
                with zipfile.ZipFile(io.BytesIO(artifacts['native-producer-report-12-1'])) as archive:files={name:json.loads(archive.read(name)) for name in archive.namelist()}
                files['family.json']['native_attempt']=2;artifacts['native-producer-report-12-1']=zipped(files)
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)

    def test_rendered_reusable_extracts_identical_reviewed_source_without_checkout(self):
        workflow=json.loads(RENDER.render());job=workflow['jobs']['origin']
        self.assertEqual(job['permissions']['id-token'],'write');self.assertEqual(job['permissions']['attestations'],'write')
        self.assertFalse(any(row.get('uses','').startswith('actions/checkout@') for row in job['steps']))
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            directory=Path(directory)
            for row in job['steps']:
                if row['name']=='Independently collect bounded complete native evidence':break
                self.assertLessEqual(len(row['run']),18000)
                subprocess.run(['bash','-euo','pipefail','-c',row['run']],cwd=directory,check=True)
            source=directory/'artifacts/native-origin/source'
            for name,body in RENDER.source_inputs().items():self.assertEqual((source/name).read_bytes(),body)
            result=subprocess.run([sys.executable,'-B','-c','import trusted_collector;assert trusted_collector.CONFIG["schema_version"]==1'],cwd=source,text=True,capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)


    def test_review_role_requires_actual_attachment_and_final_fresh_head(self):
        native,_,config=self.fixture()
        jobs=[copy.deepcopy(native['jobs']['jobs'][0]),copy.deepcopy(native['jobs']['jobs'][-1])]
        jobs[0]['name']='policy / pr approval';jobs[1]['name']='policy / origin / execution origin'
        checks=[copy.deepcopy(native['checks']['check_runs'][0]),copy.deepcopy(native['checks']['check_runs'][-1])]
        for check,job in zip(checks,jobs):check['name']=job['name']
        native['jobs']=dict(total_count=2,jobs=jobs);native['checks']=dict(total_count=2,check_runs=checks)
        pr=dict(number=1,state='open',draft=False,user=dict(id=222414480,login='bijux',type='User'),labels=[],
            head=dict(sha='b'*40,ref='candidate',repo=dict(id=77)),base=dict(sha='a'*40,ref='main',repo=dict(id=77)))
        decision=dict(head_sha='b'*40,pull_request=TRUSTED.reviews.pull_projection(pr))
        with patch.object(TRUSTED.reviews,'observe',return_value=decision),patch.object(TRUSTED.reviews.API,'rest',return_value=pr):
            value=TRUSTED.review(FakeAPI(native,{}),native,config,dict(pull_request=pr),'c'*40)
            self.assertEqual(value['role'],'review-decision');self.assertEqual(value['native_head_sha'],'b'*40)
            self.assertEqual(value['context_source'],'c'*40)
            changed=copy.deepcopy(pr);changed['head']['sha']='d'*40
            with self.assertRaises(ValueError):TRUSTED.review(FakeAPI(native,{}),native,config,dict(pull_request=changed),'c'*40)
        changed=copy.deepcopy(pr);changed['labels']=[dict(name='changed')]
        with patch.object(TRUSTED.reviews,'observe',return_value=decision),patch.object(TRUSTED.reviews.API,'rest',return_value=changed):
            with self.assertRaises(ValueError):TRUSTED.review(FakeAPI(native,{}),native,config,dict(pull_request=pr),'c'*40)

    def test_root_signing_projection_pins_source_and_limits_permission_to_reusable(self):
        import compose
        workflow=compose.compose(repository='bijux/bijux-iac-qualification',repository_id=1513781654,source_revision='a'*40,
                                 signer_repository='bijux/bijux-std-qualification',signer_revision='a'*40)
        self.assertEqual(len(compose.physical_owners(workflow)),85)
        self.assertTrue(workflow['jobs']['origin']['uses'].endswith('@'+'a'*40))
        for name,job in workflow['jobs'].items():
            self.assertEqual(job['permissions'].get('id-token'), 'write' if name=='origin' else None)
            self.assertEqual(job['permissions'].get('attestations'),'write' if name=='origin' else None)
        with self.assertRaises(ValueError):compose.compose(signer_repository='bijux/bijux-std-qualification',signer_revision='main')
