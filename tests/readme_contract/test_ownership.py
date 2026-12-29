"""Exercise real local receipt, update and rollback boundaries without consumers."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
with patch.object(sys,'path',[str(ROOT/'shared/bijux-readme'),*sys.path]):
    from bijux_readme import ownership,presentation

class OwnershipTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'artifacts/readme-contract').mkdir(parents=True,exist_ok=True)
        directory=tempfile.TemporaryDirectory(dir=ROOT/'artifacts/readme-contract');self.addCleanup(directory.cleanup)
        self.root=Path(directory.name);self.path=self.root/'README.md';self.path.write_text('# Reader\n\nAuthored.\n')
        self.original=self.path.read_bytes();self.config={'schema':1,'kind':'docs','purpose':'Read records.',
            'capabilities':['Inspect evidence.'],'repository':'https://github.com/example/reader'}

    def observe(self):return presentation.plan(self.root,self.config,[])

    def test_apply_repeat_and_rollback_preserve_original_bytes(self):
        plan,_,after=self.observe();result=ownership.apply(self.root,plan['plan_sha256'],self.observe)
        self.assertEqual(self.path.read_bytes(),after);self.assertTrue(Path(result['receipt']).exists())
        again,_,_=self.observe();self.assertEqual(ownership.apply(self.root,again['plan_sha256'],self.observe)['status'],'unchanged')
        self.assertEqual(ownership.rollback(self.root,result['receipt'])['status'],'restored-current-bytes')
        self.assertEqual(self.path.read_bytes(),self.original)
        ownership.rollback(self.root,result['receipt'])

    def test_stale_plan_and_changed_inputs_after_intent_do_not_write(self):
        plan,_,_=self.observe()
        with self.assertRaises(ValueError):ownership.apply(self.root,'a'*64,self.observe)
        calls=[]
        def changed():
            calls.append(1)
            if len(calls)>1:self.config['purpose']='Changed owner input.'
            return self.observe()
        with self.assertRaises(ValueError):ownership.apply(self.root,plan['plan_sha256'],changed)
        self.assertEqual(self.path.read_bytes(),self.original)
        self.assertEqual(len(list((self.root/'artifacts/readme').glob('*/intent.json'))),1)

    def test_interruption_after_intent_retains_real_recovery_data(self):
        plan,_,_=self.observe()
        with patch.object(ownership,'replace',side_effect=KeyboardInterrupt),self.assertRaises(KeyboardInterrupt):
            ownership.apply(self.root,plan['plan_sha256'],self.observe)
        receipt=next((self.root/'artifacts/readme').glob('*/intent.json'))
        self.assertFalse((receipt.parent/'applied.json').exists())
        ownership.rollback(self.root,receipt);self.assertEqual(self.path.read_bytes(),self.original)

    def test_rollback_does_not_overwrite_later_authored_work(self):
        plan,_,_=self.observe();result=ownership.apply(self.root,plan['plan_sha256'],self.observe)
        self.path.write_text('Later author work')
        with self.assertRaises(ValueError):ownership.rollback(self.root,result['receipt'])
        self.assertEqual(self.path.read_text(),'Later author work')

    def test_explicit_file_mode_is_preserved_despite_process_umask(self):
        import os,stat
        self.path.chmod(0o664);plan,_,_=self.observe();previous=os.umask(0o077)
        try:result=ownership.apply(self.root,plan['plan_sha256'],self.observe)
        finally:os.umask(previous)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o664)
        ownership.rollback(self.root,result['receipt'])
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o664)
