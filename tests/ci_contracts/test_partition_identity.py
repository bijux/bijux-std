"""One physical layout snapshot binds assignment, digest and complete coverage."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
from bijux_ci.contracts import partitioning as P,coverage as C


class PartitionIdentityTests(unittest.TestCase):
    def setUp(self):
        owner=ROOT/'artifacts/qualification/partition-identity';owner.mkdir(parents=True,exist_ok=True)
        directory=tempfile.TemporaryDirectory(dir=owner);self.addCleanup(directory.cleanup)
        self.root=Path(directory.name);self.layout=self.root/'layout.json'
        self.content={'schema_version':1,'partition_count':6,'assignments':{'fixture.case':[0,0]}}
        self.layout.write_text(json.dumps(self.content))
        for module in (P,C):
            patcher=patch.object(module,'__file__',str(self.root/(module.__name__.rsplit('.',1)[1]+'.py')))
            patcher.start();self.addCleanup(patcher.stop)
        if hasattr(P.measured_layout,'cache_clear'):P.measured_layout.cache_clear();self.addCleanup(P.measured_layout.cache_clear)

    def test_replacing_valid_layout_never_combines_new_digest_with_old_assignment(self):
        first=C.layout_digest();self.assertEqual(P.assigned_partition('fixture.case'),0)
        self.content['assignments']['fixture.case'][0]=1
        self.layout.write_text(json.dumps(self.content))
        second=C.layout_digest()
        self.assertNotEqual(first,second)
        self.assertEqual(second,hashlib.sha256(self.layout.read_bytes()).hexdigest())
        self.assertEqual(P.assigned_partition('fixture.case'),1)

    def receipts(self,count):
        ids=['unknown.case.'+str(i) for i in range(25)];source='a'*40
        discovery=C.discovery_record(ids,source);receipts=[]
        for index in range(count):
            expected=[name for name in ids if P.assigned_partition(name,count)==index]
            receipts.append({'schema_version':1,'status':'passed','partition_index':index,'partition_count':count,
                'source_head':source,'layout_sha256':discovery['layout_sha256'],'universe_ids':ids,
                'universe_sha256':P.universe_digest(ids),'expected_ids':expected,'executed_ids':expected,
                'case_results':[{'id':name,'status':'passed','duration_ns':0} for name in expected],
                **{key:[] for key in ('failures','errors','skips','expected_failures','unexpected_successes','discovery_errors')}})
        return source,discovery,receipts

    def test_complete_universe_assignment_is_linear_and_shuffled_decisions_identical(self):
        for count in (1,6,64):
            source,discovery,receipts=self.receipts(count)
            with self.subTest(count=count),patch.object(C,'assigned_partition',wraps=P.assigned_partition) as assigned:
                first=C.verify_coverage(receipts,source,count,discovery=discovery)
                self.assertEqual(assigned.call_count,25)
            second=C.verify_coverage(list(reversed(receipts)),source,count,discovery=discovery)
            self.assertEqual(json.dumps(first,sort_keys=True),json.dumps(second,sort_keys=True))
            with self.assertRaises(ValueError):C.verify_coverage(receipts[:-1],source,count,discovery=discovery)

    def test_alternate_declaration_counts_drive_assignment_and_discovery(self):
        for count in (5,7):
            self.content.update(partition_count=count,assignments={'fixture.case':[count-1,0]})
            self.layout.write_text(json.dumps(self.content))
            with self.subTest(count=count):
                self.assertEqual(P.configured_partitions(),count)
                self.assertEqual(P.assigned_partition('fixture.case'),count-1)
                source,discovery,receipts=self.receipts(count)
                self.assertEqual(C.verify_coverage(receipts,source,count,discovery=discovery)['partition_count'],count)

    def test_duplicate_layout_keys_and_missing_or_aliased_bytes_refuse(self):
        self.layout.write_text('{"schema_version":1,"partition_count":6,"partition_count":6,"assignments":{"case":[0,0]}}')
        with self.assertRaises(ValueError):P.measured_layout()
        self.layout.unlink();self.layout.symlink_to(self.root/'missing')
        with self.assertRaises(ValueError):P.measured_layout()
