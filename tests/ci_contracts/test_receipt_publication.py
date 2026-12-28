"""Receipt readers observe a complete winner or no final member after interruption."""
from __future__ import annotations
import importlib
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
RECEIPTS=importlib.import_module('bijux_ci.contracts.receipts')
ARTIFACTS=importlib.import_module('bijux_ci.reporting.artifacts')


class ReceiptPublicationTests(unittest.TestCase):
    def setUp(self):
        directory=ROOT/'artifacts/ci-contracts/receipt-publication';directory.mkdir(parents=True,exist_ok=True)
        self.directory=tempfile.TemporaryDirectory(dir=directory);self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name);self.output=self.root/'receipt.json'
        self.environment=dict(os.environ,PYTHONPATH=str(ROOT/'shared/bijux-ci'),PYTHONDONTWRITEBYTECODE='1')

    def test_existing_receipt_is_never_replaced_or_truncated(self):
        self.output.write_bytes(b'{"earlier": "bytes stay exactly as supplied"}\n')
        before=self.output.read_bytes()
        with self.assertRaises(FileExistsError):RECEIPTS.publish_receipt(self.output,{'later':True})
        self.assertEqual(self.output.read_bytes(),before)
        self.assertEqual(list(self.root.glob('.*.pending-*')),[])

    def test_oversize_or_invalid_encoding_never_leaves_a_final_receipt(self):
        for value in [{'large':'x'*1000},{'not_finite':float('nan')},{1:'first','1':'duplicate after encoding'}]:
            with self.subTest(value=str(value)[:50]),patch.object(ARTIFACTS,'MAX_MEMBER_BYTES',128):
                with self.assertRaises(ValueError):RECEIPTS.publish_receipt(self.output,value)
                self.assertFalse(self.output.exists())
                self.assertEqual(list(self.root.glob('.*.pending-*')),[])
        RECEIPTS.publish_receipt(self.output,{'status':'passed','cases':['unicode λ','space id']})
        self.assertEqual(RECEIPTS.read_receipt(self.output)['cases'],['unicode λ','space id'])

    def test_writer_is_synced_before_no_overwrite_link_and_directory_retirement(self):
        events=[];real_sync=RECEIPTS.os.fsync;real_link=RECEIPTS.os.link
        def sync(descriptor):
            events.append('directory-sync' if stat.S_ISDIR(os.fstat(descriptor).st_mode) else 'file-sync')
            return real_sync(descriptor)
        def link(*args,**kwargs):
            events.append('final-link');return real_link(*args,**kwargs)
        with patch.object(RECEIPTS.os,'fsync',side_effect=sync),patch.object(RECEIPTS.os,'link',side_effect=link):
            RECEIPTS.publish_receipt(self.output,{'status':'passed'})
        self.assertEqual(events,['file-sync','final-link','directory-sync','directory-sync'])
        self.assertEqual(RECEIPTS.read_receipt(self.output),{'status':'passed'})

    def test_pending_link_retirement_preserves_complete_reader_bytes(self):
        self.output.write_text('{"status":"passed"}')
        pending=self.root/'.receipt.json.pending-owned';os.link(self.output,pending)
        original=RECEIPTS.os.fstat;calls=[]
        def observe(descriptor):
            calls.append(descriptor)
            if len(calls)==2:
                time.sleep(.001);pending.unlink()
            return original(descriptor)
        with patch.object(RECEIPTS.os,'fstat',side_effect=observe):
            self.assertEqual(RECEIPTS.read_receipt(self.output),{'status':'passed'})
        self.assertGreaterEqual(len(calls),3)
        self.assertFalse(pending.exists())
        os.link(self.output,pending);os.link(self.output,self.root/'extra-link')
        calls.clear()
        with patch.object(RECEIPTS.os,'fstat',side_effect=observe):
            with self.assertRaises(ValueError):RECEIPTS.read_receipt(self.output)

    def test_same_size_rewrite_with_restored_mtime_still_refuses(self):
        self.output.write_text('{"value":"old"}')
        metadata=self.output.stat();original=RECEIPTS.os.fstat;calls=[]
        def observe(descriptor):
            calls.append(descriptor)
            if len(calls)==2:
                time.sleep(.001);self.output.write_text('{"value":"new"}')
                os.utime(self.output,ns=(metadata.st_atime_ns,metadata.st_mtime_ns))
            return original(descriptor)
        with patch.object(RECEIPTS.os,'fstat',side_effect=observe):
            with self.assertRaises(ValueError):RECEIPTS.read_receipt(self.output)

    def test_real_killed_writer_leaves_only_pending_evidence_and_final_path_can_retry(self):
        marker=self.root/'writing';script=r'''
import json,sys,time
from pathlib import Path
from bijux_ci.contracts.receipts import publish_receipt
original=json.JSONEncoder.iterencode
marker=Path(sys.argv[2])
def delayed(self,value,*args,**kwargs):
    size=0
    for chunk in original(self,value,*args,**kwargs):
        yield chunk
        size+=len(chunk)
        if size>65536 and not marker.exists():
            marker.write_text('pending bytes written')
            time.sleep(60)
json.JSONEncoder.iterencode=delayed
publish_receipt(sys.argv[1],{'payload':'x'*131072})
'''
        process=subprocess.Popen([sys.executable,'-c',script,str(self.output),str(marker)],env=self.environment,
                                 stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            deadline=time.monotonic()+10
            while not marker.exists() and process.poll() is None and time.monotonic()<deadline:time.sleep(.01)
            self.assertTrue(marker.exists())
            pending=list(self.root.glob('.receipt.json.pending-*'));self.assertEqual(len(pending),1)
            self.assertGreater(pending[0].stat().st_size,65536)
            self.assertFalse(self.output.exists())
            process.kill();process.communicate(timeout=10)
            self.assertEqual(process.returncode,-signal.SIGKILL)
            before=pending[0].read_bytes()
            with self.assertRaises(FileNotFoundError):RECEIPTS.read_receipt(self.output)
            RECEIPTS.publish_receipt(self.output,{'status':'retried'})
            self.assertEqual(RECEIPTS.read_receipt(self.output),{'status':'retried'})
            self.assertEqual(pending[0].read_bytes(),before)
        finally:
            if process.poll() is None:process.kill();process.communicate(timeout=10)

    def test_real_concurrent_completions_have_one_complete_winner(self):
        barrier=self.root/'start';script=r'''
import sys,time
from pathlib import Path
from bijux_ci.contracts.receipts import publish_receipt
while not Path(sys.argv[2]).exists():time.sleep(.005)
try:publish_receipt(sys.argv[1],{'winner':sys.argv[3],'payload':sys.argv[3]*100000})
except FileExistsError:raise SystemExit(17)
'''
        processes=[subprocess.Popen([sys.executable,'-c',script,str(self.output),str(barrier),name],env=self.environment,
                                    stdout=subprocess.PIPE,stderr=subprocess.PIPE) for name in ('a','b')]
        try:
            barrier.touch();deadline=time.monotonic()+10
            while any(p.poll() is None for p in processes) and time.monotonic()<deadline:
                if self.output.exists():self.assertIn(RECEIPTS.read_receipt(self.output)['winner'],{'a','b'})
                time.sleep(.005)
            for process in processes:
                out,error=process.communicate(timeout=10);self.assertIn(process.returncode,{0,17},(out,error))
            self.assertEqual(sorted(p.returncode for p in processes),[0,17])
            final=RECEIPTS.read_receipt(self.output)
            self.assertEqual(final['payload'],final['winner']*100000)
            self.assertEqual(list(self.root.glob('.receipt.json.pending-*')),[])
            before=self.output.read_bytes()
            with self.assertRaises(FileExistsError):RECEIPTS.publish_receipt(self.output,{'overwrite':True})
            self.assertEqual(self.output.read_bytes(),before)
        finally:
            for process in processes:
                if process.poll() is None:process.kill();process.communicate(timeout=10)

    def test_reader_refuses_unbounded_alias_special_and_nonfinite_or_duplicate_json(self):
        for body in [b'{"a":1,"a":2}',b'{"a":NaN}',b'{"a":Infinity}',b'{"a":1e9999}',b'{"a":-1e9999}',b'{',b'\xff',b'']:
            self.output.write_bytes(body)
            with self.subTest(body=body),self.assertRaises((ValueError,UnicodeError)):RECEIPTS.read_receipt(self.output)
        self.output.write_bytes(b'x'*129)
        with patch.object(ARTIFACTS,'MAX_MEMBER_BYTES',128),patch.object(RECEIPTS.os,'open') as opened:
            with self.assertRaises(ValueError):RECEIPTS.read_receipt(self.output)
            opened.assert_not_called()
        self.output.write_text('{"external":true}')
        alias=self.root/'alias.json';alias.symlink_to(self.output)
        with self.assertRaises(ValueError):RECEIPTS.read_receipt(alias)
        special=self.root/'fifo';os.mkfifo(special)
        with self.assertRaises(ValueError):RECEIPTS.read_receipt(special)
        self.assertEqual(RECEIPTS.read_receipt(self.output),{'external':True})
