"""Reconcile neutral owners with independently read workload registries."""
import importlib
import json
from pathlib import Path
import runpy
import sys
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
graph=importlib.import_module('bijux_ci.execution.graph')
commands=importlib.import_module('bijux_ci.execution.commands')


class ExecutionOwnerTests(unittest.TestCase):
    def test_standards_owners_cover_all_contract_partitions(self):
        owners=graph.owners(ROOT)
        self.assertEqual(len(owners),10)
        self.assertTrue(all(row['frontend'] is False for row in owners.values()))
        self.assertEqual({tuple(row['args']) for row in owners.values() if row['operation']=='contracts'},
                         {(index,) for index in range(6)})
        self.assertNotIn('bijux-docs',json.dumps(owners))
        with self.assertRaisesRegex(ValueError, 'bijux-ui'):
            graph.owners(ROOT,standards_only=False)

    def test_gitlab_projection_retains_exact_existing_owner_fields(self):
        legacy=runpy.run_path(str(ROOT/'shared/bijux-gitlab/pipeline.py'))
        neutral=graph.owners(ROOT)
        actual=legacy['job_contracts'](ROOT)
        for name,record in actual.items():
            if record['operation']=='report':
                neutral[name]['paths']=['artifacts/gitlab/acceptance','artifacts/bijux-checks']
            self.assertEqual({key:value for key,value in record.items() if key!='image'},
                             {key:value for key,value in neutral[name].items() if key!='timeout_seconds'})

    def test_commands_are_provider_independent_and_require_owned_artifact_paths(self):
        owners=graph.owners(ROOT)
        for name,row in owners.items():
            if row['operation'] in {'standard','policy','plan'}:continue
            selected=commands.operation_commands(ROOT,row,artifact_root='artifacts/ci/owners/123/contracts',
                node_executable='artifacts/ci/tools/node/bin/node',catalogue_python='artifacts/ci/tools/python')
            self.assertTrue(selected,name)
            self.assertNotIn('bijux-gitlab',json.dumps(selected))
            self.assertNotIn('artifacts/gitlab',json.dumps(selected))
        for path in ('elsewhere','/artifacts/contracts','artifacts/../outside','artifacts//owner'):
            with self.subTest(path=path),self.assertRaises(ValueError):
                commands.operation_commands(ROOT,owners['std / contracts'],artifact_root=path,node_executable='node')

    def test_plan_records_actual_checkout_source(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            root=Path(directory)
            subprocess.run(['git','init','-q',str(root)],check=True)
            subprocess.run(['git','-C',str(root),'-c','user.name=Bijux tests','-c','user.email=tests@example.invalid',
                            'commit','--allow-empty','-qm','test(ci): define plan source'],check=True)
            expected=subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()
            argv=commands.operation_commands(root,{'operation':'plan','args':[]},
                artifact_root='artifacts/ci/owner',node_executable='node')[0]
            subprocess.run(argv,cwd=root,check=True)
            plan=json.loads((root/'artifacts/ci/input-plan.json').read_text())
            self.assertEqual(plan,{'source_head':expected,'selection':'standards-current-execution'})

    def test_provider_policy_commands_cannot_be_inferred_or_defaulted(self):
        for operation in ('standard','policy'):
            with self.assertRaises(ValueError):
                commands.operation_commands(ROOT,dict(operation=operation,args=[]),artifact_root='artifacts/owner',node_executable='node')
