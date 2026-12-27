"""A correct leaf cannot authenticate a substituted root or incomplete caller graph."""
import copy
import hashlib
import importlib
import json
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
CLOSURE=importlib.import_module('bijux_ci.provenance.closure')


class ClosureTests(unittest.TestCase):
    def fixture(self):
        root=dict(kind='root',repository='owner/caller',revision='a'*40,path='.github/workflows/root.yml')
        leaf=dict(kind='workflow',repository='owner/trusted',revision='b'*40,path='.github/workflows/leaf.yml')
        documents={root['path']:{'jobs':{'proof':{'uses':'owner/trusted/'+leaf['path']+'@'+'b'*40}}},
                   leaf['path']:{'jobs':{'check':{'steps':[{'run':'true'}]}}}}
        for row in (root,leaf):row['sha256']=hashlib.sha256(json.dumps(documents[row['path']]).encode()).hexdigest()
        leaf_key=CLOSURE.identity(leaf['repository'],leaf['revision'],leaf['path'])
        policy=dict(nodes=[root,leaf],edges=[['$root',leaf_key]])
        native=[dict(path='owner/trusted/'+leaf['path']+'@'+'b'*40,sha='b'*40)]
        return policy,documents,native

    def verify(self,policy,documents,native):
        return CLOSURE.verify_closure(policy,root_revision='a'*40,source_bytes=lambda repo,revision,path:json.dumps(documents[path]).encode(),
                                     referenced_workflows=native,parser=json.loads)

    def test_complete_immutable_root_and_leaf_qualify(self):
        self.assertEqual(self.verify(*self.fixture())['status'],'verified')

    def test_root_substitution_missing_nested_edge_mutable_pin_and_hidden_callee_refuse(self):
        for mutation in ('root','edge','pin','native','duplicate'):
            policy,documents,native=self.fixture()
            if mutation=='root':documents[policy['nodes'][0]['path']]['jobs']['malicious']={'steps':[dict(run='unaccepted')]}
            elif mutation=='edge':policy['edges']=[]
            elif mutation=='pin':
                path=policy['nodes'][0]['path'];documents[path]['jobs']['proof']['uses']='owner/trusted/.github/workflows/leaf.yml@main'
                policy['nodes'][0]['sha256']=hashlib.sha256(json.dumps(documents[path]).encode()).hexdigest()
            elif mutation=='native':native=[]
            else:native+=copy.deepcopy(native)
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):self.verify(policy,documents,native)
