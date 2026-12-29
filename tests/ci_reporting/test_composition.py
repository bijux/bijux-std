"""The dormant native source retains the complete physical workload and read-only boundary."""
import ast
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
SPEC=importlib.util.spec_from_file_location('bijux_native_composition',ROOT/'shared/bijux-gh/ci/compose.py')
COMPOSE=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(COMPOSE)
from bijux_ci.reporting.family import native_owners

class NativeCompositionTests(unittest.TestCase):
    def test_owning_policy_is_required_by_report_and_the_complete_signed_family(self):
        value=COMPOSE.compose(include_github_policy=True,signer_repository='bijux/bijux-std',signer_revision='a'*40)
        expected=native_owners(ROOT,include_github_policy=True)
        self.assertEqual(len(expected),85)
        self.assertEqual(set(COMPOSE.physical_owners(value)),set(expected)|{'std / origin / execution origin'})
        self.assertIn('github-policy',value['jobs']['report']['needs'])
        self.assertEqual(value['jobs']['origin']['needs'],'report')
        job=value['jobs']['github-policy'];self.assertEqual(job['name'],'policy / github')
        self.assertEqual(job['timeout-minutes']*60,expected['policy / github']['timeout_seconds'])
        self.assertEqual(job['permissions'],{'contents':'read','actions':'read','pull-requests':'read'})
        steps=job['steps'];bootstrap=next(i for i,s in enumerate(steps) if s.get('name')=='Bootstrap independently locked tool and system supply')
        check=next(i for i,s in enumerate(steps) if s.get('name')=='Verify canonical managed workflow projection')
        self.assertLess(bootstrap,check)
        self.assertFalse(any(s.get('uses','').startswith('ruby/setup-ruby@') for s in steps))
        self.assertIn('artifacts/ci/policy/changed-files.txt',json.dumps(job))
        self.assertIn('--include-github-policy',json.dumps(value['jobs']['report']))
        self.assertIn('include_github_policy=True',json.dumps(value['jobs']['input-plan']))
        self.assertEqual(len(native_owners(ROOT)),84)
        with self.assertRaises(ValueError):
            COMPOSE.compose(repository='bijux/bijux-std-qualification',repository_id=1513781568,
                            source_revision='a'*40,include_github_policy=True)
        for field,value in [('repository_id',1513781568),('owner_id',1)]:
            with self.subTest(field=field),self.assertRaises(ValueError):
                COMPOSE.compose(**{field:value},include_github_policy=True)

    def test_owning_frontend_whole_job_budget_includes_checkout_and_bootstrap(self):
        own = COMPOSE.compose(include_github_policy=True)
        shared = COMPOSE.compose()
        expected = native_owners(ROOT, include_github_policy=True)
        changed = {name for name, row in shared['jobs'].items() if row.get('timeout-minutes') == 3}
        self.assertTrue(changed)
        for name, row in shared['jobs'].items():
            with self.subTest(job=name):
                self.assertEqual(own['jobs'][name].get('timeout-minutes'),
                                 10 if name in changed else row.get('timeout-minutes'))
                if name in changed:
                    owners = COMPOSE.physical_owners({'jobs': {name: own['jobs'][name]}})
                    self.assertTrue(owners)
                    self.assertTrue(all(expected[owner]['timeout_seconds'] == 600 for owner in owners))
        self.assertEqual(own['jobs']['navigation-browsers']['timeout-minutes'], 10)
        self.assertEqual(own['jobs']['frontend-public-faults']['timeout-minutes'], 10)
        self.assertEqual(shared['jobs']['navigation-browsers']['timeout-minutes'], 3)
        self.assertEqual(set(COMPOSE.physical_owners(own)), set(native_owners(ROOT, include_github_policy=True)))

    def test_exact_registry_population_and_isolated_admission(self):
        workflow=COMPOSE.compose()
        self.assertEqual(workflow['defaults']['run']['shell'],'bash')
        self.assertEqual(workflow['env']['BIJUX_STD_REPO'],'${{ github.workspace }}')
        self.assertEqual(workflow['jobs']['renderer-controls']['timeout-minutes'],5)
        self.assertEqual(workflow['jobs']['navigation-browsers']['timeout-minutes'],3)
        self.assertEqual(set(COMPOSE.physical_owners(workflow)),set(native_owners(ROOT)))
        self.assertEqual(len(COMPOSE.physical_owners(workflow)),84)
        declared=workflow['on']['workflow_dispatch']['inputs']
        self.assertEqual(declared['verification_mode']['options'],['full'])
        expressions=' '.join(re.findall(r'\$\{\{(.*?)\}\}',json.dumps(workflow)))
        self.assertLessEqual(set(re.findall(r'\binputs\.([a-z_]+)',expressions)),set(declared))
        isolated=COMPOSE.compose(repository='bijux/bijux-iac-qualification',repository_id=1513781654,source_revision='a'*40)
        for job in isolated['jobs'].values():
            self.assertIn('1513781654',job['if']);self.assertIn('222414480',job['if'])
            self.assertEqual(job['permissions'].get('contents'),'read')
            self.assertNotIn('id-token',job['permissions']);self.assertNotIn('attestations',job['permissions'])
            self.assertNotIn('gitlab',json.dumps(job['container']).lower())
            for step in job['steps']:
                if step.get('uses','').startswith('actions/checkout@'):
                    self.assertEqual(step['with']['repository'],'bijux/bijux-std')
                    self.assertEqual(step['with']['ref'],'a'*40)
        self.assertEqual(len(isolated['jobs']['checks']['strategy']['matrix']['include']),7)
        with self.assertRaises(ValueError):COMPOSE.compose(repository='bijux/bijux-iac-qualification',repository_id=1513781654)

    def test_workload_and_trusted_signer_share_one_immutable_uploader(self):
        import runpy
        signer=runpy.run_path(str(ROOT/'shared/bijux-gh/ci/render_signing.py'))
        workflow=COMPOSE.compose()
        uploaders={step['uses'] for job in workflow['jobs'].values() for step in job.get('steps',[])
                   if step.get('uses','').startswith('actions/upload-artifact@')}
        self.assertEqual(uploaders,{signer['UPLOAD']})

    def test_rendered_shell_and_embedded_python_are_executable_syntax(self):
        for job in COMPOSE.compose()['jobs'].values():
            for step in job['steps']:
                if 'run' not in step:continue
                body=step['run'];self.assertLessEqual(len(body),18000)
                result=subprocess.run(['bash','-n'],input=body,text=True,capture_output=True)
                self.assertEqual(result.returncode,0,result.stderr)
                for match in re.finditer(r"<<'([A-Za-z_]+)'\n(.*?)\n\1",body,re.S):
                    if match[1].startswith('PY'):ast.parse(match[2])
        self.assertNotIn('job_budget.py',json.dumps(COMPOSE.compose()))
        self.assertNotIn('--accepted-proof',json.dumps(COMPOSE.compose()))

    def test_canonical_generation_is_repeatable_and_default_source_is_unmodified(self):
        self.assertEqual(COMPOSE.TARGET.read_text(),json.dumps(COMPOSE.compose(),indent=2)+'\n')
        self.assertEqual(json.dumps(COMPOSE.compose()),json.dumps(COMPOSE.compose()))
        old=(ROOT/'.github/standards/workflow-sources/bijux-std.yml').read_text()
        self.assertIn('job_budget.py',old)


    def test_warm_supply_requires_exact_cache_and_offline_fresh_installation(self):
        workflow=COMPOSE.compose();self.assertEqual(workflow['on']['workflow_dispatch']['inputs']['runtime_cache']['options'],['cold','warm'])
        self.assertIn("github.run_attempt > 1",workflow['env']['RUNTIME_CACHE_MODE'])
        for job in workflow['jobs'].values():
            steps=job['steps'];bootstrap=next(index for index,row in enumerate(steps) if row['name']=='Bootstrap independently locked tool and system supply')
            restore,install,save=steps[bootstrap-1:bootstrap+2]
            self.assertEqual(restore['id'],'runtime-supply-restore')
            self.assertEqual(install['env']['RUNTIME_CACHE_HIT'],'${{ steps.runtime-supply-restore.outputs.cache-hit }}')
            self.assertIn('cache/restore@',restore['uses']);self.assertIn('cache/save@',save['uses'])
            self.assertEqual(restore['with']['key'],save['with']['key'])
            self.assertEqual(restore['with']['path'],'artifacts/ci/runtime/supply');self.assertTrue(restore['with']['fail-on-cache-miss'])
            self.assertNotIn('restore-keys',restore['with']);self.assertIn('--offline',install['run'])
            self.assertIn("env.RUNTIME_CACHE_MODE == 'warm'",restore['if']);self.assertIn("env.RUNTIME_CACHE_MODE == 'cold'",save['if'])
            self.assertNotIn('unit-results',json.dumps(restore));self.assertNotIn('installed.json',json.dumps(restore))


    def test_nonexact_cache_match_cannot_start_warm_bootstrap(self):
        workflow=COMPOSE.compose()
        body=next(row['run'] for row in workflow['jobs']['checks']['steps'] if row.get('name')=='Bootstrap independently locked tool and system supply')
        prefix=body.split('PYTHONPATH=shared/bijux-ci',1)[0]
        for hit in ('false',''):
            result=subprocess.run(['bash','-c',prefix],env={'PATH':'/usr/bin:/bin','RUNTIME_CACHE_MODE':'warm','RUNTIME_CACHE_HIT':hit},text=True,capture_output=True)
            self.assertNotEqual(result.returncode,0);self.assertIn('Exact runtime supply cache hit',result.stderr)
        result=subprocess.run(['bash','-c',prefix+'\nprintf "%s\\n" "${runtime_flags[@]}"'],env={'PATH':'/usr/bin:/bin','RUNTIME_CACHE_MODE':'warm','RUNTIME_CACHE_HIT':'true'},text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(result.stdout.strip(),'--offline')
