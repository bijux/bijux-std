"""Compact native receipts retain independently verified complete case membership."""
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import zipfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
from bijux_ci.contracts import coverage
from bijux_ci.reporting.artifacts import archive_members,MAX_EXPANDED_BYTES
from tests.gitlab_contracts import test_partitions as SUPPORT


class CompactReceiptTests(unittest.TestCase):
    def setUp(self):
        helper=SUPPORT.ContractPartitionTests('test_six_real_partitions_cover_complete_discovery_in_fixture_order')
        helper.setUp();self.addCleanup(helper.doCleanups);self.root=helper.root;self.head=helper.head

    def cli(self,arguments):
        result=subprocess.run([sys.executable,'-B','-m','bijux_ci.contracts.cli',*arguments],cwd=self.root,
            env=dict(os.environ,PYTHONPATH=str(ROOT/'shared/bijux-ci'),PYTHONDONTWRITEBYTECODE='1'),
            capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_actual_compact_cli_cases_survive_archive_and_independent_coverage(self):
        discovery_path=self.root/'artifacts/discovery.json'
        self.cli(['discover','--root',str(self.root),'--compact','--output',str(discovery_path)])
        discovery=json.loads(discovery_path.read_bytes());receipts=[];expanded=0;compact_bytes=0;legacy_bytes=0
        for index in range(3):
            path=self.root/('artifacts/partition-'+str(index)+'.json')
            self.cli(['run','--root',str(self.root),'--partition-index',str(index),'--partition-count','3','--compact','--output',str(path)])
            body=path.read_bytes();receipt=json.loads(body)
            self.assertEqual(receipt['schema_version'],2);self.assertNotIn('universe_ids',receipt)
            self.assertEqual(receipt['universe_count'],len(discovery['universe_ids']))
            archive=io.BytesIO()
            with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as output:output.writestr('unit-results.json',body)
            def reserve(count):
                nonlocal expanded
                expanded+=count;self.assertLessEqual(expanded,MAX_EXPANDED_BYTES)
            received=archive_members(archive.getvalue(),allowed_members={'unit-results.json'},reserve=reserve)
            receipts.append(json.loads(received['files']['unit-results.json']));compact_bytes+=len(body)
            legacy=copy.deepcopy(receipt);legacy.update(schema_version=1,universe_ids=discovery['universe_ids']);legacy.pop('universe_count')
            legacy_bytes+=len((json.dumps(legacy,indent=2)+'\n').encode())
        result=coverage.verify_coverage(receipts,self.head,3,discovery=discovery)
        self.assertEqual(result['executed_cases'],24)
        self.assertLess(compact_bytes,legacy_bytes)
        print(json.dumps({'actual_compact_members_bytes':compact_bytes,'projected_legacy_members_bytes':legacy_bytes,
                          'native_cases':24,'archive_expanded_bytes':expanded}),flush=True)
        altered=copy.deepcopy(receipts);selected=next(row for row in altered if row['executed_ids'])
        removed=selected['executed_ids'].pop();selected['expected_ids'].remove(removed)
        selected['case_results']=[row for row in selected['case_results'] if row['id']!=removed]
        with self.assertRaises(ValueError):coverage.verify_coverage(altered,self.head,3,discovery=discovery)
        for change in [lambda row:row.update(universe_count=True),lambda row:row.update(universe_ids=discovery['universe_ids']),
                       lambda row:row.update(universe_sha256='0'*64)]:
            altered=copy.deepcopy(receipts);change(altered[0])
            with self.assertRaises(ValueError):coverage.verify_coverage(altered,self.head,3,discovery=discovery)
