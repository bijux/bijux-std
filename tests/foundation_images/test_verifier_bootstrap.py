"""The accepted controller installer supplies the verifier; ambient tools grant nothing."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'shared/bijux-checks'),str(ROOT/'shared/bijux-gh/scripts')]
from foundation_image import controller


class VerifierBootstrapTests(unittest.TestCase):
    def setUp(self):
        owner=ROOT/'artifacts/foundation-images/verifier-bootstrap-controls';owner.mkdir(parents=True,exist_ok=True)
        self.temporary=tempfile.TemporaryDirectory(dir=owner);self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name);self.source=self.root/'controller';self.source.mkdir()
        path=self.source/'scripts/publication/images/runtime.py';path.parent.mkdir(parents=True);path.write_text('# represented accepted installer\n')
        self.executable=self.source/'artifacts/publication/runtime/linux_amd64/gh'
        self.executable.parent.mkdir(parents=True);self.executable.write_bytes(b'represented locked binary');self.executable.chmod(0o755)
        self.result={'schema_version':1,'status':'verified','version':'2.107.0','executable':str(self.executable),
            'executable_sha256':hashlib.sha256(self.executable.read_bytes()).hexdigest(),'writer_grants':False}
        self.system=patch.object(controller.platform,'system',return_value='Linux');self.system.start();self.addCleanup(self.system.stop)
        self.machine=patch.object(controller.platform,'machine',return_value='x86_64');self.machine.start();self.addCleanup(self.machine.stop)
        self.transport=patch.object(controller.build,'run_bounded',side_effect=self.runner);self.run_mock=self.transport.start();self.addCleanup(self.transport.stop)
        self.calls=[];self.status=0

    def runner(self,argv,*,cwd,env,timeout):
        self.calls.append((argv,cwd,env,timeout))
        return (json.dumps(self.result,sort_keys=True,separators=(',',':'))+'\n').encode(),b'',self.status

    def invoke(self,name='install'):
        return controller.install_verifier(self.source,self.root/name)

    def test_fixed_pinned_source_mode_is_token_free_and_binds_physical_executable(self):
        with patch.dict(os.environ,{'GH_TOKEN':'must-not-inherit','GITHUB_TOKEN':'must-not-inherit','PYTHONPATH':'must-not-inherit'}):
            self.assertEqual(self.invoke(),str(self.executable))
        argv,cwd,env,timeout=self.calls[0]
        self.assertEqual(argv,[sys.executable,'-E','-s','-B','-m','scripts.publication.images.runtime','--verifier-only'])
        self.assertEqual(cwd,self.source);self.assertEqual(timeout,120)
        self.assertNotIn('GH_TOKEN',env);self.assertNotIn('GITHUB_TOKEN',env);self.assertNotIn('PYTHONPATH',env)

    def test_wrong_version_path_writer_grant_and_changed_binary_refuse(self):
        for index,change in enumerate(({'version':'2.106.0'},{'executable':'/usr/bin/gh'},
                                      {'writer_grants':True},{'schema_version':True},{'executable_sha256':'f'*64})):
            old=self.result.copy();self.result.update(change)
            with self.subTest(change=change),self.assertRaises(ValueError):self.invoke('wrong-'+str(index))
            self.result=old

    def test_failed_or_missing_installer_never_selects_ambient_gh(self):
        self.status=1
        with self.assertRaisesRegex(ValueError,'ambient'):self.invoke('failed')
        self.status=0;(self.source/'scripts/publication/images/runtime.py').unlink()
        with self.assertRaisesRegex(ValueError,'installer'):self.invoke('missing')
        self.assertEqual(len(self.calls),1)

    def test_unsupported_host_refuses_before_installer_execution(self):
        with patch.object(controller.platform,'machine',return_value='arm64'),self.assertRaises(ValueError):self.invoke('arm')
        self.run_mock.assert_not_called()
