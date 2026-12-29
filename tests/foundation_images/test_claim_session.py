"""Real owned pipes enforce the fixed claim-reader protocol without provider calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'shared/bijux-checks'),str(ROOT/'shared/bijux-gh/scripts')]
from foundation_image import contracts,controller
from tests.foundation_images.test_contracts import promotion

WORKER='''import json,sys
report=json.loads(sys.argv[1]);print(json.dumps(report),flush=True)
for command in sys.stdin:
 if command=="close\\n":print(json.dumps({"status":"closed"}),flush=True);break
 if command not in ("fresh\\n","recheck\\n"):raise ValueError("unsupported protocol")
 report["session_operation"]=command.strip();report["freshness"]="native-source-current" if command=="fresh\\n" else "references-clock-current"
 print(json.dumps(report),flush=True)
'''


class ClaimSessionTests(unittest.TestCase):
    def setUp(self):
        owner=ROOT/'artifacts/foundation-images/claim-session-controls';owner.mkdir(parents=True,exist_ok=True)
        self.temporary=tempfile.TemporaryDirectory(dir=owner);self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name);self.source=self.root/'controller';self.source.mkdir()
        self.standard=self.root/'standard';self.standard.mkdir()
        self.request=contracts.inputs(promotion(),'bijux/bijux-std')
        self.receipt={'request':self.request,'controller_revision':'f'*40,'standard_revision':'a'*40,
            'controller_source':str(self.source),'standard_source':str(self.standard),'publisher_run_id':41,
            'publisher_attempt':2,'stage':'promotion','gh':'/qualified/gh','trusted_root':'/qualified/roots',
            'tool_environment':{'PATH':'/usr/bin:/bin'}}
        self.report={'status':'verified','request_sha256':contracts.request_sha256(self.request),'purpose':'copy',
            'controller_revision':'f'*40,'publisher_run_id':41,'publisher_attempt':2,'claim_sha256':'b'*64,'session_operation':'initial','freshness':'native-source-current'}
        self.calls=[];self.popen=subprocess.Popen
        self.git=patch.object(controller,'git',side_effect=self.git_read);self.git.start();self.addCleanup(self.git.stop)
        self.spawn=patch.object(controller.subprocess,'Popen',side_effect=self.worker);self.spawn.start();self.addCleanup(self.spawn.stop)

    def git_read(self,directory,*args):
        if args[0]=='rev-parse':return (('f'*40 if directory==self.source else 'a'*40)+'\n').encode()
        return b''

    def worker(self,argv,**kwargs):
        self.calls.append((argv,kwargs))
        return self.popen([sys.executable,'-I','-B','-c',WORKER,json.dumps(self.report)],**kwargs)

    def session(self,name='session'):
        return controller.ClaimSession(self.receipt,{'GH_TOKEN':'explicit-parent-read-token','GITHUB_TOKEN':'never-inherit'},self.root/name)

    def test_one_real_reader_serves_fresh_and_recheck_then_closes(self):
        session=self.session()
        try:
            self.assertEqual(session.observe(fresh=True),{**self.report,'session_operation':'fresh'})
            self.assertEqual(session.observe(fresh=False),{**self.report,'session_operation':'recheck','freshness':'references-clock-current'})
            self.assertEqual(len(self.calls),1)
            argv,kwargs=self.calls[0]
            self.assertEqual(argv[-1],'--session');self.assertEqual(kwargs['env']['GH_TOKEN'],'explicit-parent-read-token')
            self.assertNotIn('GITHUB_TOKEN',kwargs['env']);self.assertTrue(kwargs['start_new_session'])
        finally:session.close()
        self.assertEqual(session.process.poll(),0)
        with self.assertRaises(ValueError):session.observe(fresh=True)

    def test_mapping_repair_worker_uses_dedicated_readonly_purpose(self):
        from tests.foundation_images.test_mapping_recovery import inputs
        self.request=contracts.inputs(inputs(),'bijux/bijux-std',signer_revision='a'*40)
        self.receipt.update(request=self.request,stage='release-mapping')
        self.report.update(request_sha256=contracts.request_sha256(self.request),purpose='mapping-repair')
        session=self.session()
        try:
            self.assertEqual(session.observe(fresh=True)['purpose'],'mapping-repair')
            command=self.calls[0][0]
            self.assertEqual(command[command.index('--purpose')+1],'mapping-repair')
        finally:session.close()

    def test_wrong_native_invocation_refuses_initial_response_and_owns_cleanup(self):
        self.report['publisher_attempt']=3
        with self.assertRaisesRegex(ValueError,'another request'):self.session()
        self.assertEqual(len(self.calls),1)

    def test_shared_deadline_refuses_then_terminates_exact_owned_process(self):
        session=self.session();session.started-=301
        with self.assertRaisesRegex(ValueError,'shared deadline'):session.observe(fresh=True)
        session.close();self.assertIsNotNone(session.process.poll())
        self.assertEqual(len(self.calls),1)

    def test_initial_guard_uses_the_bounded_issuer_waiting_session(self):
        metadata=self.source/'.github/standards/bijux-std.sha';metadata.parent.mkdir(parents=True)
        metadata.write_text('a'*40+'\n')
        module=self.source/'scripts/publication/github/claims.py';module.parent.mkdir(parents=True);module.write_text('')
        api=type('ReadOnly',(),{'request':lambda _self,path:
            {'full_name':'bijux/bijux-iac','id':1223469411,'owner':{'id':222414480},'visibility':'public'} if path==''
            else {'sha':'f'*40,'parents':[{},{}]}})()
        env={'FOUNDATION_PUBLICATION_ENABLED':'true','FOUNDATION_CONTROLLER_REVISION':'f'*40,
            'FOUNDATION_PUBLICATION_STAGE':'promotion','FOUNDATION_INPUTS_JSON':json.dumps(promotion()),
            'GITHUB_REPOSITORY':'bijux/bijux-std','GITHUB_REPOSITORY_ID':'1212849789',
            'GITHUB_REPOSITORY_OWNER_ID':'222414480','GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_REF':'refs/heads/main',
            'GITHUB_SHA':'a'*40,'GITHUB_RUN_ID':'41','GITHUB_RUN_ATTEMPT':'2','GH_TOKEN':'parent-read-only'}
        tools={'gh':'/qualified/gh','trusted_root':'/qualified/roots','environment':{'PATH':'/usr/bin:/bin'}}
        with patch.object(controller.provider,'reader',return_value=api),patch.object(controller,'checkout',return_value=self.source),\
             patch.object(controller,'install_verifier',return_value='/qualified/gh') as install,\
             patch.object(controller.proof_tools,'prepare',return_value=tools) as prepare,patch.object(controller,'ClaimSession') as factory:
            factory.return_value.current=self.report
            value=controller.admission(self.standard,self.standard/'shared',env,self.root/'guard')
            self.assertEqual(value['claim'],self.report)
            install.assert_called_once_with(self.source,self.root/'guard/verifier-installation')
            prepare.assert_called_once_with(self.root/'guard/tools',gh='/qualified/gh')
            self.assertEqual(factory.call_args.args[2],self.root/'guard/claim-verification')
            factory.return_value.close.assert_called_once_with()

    def test_normal_iac_image_keeps_distinct_owning_source_and_shared_std_pin(self):
        iac=self.root/'iac';iac.mkdir()
        for owner in (iac,self.source):
            pin=owner/'.github/standards/bijux-std.sha';pin.parent.mkdir(parents=True);pin.write_text('b'*40+'\n')
        module=self.source/'scripts/publication/github/claims.py';module.parent.mkdir(parents=True);module.write_text('')
        api=type('ReadOnly',(),{'request':lambda _self,path:
            {'full_name':'bijux/bijux-iac','id':1223469411,'owner':{'id':222414480},'visibility':'public'} if path==''
            else {'sha':'f'*40,'parents':[{},{}]}})()
        env={'FOUNDATION_PUBLICATION_ENABLED':'true','FOUNDATION_CONTROLLER_REVISION':'f'*40,
            'FOUNDATION_PUBLICATION_STAGE':'promotion','FOUNDATION_INPUTS_JSON':json.dumps(promotion()),
            'GITHUB_REPOSITORY':'bijux/bijux-iac','GITHUB_REPOSITORY_ID':'1223469411',
            'GITHUB_REPOSITORY_OWNER_ID':'222414480','GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_REF':'refs/heads/main',
            'GITHUB_SHA':'a'*40,'GITHUB_RUN_ID':'41','GITHUB_RUN_ATTEMPT':'2','GH_TOKEN':'parent-read-only'}
        tools={'gh':'/qualified/gh','trusted_root':'/qualified/roots','environment':{'PATH':'/usr/bin:/bin'}}
        with patch.object(controller.provider,'reader',return_value=api),\
             patch.object(controller,'checkout',side_effect=[self.source,self.standard]),\
             patch.object(controller,'install_verifier',return_value='/qualified/gh'),\
             patch.object(controller.proof_tools,'prepare',return_value=tools),patch.object(controller,'ClaimSession') as factory:
            factory.return_value.current=self.report
            value=controller.admission(iac,iac/'.bijux/shared',env,self.root/'iac-admission')
            self.assertEqual(value['standard_revision'],'b'*40)
            self.assertEqual(value['request']['source_revision'],'a'*40)
            self.assertEqual(value['standard_source'],str(self.standard))

    def test_initial_response_cannot_claim_only_cached_reference_freshness(self):
        self.report.update(session_operation='recheck',freshness='references-clock-current')
        with self.assertRaisesRegex(ValueError,'another request'):self.session()
        self.assertEqual(len(self.calls),1)
