"""Reconcile neutral owners with independently read workload registries."""
import importlib
import json
from pathlib import Path
import runpy
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
graph=importlib.import_module('bijux_ci.execution.graph')
commands=importlib.import_module('bijux_ci.execution.commands')


class ExecutionOwnerTests(unittest.TestCase):
    def test_complete_frontend_and_partition_populations_have_preserved_limits(self):
        owners=graph.owners(ROOT)
        self.assertEqual(len(owners),84)
        self.assertNotIn('gitlab',json.dumps(owners))
        registry=ROOT/'tests/bijux-docs/execution'
        engines=json.loads((registry/'browser_partitions.json').read_bytes())['engines']
        batches=json.loads((registry/'browser_ownership/registry.json').read_bytes())['batches']
        expected={(batch,engine) for batch in batches for engine in engines}
        actual={tuple(row['args']) for row in owners.values() if row['operation']=='browser'}
        self.assertEqual(actual,expected)
        self.assertEqual({tuple(row['args']) for row in owners.values() if row['operation']=='contracts'},
                         {(index,) for index in range(6)})
        for owner in owners.values():
            self.assertEqual(owner['timeout_seconds'],300 if owner['operation']=='renderer' else 180 if owner['frontend'] else 1800 if owner['operation']=='contracts' else 1200)
            self.assertNotIn('image',owner)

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
            if row['operation'] in {'standard','policy'}:continue
            selected=commands.operation_commands(ROOT,row,artifact_root='artifacts/ci/owners/123/contracts',
                node_executable='artifacts/ci/tools/node/bin/node',catalogue_python='artifacts/ci/tools/python')
            self.assertTrue(selected,name)
            self.assertNotIn('bijux-gitlab',json.dumps(selected))
            self.assertNotIn('artifacts/gitlab',json.dumps(selected))
        for path in ('elsewhere','/artifacts/contracts','artifacts/../outside','artifacts//owner'):
            with self.subTest(path=path),self.assertRaises(ValueError):
                commands.operation_commands(ROOT,owners['std / contracts'],artifact_root=path,node_executable='node')

    def test_provider_policy_commands_cannot_be_inferred_or_defaulted(self):
        for operation in ('standard','policy'):
            with self.assertRaises(ValueError):
                commands.operation_commands(ROOT,dict(operation=operation,args=[]),artifact_root='artifacts/owner',node_executable='node')
