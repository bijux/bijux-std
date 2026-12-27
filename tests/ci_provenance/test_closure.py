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


class TestedCheckoutContractTests(unittest.TestCase):
    def test_isolated_root_binds_separate_immutable_tested_source_without_identity_override(self):
        expected=dict(repository='bijux/bijux-std',repository_id=1212849789,owner_id=222414480,revision='a'*40)
        root={'jobs':{'units':{'steps':[{'uses':'actions/checkout@'+'c'*40,'with':{'repository':expected['repository'],'ref':'a'*40,'persist-credentials':False}}]},
                      'proof':{'uses':'bijux/trusted/.github/workflows/proof.yml@'+'d'*40}}}
        result=CLOSURE.checkout_contract(root,expected,context_repository='bijux/bijux-iac-qualification',context_revision='b'*40)
        self.assertEqual(result['revision'],'a'*40);self.assertEqual(result['checkout_owners'],['units'])
        for mutation in ('ref','repository','credentials','missing'):
            changed=copy.deepcopy(root);step=changed['jobs']['units']['steps'][0]
            if mutation=='ref':step['with']['ref']='b'*40
            elif mutation=='repository':step['with']['repository']='bijux/bijux-iac-qualification'
            elif mutation=='credentials':step['with']['persist-credentials']=True
            else:changed['jobs']['units']['steps']=[]
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):
                CLOSURE.checkout_contract(changed,expected,context_repository='bijux/bijux-iac-qualification',context_revision='b'*40)

    def test_foundation_default_checkout_uses_authenticated_context(self):
        root={'jobs':{'units':{'steps':[{'uses':'actions/checkout@'+'c'*40,'with':{'persist-credentials':False}}]}}}
        expected=dict(repository='bijux/bijux-std',revision='a'*40)
        self.assertEqual(CLOSURE.checkout_contract(root,expected,context_repository=expected['repository'],context_revision='a'*40)['revision'],'a'*40)


    def test_pinned_subdirectory_action_can_resolve_a_repository_owned_sibling_entrypoint(self):
        self.assertEqual(CLOSURE.implementation_path('restore/action.yml','../dist/restore-only/index.js'),'dist/restore-only/index.js')
        for value in ('../../outside.js','/outside.js','../..','..\\outside.js'):
            with self.subTest(value=value),self.assertRaises(ValueError):CLOSURE.implementation_path('restore/action.yml',value)
