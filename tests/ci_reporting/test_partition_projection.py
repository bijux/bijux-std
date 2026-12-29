"""One declared fan-out reaches both collectors without promoting control assertions."""
from __future__ import annotations
import copy
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from . import test_trusted_collector as SUPPORT
FakeAPI, ROOT, TRUSTED, zipped = SUPPORT.FakeAPI, SUPPORT.ROOT, SUPPORT.TRUSTED, SUPPORT.zipped
from bijux_ci.contracts import coverage, partitioning
from bijux_ci.reporting.family import report
import collect_units as COLLECT
import compose as COMPOSE
import pack_frontend as PACK


def contents(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name:json.loads(archive.read(name)) for name in archive.namelist()}


PARTITION_MODULE=partitioning.__file__


@contextmanager
def declared_layout(count):
    directory=ROOT/'artifacts/ci-reporting/partition-layouts';directory.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as value:
        fixture=Path(value);layout=json.loads(Path(PARTITION_MODULE).with_name('layout.json').read_text())
        layout['partition_count']=count
        layout['assignments']={name:[row[0]%count,row[1]] for name,row in layout['assignments'].items()}
        (fixture/'layout.json').write_text(json.dumps(layout))
        with patch.object(partitioning,'__file__',str(fixture/'partitioning.py')):
            yield


class PartitionProjectionTests(unittest.TestCase):
    def fixture(self,count,*,controls='passed',verification='producer-asserted-unverified',compact=False,universe=None):
        with patch.object(partitioning,'__file__',PARTITION_MODULE):
            native,artifacts,config=SUPPORT.TrustedCollectorTests().fixture()
        original=contents(artifacts['native-producer-report-12-1'])['inputs.json']
        expected={name:copy.deepcopy(row) for name,row in config['owners'].items() if not name.startswith('std / contracts')}
        contract=config['owners']['std / contracts']
        for index in range(count):expected['std / contracts'+(' / partition '+str(index+1) if index else '')]=copy.deepcopy(contract)
        native['jobs']['jobs']=[row for row in native['jobs']['jobs'] if not row['name'].startswith('std / contracts')]
        native['checks']['check_runs']=[row for row in native['checks']['check_runs'] if not row['name'].startswith('std / contracts')]
        for index,name in enumerate((n for n in expected if n.startswith('std / contracts')),2000):
            job=copy.deepcopy(native['jobs']['jobs'][0]);check=copy.deepcopy(native['checks']['check_runs'][0])
            url='https://api.github.com/repos/owner/repository/check-runs/'+str(index)
            job.update(id=index,name=name,check_run_url=url);check.update(id=index,name=name,url=url)
            native['jobs']['jobs'].append(job);native['checks']['check_runs'].append(check)
        native['jobs']['total_count']=len(native['jobs']['jobs']);native['checks']['total_count']=len(native['checks']['check_runs'])
        universe=original['discovery']['universe_ids'] if universe is None else universe
        discovery=coverage.discovery_record(universe,'a'*40,compact=compact)
        partitions=[];layout=coverage.layout_snapshot()
        for index in range(count):
            ids=[name for name in universe if coverage.assigned_partition(name,count,layout=layout)==index]
            row=copy.deepcopy(original['partitions'][0]);row.update(partition_index=index,partition_count=count,
                layout_sha256=discovery['layout_sha256'],universe_ids=universe,
                universe_sha256=discovery['universe_sha256'],expected_ids=ids,executed_ids=ids,
                case_results=[dict(id=name,status='passed',duration_ns=1) for name in ids])
            if compact:row.update(schema_version=2,universe_count=len(universe));row.pop('universe_ids')
            partitions.append(row)
        frontend=copy.deepcopy(original['frontend']);frontend['owned_controls']={'status':controls,'_verification':verification}
        values={'contract-discovery-12-1':{'discovery.json':discovery},
                **{'contracts-12-1-'+str(index):{'unit-results.json':value} for index,value in enumerate(partitions)},
                'frontend-coverage-12-1':{'frontend-coverage.json':frontend,'frontend-inputs.json':original['frontend_inputs']}}
        artifacts={name:zipped(files) for name,files in values.items()};physical=[]
        owners=['std / contract discovery']+['std / contracts'+(' / partition '+str(index+1) if index else '') for index in range(count)]+['std / navigation']
        for identity,((name,files),owner) in enumerate(zip(values.items(),owners),1):
            job=next(row for row in native['jobs']['jobs'] if row['name']==owner);member=next(iter(files));body=json.dumps(files[member]).encode()
            physical.append(dict(owner=owner,job_id=job['id'],check_run_url=job['check_run_url'],artifact_id=identity,
                archive_sha256=hashlib.sha256(artifacts[name]).hexdigest(),member=member,member_sha256=hashlib.sha256(body).hexdigest()))
        plain=TRUSTED.without_signer(copy.deepcopy(native),'std / origin / execution origin')
        next(row for row in plain['jobs']['jobs'] if row['name']=='std / report').update(status='in_progress',conclusion=None,completed_at=None)
        next(row for row in plain['checks']['check_runs'] if row['name']=='std / report').update(status='in_progress',conclusion=None)
        candidate=report(expected,plain,source='a'*40,discovery=discovery,repeated_discovery=discovery,partitions=partitions,frontend=frontend)
        candidate['artifacts']=physical
        inputs=dict(discovery=discovery,repeated_discovery=discovery,partitions=partitions,frontend=frontend,frontend_inputs=original['frontend_inputs'])
        artifacts['native-producer-report-12-1']=zipped({'family.json':candidate,'inputs.json':inputs,'discovery.json':discovery})
        return native,artifacts,{**config,'owners':expected},plain,discovery

    def collect(self,fixture):
        native,artifacts,config,plain,discovery=fixture
        directory=ROOT/'artifacts/ci-reporting/partition-projections';directory.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as value:
            root=Path(value);api=FakeAPI(plain,artifacts)
            def repeated(command,**kwargs):
                Path(command[-1]).write_text(json.dumps(discovery))
            environment=dict(GITHUB_REPOSITORY='owner/repository',GH_TOKEN='read-example',GITHUB_RUN_ID='12',
                             GITHUB_RUN_ATTEMPT='1',GITHUB_REPOSITORY_ID='77')
            previous=Path.cwd()
            try:
                os.chdir(root)
                with patch.dict(os.environ,environment),patch.object(COLLECT,'NativeAPI',return_value=api), \
                     patch.object(COLLECT,'source_head',return_value='a'*40), \
                     patch.object(COLLECT,'native_owners',return_value=config['owners']), \
                     patch.object(COLLECT.subprocess,'run',side_effect=repeated):
                    COLLECT.main([])
                return json.loads((root/'artifacts/ci/report/family.json').read_text())
            finally:os.chdir(previous)

    def test_declared_five_and_seven_reach_both_collectors_and_missing_shard_refuses(self):
        for count in (5,7):
            with self.subTest(count=count),declared_layout(count):
                fixture=self.fixture(count)
                native,artifacts,config,_,_=fixture
                trusted=TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)
                candidate=self.collect(fixture)
                self.assertEqual(trusted['unit_coverage']['partition_count'],count)
                self.assertEqual(candidate['unit_coverage']['partition_count'],count)
                artifacts.pop('contracts-12-1-'+str(count-1))
                with self.assertRaises(ValueError):TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)
                with self.assertRaises(ValueError):self.collect(fixture)

    def test_compact_partitions_reach_both_independent_collectors(self):
        for count in (5,7):
            with self.subTest(count=count),declared_layout(count):
                fixture=self.fixture(count,compact=True);native,artifacts,config,_,_=fixture
                trusted=TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)
                candidate=self.collect(fixture)
                self.assertEqual(trusted['unit_coverage']['executed_cases'],24)
                self.assertEqual(candidate['unit_coverage']['executed_cases'],24)

    def test_large_compact_population_reaches_both_collectors_without_legacy_budget(self):
        universe=['fixture.Cases.test_'+str(index)+'_'+'population'*9 for index in range(2800)]
        with self.assertRaisesRegex(ValueError,'transport budget'):
            coverage.discovery_record(universe,'a'*40)
        fixture=self.fixture(6,compact=True,universe=universe)
        native,artifacts,config,_,_=fixture
        trusted=TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)
        candidate=self.collect(fixture)
        for result in (trusted,candidate):
            self.assertEqual(result['unit_coverage']['executed_cases'],len(universe))
            self.assertEqual(result['unit_coverage']['universe_ids'],universe)
        artifacts.pop('contracts-12-1-5')
        with self.assertRaises(ValueError):
            TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)

    def test_control_only_changes_remain_explicit_unverified_in_both_collectors(self):
        with declared_layout(6):
            for outcome in ('passed','failed'):
                fixture=self.fixture(6,controls=outcome);native,artifacts,config,_,_=fixture
                trusted=TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)
                candidate=self.collect(fixture)
                for result in (trusted,candidate):
                    controls=result['frontend_coverage']['owned_controls']
                    self.assertEqual(controls,{'status':outcome,'_verification':'producer-asserted-unverified'})
                    self.assertEqual(result['frontend_coverage']['executed_cases'],1)

    def test_verified_control_claim_is_refused_by_both_collectors(self):
        with declared_layout(6):
            fixture=self.fixture(6,verification='independently-verified');native,artifacts,config,_,_=fixture
            with self.assertRaises(ValueError):TRUSTED.standard(FakeAPI(native,artifacts),native,config,'a'*40)
            with self.assertRaises(ValueError):self.collect(fixture)

    def test_composer_projects_one_count_and_preserves_current_six_bytes(self):
        baseline=(ROOT/'shared/bijux-gh/ci/standards.yml').read_bytes()
        for count in (5,6,7):
            with self.subTest(count=count),declared_layout(count),patch.object(partitioning,'configured_partitions',wraps=partitioning.configured_partitions) as selected:
                workflow=COMPOSE.compose()
                self.assertEqual(selected.call_count,1)
                rows=workflow['jobs']['checks']['strategy']['matrix']['include']
                self.assertEqual([r['partition'] for r in rows if r['check']=='contracts'],list(range(count)))
                run=next(s['run'] for s in workflow['jobs']['checks']['steps'] if s.get('name')=='Run exact owned standards or complete contract partition')
                self.assertIn('CONTRACT_UNIT_PARTITION_COUNT='+str(count),run)
                if count==6:self.assertEqual((json.dumps(workflow,indent=2)+'\n').encode(),baseline)

    def test_only_owning_policy_family_selects_compact_contract_transport(self):
        for owning in (False,True):
            with self.subTest(owning=owning):
                workflow=COMPOSE.compose(include_github_policy=owning)
                checks=next(step for step in workflow['jobs']['checks']['steps']
                            if step.get('name')=='Run exact owned standards or complete contract partition')
                discovery=next(step for step in workflow['jobs']['contract-discovery']['steps']
                               if step.get('name')=='Discover complete candidate cases without running them')
                self.assertEqual(checks['env'].get('CONTRACT_UNIT_COMPACT'), '1' if owning else None)
                self.assertEqual("'discover','--compact','--output'" in discovery['run'],owning)
                self.assertEqual(len(workflow['jobs']['checks']['strategy']['matrix']['include']),7)

    def test_packer_marks_controls_without_overwriting_a_claimed_verification(self):
        directory=ROOT/'artifacts/ci-reporting/control-classification';directory.mkdir(parents=True,exist_ok=True)
        for reserved in (False,True):
            with self.subTest(reserved=reserved),tempfile.TemporaryDirectory(dir=directory) as value:
                root=Path(value);source={'head':'a'*40}
                navigation={'status':'passed','source_identity':source,'probe':{'status':'failed'}}
                if reserved:navigation['_verification']='independently-verified'
                def load(path):
                    if path.name=='browser_partitions.json':return {'groups':{'group':[{'suite':'suite'}]}}
                    return navigation
                with patch.object(PACK,'ROOT',root),patch.object(PACK,'load',side_effect=load), \
                     patch.object(PACK,'inventory_paths',return_value={'suite':root/'suite','persisted-reader-history':root/'persisted'}), \
                     patch.object(PACK,'load_inventory',return_value={}),patch.object(PACK,'collect_shards',return_value=([],{})), \
                     patch.object(PACK,'aggregate',return_value={'source_identity':source,'status':'passed'}):
                    if reserved:
                        with self.assertRaises(ValueError):PACK.main()
                    else:
                        PACK.main();result=json.loads((root/'artifacts/ci/frontend-coverage.json').read_text())
                        self.assertEqual(result['owned_controls']['_verification'],'producer-asserted-unverified')
                        self.assertEqual(result['owned_controls']['probe'],{'status':'failed'})
