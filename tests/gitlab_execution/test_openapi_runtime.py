"""Admit real OpenAPI validators only from their separately locked owned runtime."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


class OpenapiRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.execute = runpy.run_path(str(ROOT / 'shared/bijux-gitlab/execute.py'))
        self.assertTrue('bootstrap_contracts_openapi' in self.execute,
                      'Contract bootstrap must provision the real validator runtime')
        sandbox = tempfile.TemporaryDirectory(dir=ROOT / 'artifacts')
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name)
        self.base = self.root / 'artifacts/standalone/bin/python'
        self.base.parent.mkdir(parents=True)
        self.base.write_bytes(b'owned CPython executable fixture')
        self.directory = self.root / 'artifacts/gitlab/contracts/openapi'
        self.python = self.directory / 'bin/python'
        self.lock = self.root / 'shared/bijux-gitlab/runtime/openapi-requirements.lock'
        self.lock.parent.mkdir(parents=True)
        self.lock.write_text('prance==26.7.19.0 --hash=sha256:' + 'a' * 64 + '\n'
            'openapi-spec-validator==0.7.2 --hash=sha256:' + 'b' * 64 + '\n'
            'pyyaml==6.0.3 --hash=sha256:' + 'c' * 64 + '\n')
        self.actual = {'version':[3,14,4], 'implementation':'cpython', 'executable':str(self.python),
            'prefix':str(self.directory), 'base_prefix':str(self.base.parents[1]),
            'packages':{name:{'version':version, 'location':str(self.directory / 'lib/site-packages')}
                        for name,version in (('prance','26.7.19.0'),('openapi-spec-validator','0.7.2'),('pyyaml','6.0.3'))},
            'modules':{name:str(self.directory / 'lib/site-packages' / name / '__init__.py')
                       for name in ('prance','openapi_spec_validator','yaml')}}
        self.missing = None
        self.commands = []
        self.environment = {'PATH':'/contracts/python/bin:/usr/bin', 'PIP_CACHE_DIR':str(self.root / 'artifacts/cache')}
        self.receipt = {'commands':[], 'runtimes':{'standalone_python':{'prefix':str(self.base.parents[1])}}}

    def run_command(self, argv, root, environment, receipt, *, capture=False):
        self.commands.append(argv)
        if argv[:4] == [str(self.base), '-m', 'venv', '--without-pip']:
            self.assertEqual(argv[4:], [str(self.directory)])
            self.python.parent.mkdir(parents=True)
            self.python.symlink_to(self.base)
            return None
        if argv[:3] == ['uv','pip','install']:
            self.assertIn('--require-hashes',argv)
            self.assertIn('--only-binary=:all:',argv)
            self.assertEqual(argv[argv.index('--python') + 1],str(self.python))
            self.assertEqual(argv[argv.index('--requirement') + 1],str(self.lock))
            for name in ('prance','openapi-spec-validator'):
                if name != self.missing:
                    path = self.python.parent / name
                    path.write_text('#!/bin/sh\nexit 0\n')
                    path.chmod(0o755)
            return None
        self.assertEqual(argv[:4], [str(self.python),'-B','-I','-c'])
        return json.dumps(self.actual)

    def bootstrap(self):
        function = self.execute['bootstrap_contracts_openapi']
        with patch.dict(function.__globals__, {'run_command':self.run_command}):
            return function(self.root,self.environment,self.receipt,self.base)

    def test_bootstrap_owns_validator_executables_and_records_exact_lock_identity(self):
        self.bootstrap()
        runtime = self.receipt['runtimes']['contracts_openapi']
        self.assertEqual(runtime['packages'],self.actual['packages'])
        self.assertEqual(runtime['lock_sha256'],hashlib.sha256(self.lock.read_bytes()).hexdigest())
        self.assertEqual(runtime['executable_sha256'],hashlib.sha256(self.base.read_bytes()).hexdigest())
        for name in ('prance','openapi-spec-validator'):
            path = self.python.parent / name
            self.assertEqual(runtime['executables'][name],{'path':str(path),
                'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
        self.assertIn(str(self.python.parent),self.environment['PATH'].split(os.pathsep))

    def test_missing_validator_refuses_before_exposing_runtime_on_path(self):
        for name in ('prance','openapi-spec-validator'):
            with self.subTest(name=name):
                self.missing = name
                with self.assertRaises(ValueError):
                    self.bootstrap()
                self.assertNotIn('contracts_openapi',self.receipt['runtimes'])
                self.assertNotIn(str(self.python.parent),self.environment['PATH'].split(os.pathsep))
                shutil.rmtree(self.directory)

    def test_wrong_python_package_version_or_package_origin_refuses_admission(self):
        changes = ({'version':[3,11,2]}, {'executable':'/usr/bin/python3'}, {'prefix':'/unowned'},
            {'base_prefix':'/usr'}, {'modules':{'prance':'/usr/lib/prance.py'}},
            {'packages':{}}, {'packages':{'prance':{'version':'1.0','location':str(self.directory)}}},
            {'packages':{**self.actual['packages'],'pyyaml':{'version':'6.0.3','location':'/unowned'}}})
        for change in changes:
            with self.subTest(change=change):
                actual = self.actual
                self.actual = {**actual,**change}
                with self.assertRaises(ValueError):
                    self.bootstrap()
                self.assertNotIn('contracts_openapi',self.receipt['runtimes'])
                self.assertNotIn(str(self.python.parent),self.environment['PATH'].split(os.pathsep))
                self.actual = actual
                if self.directory.exists():
                    shutil.rmtree(self.directory)

    def test_contract_python_bootstrap_exposes_the_admitted_validator_runtime(self):
        catalogue = self.root / 'shared/bijux-ci/bijux_ci/contracts/requirements.lock'
        catalogue.parent.mkdir(parents=True)
        catalogue.write_bytes(b'catalogue remains separately locked\n')
        selected = self.root / 'artifacts/gitlab/contracts/python/bin/python'
        def run(argv, *args, **kwargs):
            if argv == ['uv', '--version']:
                return 'uv 0.11.17\n'
            if argv[:4] == [str(self.base), '-B', '-m', 'venv']:
                selected.parent.mkdir(parents=True)
                selected.symlink_to(self.base)
                return None
            if argv[:3] == ['uv', 'pip', 'sync']:
                return None
            if argv[0] == str(selected):
                return json.dumps({'version':[3,14,4], 'implementation':'cpython',
                    'executable':str(selected), 'prefix':str(selected.parents[1]),
                    'base_prefix':str(self.base.parents[1]), 'data_filter':True,
                    'yaml_version':'6.0.3', 'yaml_file':str(selected.parents[1] / 'lib/yaml.py')})
            return self.run_command(argv, *args, **kwargs)
        function = self.execute['bootstrap_contracts_python']
        with patch.dict(function.__globals__, {'run_command':run}):
            result = function(self.root,self.environment,self.receipt,self.base)
        self.assertEqual(result,selected)
        self.assertEqual(self.environment['PATH'].split(os.pathsep)[:2],
                         [str(selected.parent),str(self.python.parent)])
        runtime = self.receipt['runtimes']['contracts_openapi']
        self.assertEqual(set(runtime['executables']),{'prance','openapi-spec-validator'})
        self.assertEqual(runtime['packages'],self.actual['packages'])

    def test_existing_validator_runtime_is_preserved(self):
        self.directory.mkdir(parents=True)
        marker = self.directory / 'owned-input'
        marker.write_bytes(b'preserve existing runtime')
        with self.assertRaises(ValueError):
            self.bootstrap()
        self.assertEqual(marker.read_bytes(),b'preserve existing runtime')
        self.assertEqual(self.commands,[])
