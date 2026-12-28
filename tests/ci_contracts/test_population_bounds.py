"""Discovery stops at the first excess case and admits transportable populations."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
from bijux_ci.contracts import discovery as D,execution as E,coverage as C


class PopulationBoundsTests(unittest.TestCase):
    def setUp(self):
        owner=ROOT/'artifacts/qualification/population-bounds';owner.mkdir(parents=True,exist_ok=True)
        directory=tempfile.TemporaryDirectory(dir=owner);self.addCleanup(directory.cleanup);self.root=Path(directory.name)

    def observed(self,module,names,cap):
        consumed=[]
        class Case(unittest.TestCase):
            def __init__(self,name):super().__init__('runTest');self.name=name
            def id(self):return self.name
            def runTest(self):pass
        class Lazy(unittest.TestSuite):
            def __iter__(self):
                for name in names:consumed.append(name);yield Case(name)
        class Loader:
            errors=[]
            def discover(self,**kwargs):return Lazy()
        with patch.object(module,'MAX_CASES',cap),patch.object(module,'source_head',return_value='a'*40),              patch.object(module.unittest,'TestLoader',Loader):
            try:
                value=module.discover_cases(self.root) if module is D else module.run_partition(self.root,partition_index=0)
            except ValueError:value=None
        return consumed,value

    def test_both_loader_paths_stop_on_the_first_excess_case(self):
        for module in (D,E):
            with self.subTest(module=module.__name__):
                consumed,value=self.observed(module,['fixture.'+str(i) for i in range(8)],3)
                self.assertEqual(len(consumed),4)
                self.assertTrue(value is None or value['status']=='failed')

    def test_duplicate_identity_stops_before_later_lazy_cases(self):
        for module in (D,E):
            with self.subTest(module=module.__name__):
                consumed,value=self.observed(module,['first','second','first','must-not-visit'],10)
                self.assertEqual(consumed,['first','second','first'])
                self.assertTrue(value is None or value['status']=='failed')

    def test_real_population_scale_remains_admitted_but_long_ids_refuse_early(self):
        ordinary=['fixture.'+str(i)+'.'+('x'*100) for i in range(2361)]
        self.assertEqual(len(C.discovery_record(ordinary,'a'*40)['universe_ids']),2361)
        long=['fixture.'+str(i)+'.'+('é'*4080) for i in range(800)]
        with self.assertRaises(ValueError):C.discovery_record(long,'a'*40)
        for module in (D,E):
            with self.subTest(module=module.__name__):
                consumed,value=self.observed(module,long,100000)
                self.assertLess(len(consumed),len(long))
                self.assertTrue(value is None or value['status']=='failed')
