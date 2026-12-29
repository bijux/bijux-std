"""Exact native owners and latest physical attempts cannot be inferred from names."""
import copy
import importlib
import hashlib
import json
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
FAMILY=importlib.import_module('bijux_ci.reporting.family')


class NativePopulationTests(unittest.TestCase):
    def fixture(self):
        expected={'std / contracts':dict(timeout_seconds=1800,frontend=False),
                  'std / navigation':dict(timeout_seconds=180,frontend=True),
                  'std / report':dict(timeout_seconds=1200,frontend=False)}
        run=dict(id=12,run_attempt=2,workflow_id=55,check_suite_id=66,head_sha='b'*40,repository=dict(id=77))
        jobs=[];checks=[]
        for index,name in enumerate(expected,1):
            url='https://api.github.com/repos/owner/repository/check-runs/'+str(index)
            jobs.append(dict(id=index,run_id=12,run_attempt=2,head_sha='b'*40,name=name,check_run_url=url,
                status='completed',conclusion='success',created_at='2026-12-27T10:00:00Z',
                started_at='2026-12-27T10:00:01Z',completed_at='2026-12-27T10:00:10Z'))
            checks.append(dict(id=index,url=url,name=name,head_sha='b'*40,status='completed',conclusion='success',
                check_suite=dict(id=66),app=dict(id=15368,slug='github-actions')))
        native=dict(repository=dict(id=77,full_name='owner/repository'),run=run,
                    attempt={**run,'run_started_at':'2026-12-27T10:00:00Z'},
                    jobs=dict(total_count=3,jobs=jobs),checks=dict(total_count=3,check_runs=checks))
        return expected,native

    def test_owning_frontend_budget_is_explicit_and_other_profiles_stay_unchanged(self):
        target = 'std / navigation search-modality / chromium'
        old = FAMILY.native_owners(ROOT)
        current = FAMILY.native_owners(ROOT, include_github_policy=True)
        self.assertEqual(current[target]['timeout_seconds'], 600)
        self.assertEqual(old[target]['timeout_seconds'], 180)
        for name, row in old.items():
            expected = dict(row)
            if row['timeout_seconds'] == 180 or row['operation'] == 'plan':
                expected['timeout_seconds'] = 600
            with self.subTest(owner=name):
                self.assertEqual(current[name], expected)
        expected, native = self.fixture()
        expected['std / navigation']['timeout_seconds'] = current[target]['timeout_seconds']
        native['jobs']['jobs'][1]['completed_at'] = '2026-12-27T10:05:03Z'
        self.assertEqual(len(FAMILY.population(expected, native)), 3)
        native['jobs']['jobs'][1]['completed_at'] = '2026-12-27T10:10:00Z'
        self.assertEqual(len(FAMILY.population(expected, native)), 3)
        native['jobs']['jobs'][1]['completed_at'] = '2026-12-27T10:10:01Z'
        with self.assertRaises(ValueError):
            FAMILY.population(expected, native)

    def test_complete_success_and_explicit_pending_report_are_separate(self):
        expected,native=self.fixture();self.assertEqual(len(FAMILY.population(expected,native)),3)
        native['jobs']['jobs'][-1].update(status='in_progress',conclusion=None,completed_at=None)
        native['checks']['check_runs'][-1].update(status='in_progress',conclusion=None)
        result=FAMILY.population(expected,native,active_report='std / report')
        self.assertEqual(result[-1]['status'],'pending')
        with self.assertRaises(ValueError):FAMILY.population(expected,native)

    def test_missing_duplicate_wrong_app_suite_head_and_projected_retry_refuse(self):
        for mutation in ('missing','duplicate','app','suite','head','url','attempt','old-physical-time','total'):
            expected,native=self.fixture()
            if mutation=='missing':native['jobs']['jobs'].pop();native['jobs']['total_count']-=1
            elif mutation=='duplicate':native['jobs']['jobs'][1]=copy.deepcopy(native['jobs']['jobs'][0])
            elif mutation=='app':native['checks']['check_runs'][0]['app']['id']=1
            elif mutation=='suite':native['checks']['check_runs'][0]['check_suite']['id']=1
            elif mutation=='head':native['jobs']['jobs'][0]['head_sha']='c'*40
            elif mutation=='url':native['jobs']['jobs'][0]['check_run_url']='https://example.invalid/check-runs/1'
            elif mutation=='attempt':native['run']['run_attempt']+=1
            elif mutation=='old-physical-time':native['jobs']['jobs'][0]['started_at']='2026-12-26T10:00:00Z'
            else:native['checks']['total_count']+=1
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):FAMILY.population(expected,native)

    def test_conflicting_physical_check_urls_refuse_in_either_input_order(self):
        for conflict_first in (True, False):
            expected,native=self.fixture()
            conflict=copy.deepcopy(native['checks']['check_runs'][0])
            conflict.update(id=1000,name='historical check',check_suite=dict(id=999))
            checks=native['checks']['check_runs']
            native['checks']['check_runs']=([conflict]+checks if conflict_first else checks+[conflict])
            native['checks']['total_count']+=1
            with self.subTest(conflict_first=conflict_first),self.assertRaises(ValueError):
                FAMILY.population(expected,native)
        expected,native=self.fixture()
        historical=copy.deepcopy(native['checks']['check_runs'][0])
        historical.update(id=1000,name='historical check',check_suite=dict(id=999),
            url='https://api.github.com/repos/owner/repository/check-runs/1000')
        native['checks']['check_runs'].append(historical);native['checks']['total_count']+=1
        self.assertEqual(len(FAMILY.population(expected,native)),len(expected))

    def test_failed_cancelled_skipped_and_hard_limit_exhaustion_refuse(self):
        for result in ('failure','cancelled','skipped','timed_out'):
            expected,native=self.fixture();native['jobs']['jobs'][0]['conclusion']=result
            native['checks']['check_runs'][0]['conclusion']=result
            with self.subTest(result=result),self.assertRaises(ValueError):FAMILY.population(expected,native)
        expected,native=self.fixture();native['jobs']['jobs'][1]['completed_at']='2026-12-27T10:03:01Z'
        with self.assertRaises(ValueError):FAMILY.population(expected,native)


    def test_report_pending_is_not_final_and_replayed_or_changed_families_refuse(self):
        expected,native=self.fixture()
        row=dict(native['jobs']['jobs'][0]);row.update(id=4,name='std / contract discovery',check_run_url='https://api.github.com/repos/owner/repository/check-runs/4')
        check=dict(native['checks']['check_runs'][0]);check.update(id=4,name=row['name'],url=row['check_run_url'])
        expected[row['name']]=dict(timeout_seconds=1800,frontend=False)
        native['jobs']['jobs'].append(row);native['jobs']['total_count']+=1
        native['checks']['check_runs'].append(check);native['checks']['total_count']+=1
        coverage=importlib.import_module('bijux_ci.contracts.coverage')
        universe=['fixture.Cases.test_'+str(index) for index in range(24)]
        discovery=coverage.discovery_record(universe,'a'*40);partitions=[]
        for index in range(6):
            ids=[name for name in universe if coverage.assigned_partition(name)==index]
            partitions.append(dict(schema_version=1,status='passed',source_head='a'*40,partition_index=index,partition_count=6,
                layout_sha256=discovery['layout_sha256'],universe_ids=universe,universe_sha256=discovery['universe_sha256'],
                expected_ids=ids,executed_ids=ids,case_results=[dict(id=name,status='passed',duration_ns=1) for name in ids],
                **{key:[] for key in ('failures','errors','skips','expected_failures','unexpected_successes','discovery_errors')}))
        frontend=dict(status='passed',source_identity=dict(head='a'*40),executed_cases=1,expected_case_ids=[['navigation','case']],executed_case_ids=[['navigation','case']])
        native['jobs']['jobs'][2].update(status='in_progress',conclusion=None,completed_at=None)
        native['checks']['check_runs'][2].update(status='in_progress',conclusion=None)
        value=FAMILY.report(expected,native,source='a'*40,discovery=discovery,repeated_discovery=discovery,partitions=partitions,frontend=frontend)
        self.assertEqual(value['report_completion'],'pending');self.assertFalse(value['publication_authorization'])
        body=json.dumps(value).encode()
        origin=dict(status='verified',subject_sha256=hashlib.sha256(body).hexdigest(),closure=dict(status='verified'),
                    execution=dict(run_id=12,attempt=2,native_head_sha='b'*40),context_source=dict(revision='a'*40))
        with self.assertRaises(ValueError):FAMILY.completed(body,expected,native,verified_origin=origin)
        native['jobs']['jobs'][2].update(status='completed',conclusion='success',completed_at='2026-12-27T10:00:10Z')
        native['checks']['check_runs'][2].update(status='completed',conclusion='success')
        value.update(producer='trusted-native-collector',role='standards',report_completion='verified-success',signer_completion='pending',
                     signer=dict(owner='std / origin / execution origin',job_id=5),context_source_revision='b'*40,tested_source_repository='bijux/bijux-std')
        origin['context_source']['revision']='b'*40
        origin['tested_source']=dict(repository='bijux/bijux-std',revision='a'*40,relationship='accepted-executed-root-checkout-contract')
        body=json.dumps(value).encode();origin['subject_sha256']=hashlib.sha256(body).hexdigest()
        signer=dict(native['jobs']['jobs'][0]);signer.update(id=5,name=value['signer']['owner'],check_run_url='https://api.github.com/repos/owner/repository/check-runs/5')
        native['jobs']['jobs'].append(signer);native['jobs']['total_count']+=1
        check=dict(native['checks']['check_runs'][0]);check.update(id=5,name=signer['name'],url=signer['check_run_url'])
        native['checks']['check_runs'].append(check);native['checks']['total_count']+=1
        origin['signer']=dict(job_id=5,check_run_url=signer['check_run_url'])
        self.assertEqual(FAMILY.completed(body,expected,native,verified_origin=origin)['report_completion'],'verified-success')
        for mutation in ('bytes','attempt','test-source','closure','physical-owner'):
            changed=copy.deepcopy(origin);payload=body;observed=copy.deepcopy(native)
            if mutation=='bytes':payload+=b' '
            elif mutation=='attempt':changed['execution']['attempt']+=1
            elif mutation=='test-source':changed['context_source']['revision']='c'*40
            elif mutation=='closure':changed['closure']['status']='unavailable'
            else:observed['jobs']['jobs'][0]['id']=42
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):FAMILY.completed(payload,expected,observed,verified_origin=changed)
