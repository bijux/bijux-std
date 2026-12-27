"""Exercise independent discovery in fresh candidate processes."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]


class DiscoveryExecutionTests(unittest.TestCase):
    def setUp(self):
        sandbox=tempfile.TemporaryDirectory(dir=ROOT/'artifacts')
        self.addCleanup(sandbox.cleanup)
        self.root=Path(sandbox.name)
        (self.root/'tests').mkdir()
        (self.root/'.gitignore').write_text('artifacts/\n__pycache__/\n')
        self.source=self.root/'tests/test_population.py'
        self.source.write_text('import unittest\nclass Cases(unittest.TestCase):\n def test_case(self):raise AssertionError("discovery must not execute")\n')
        self.git('init','-q'); self.commit()

    def git(self,*args):
        return subprocess.check_output(['git','-C',str(self.root),*args],text=True).strip()

    def commit(self):
        self.git('add','.gitignore','tests')
        self.git('-c','user.name=Bijux tests','-c','user.email=tests@example.invalid',
                 'commit','-qm','test(ci): define independent discovery population')

    def discover(self):
        output=self.root/'artifacts/discovery.json'
        result=subprocess.run([sys.executable,'-B','-m','bijux_ci.contracts.cli','discover',
            '--root',str(self.root),'--output',str(output)],cwd=self.root,
            env={**os.environ,'PYTHONPATH':str(ROOT/'shared/bijux-ci'),'PYTHONDONTWRITEBYTECODE':'1'},
            text=True,capture_output=True)
        return result,json.loads(output.read_bytes())

    def test_discovery_imports_complete_population_without_running_tests(self):
        result,record=self.discover()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(record['universe_ids'],['test_population.Cases.test_case'])
        self.assertEqual(record['source_head'],self.git('rev-parse','HEAD'))
        self.assertEqual(record['status'],'passed')

    def test_dirty_candidate_cannot_supply_a_discovery_record(self):
        self.source.write_text(self.source.read_text()+'\n')
        result,record=self.discover()
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(record['status'],'failed')

    def test_import_errors_and_duplicate_population_fail(self):
        for source in ('raise RuntimeError("missing discovery owner")\n',
                'import unittest\nclass Cases(unittest.TestCase):\n def test_case(self):pass\ndef load_tests(loader,tests,pattern):\n return unittest.TestSuite([Cases("test_case"),Cases("test_case")])\n'):
            with self.subTest(source=source):
                self.source.write_text(source);self.commit()
                result,record=self.discover()
                self.assertNotEqual(result.returncode,0)
                self.assertEqual(record['status'],'failed')
                (self.root/'artifacts/discovery.json').unlink()
