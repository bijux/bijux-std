"""Independent inventory and physical JUnit evidence must agree case for case."""
import copy
import hashlib
import json
import runpy
import tempfile
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
from bijux_ci.reporting.browser import aggregate

class BrowserCoverageTests(unittest.TestCase):
    def fixture(self):
        projects=[dict(name='desktop',count=2,engine='chromium')]
        cases=[dict(id='one',project='desktop',title='first'),dict(id='two',project='desktop',title='second')]
        inventory=dict(qualification_scope='navigation',source_identity=dict(head='a'*40),fixture_identity='fixture',canonical_projects=projects,cases=cases)
        junit=b'<testsuites tests="2" failures="0" errors="0" skipped="0"><testsuite hostname="desktop" tests="2"><testcase name="first"/><testcase name="second"/></testsuite></testsuites>'
        report={key:copy.deepcopy(inventory[key]) for key in ('qualification_scope','source_identity','fixture_identity','canonical_projects')}
        report.update(status='passed',qualification_kind='assigned_engine_shard',assigned_project_names=['desktop'],expected_cases=copy.deepcopy(cases),
            projects=dict(desktop=dict(expected=2,executed=2,passed=2,failed=0,skipped=0)),
            results=[dict(case_id=case['id'],project='desktop',status='passed',retry=0,errors=[],annotations=[dict(type='browser-version',description='qualified')]) for case in cases],
            junit=dict(path='owned.xml',sha256=hashlib.sha256(junit).hexdigest()))
        return inventory,report,junit

    def test_complete_actual_case_ids_are_retained(self):
        inventory,report,junit=self.fixture();value=aggregate([inventory],[report],junit_bytes=lambda name:junit)
        self.assertEqual(value['expected_case_ids'],[['navigation','one'],['navigation','two']])
        self.assertEqual(value['expected_case_ids'],value['executed_case_ids'])

    def test_omitted_cases_duplicates_failures_and_substituted_junit_refuse(self):
        for mutation in ('omitted-every-receipt','duplicate','failed','skipped','retried','junit','inventory'):
            inventory,report,junit=self.fixture()
            if mutation=='omitted-every-receipt':report['expected_cases'].pop();report['results'].pop()
            elif mutation=='duplicate':report['results'][1]=copy.deepcopy(report['results'][0])
            elif mutation in {'failed','skipped'}:report['results'][0]['status']=mutation
            elif mutation=='retried':report['results'][0]['retry']=1
            elif mutation=='junit':junit=junit.replace(b'first',b'other')
            else:inventory['canonical_projects'][0]['count']=3
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):aggregate([inventory],[report],junit_bytes=lambda name:junit)


class FrontendInventoryTransportTests(unittest.TestCase):
    def test_complete_paired_inventories_select_only_primary_case_data(self):
        pack=runpy.run_path(str(ROOT/'shared/bijux-gh/ci/pack_frontend.py'))
        storage=ROOT/'artifacts/native-ci-browser-tests';storage.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=storage) as directory:
            directory=Path(directory);suites={'navigation','persisted-reader-history'}
            for suite in suites:
                for suffix in ('.json','.json.contract.json'):(directory/(suite+suffix)).write_text('{}')
            paths=pack['inventory_paths'](directory,suites)
            self.assertEqual(set(paths),suites)
            self.assertEqual({path.name for path in paths.values()},{suite+'.json' for suite in suites})
            for name in ('navigation.json','navigation.json.contract.json'):
                body=(directory/name).read_bytes();(directory/name).unlink()
                with self.subTest(missing=name),self.assertRaisesRegex(ValueError,'Complete independent browser'):
                    pack['inventory_paths'](directory,suites)
                (directory/name).write_bytes(body)
            (directory/'unexpected.json').write_text('{}')
            with self.assertRaisesRegex(ValueError,'Complete independent browser'):pack['inventory_paths'](directory,suites)


    def test_source_contract_and_compact_case_transport_preserve_the_checked_fields(self):
        pack=runpy.run_path(str(ROOT/'shared/bijux-gh/ci/pack_frontend.py'))
        inventory,report,junit=BrowserCoverageTests().fixture()
        report['source']={'fixture_manifest':'retained in original archive'}
        compact=pack['compact_report'](report)
        self.assertNotIn('source',compact);self.assertNotIn('source_identity',compact)
        self.assertEqual(aggregate([inventory],[report],junit_bytes=lambda name:junit),
            aggregate([inventory],[{**compact,'source_identity':inventory['source_identity']}],junit_bytes=lambda name:junit))
        storage=ROOT/'artifacts/native-ci-browser-tests';storage.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=storage) as directory:
            path=Path(directory)/'navigation.json';path.write_text(json.dumps(inventory))
            contract=dict(assignedShard=False,scope=inventory['qualification_scope'],canonicalProjects=inventory['canonical_projects'],requiredProjects=['desktop'])
            sidecar=path.with_name(path.name+'.contract.json')
            sidecar.write_text(json.dumps(contract));self.assertEqual(pack['load_inventory'](path),inventory)
            for key,value in (('assignedShard',True),('scope','wrong'),('canonicalProjects',[]),('requiredProjects',[])):
                changed={**contract,key:value};sidecar.write_text(json.dumps(changed))
                with self.subTest(field=key),self.assertRaisesRegex(ValueError,'producer source contract'):pack['load_inventory'](path)
