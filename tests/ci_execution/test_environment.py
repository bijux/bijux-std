"""Candidate children cannot inherit administrative or signing capabilities."""
import importlib
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
environment=importlib.import_module('bijux_ci.execution.environment')


class CandidateEnvironmentTests(unittest.TestCase):
    def test_only_explicit_public_context_survives(self):
        secrets={name:'private-value' for name in ('GH_TOKEN','GITHUB_TOKEN','CI_JOB_TOKEN',
            'BIJUX_GITLAB_READ_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_RUNTIME_TOKEN',
            'AWS_SECRET_ACCESS_KEY','TF_VAR_credential','UV_PYTHON_DOWNLOADS_JSON_URL',
            'BASH_ENV','PYTHONPATH','NODE_OPTIONS','UNRECOGNIZED_SECRET')}
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            original={**secrets,'PATH':'/usr/bin','GITHUB_RUN_ID':'123','HOME':directory,'BIJUX_STD_REPO':'/untrusted/source'}
            actual=environment.candidate_environment(Path(directory),original)
            self.assertEqual(actual['GITHUB_RUN_ID'],'123')
            self.assertEqual(actual['PATH'],'/usr/bin')
            self.assertEqual(actual['EXPECTED_FRONTEND'],'false')
            self.assertNotIn('PLAYWRIGHT_BROWSERS_PATH',actual)
            self.assertEqual(actual['BIJUX_STD_REPO'],str(Path(directory).resolve()))
            self.assertEqual(actual['HOME'],str(Path(directory)/'artifacts/ci/home'))
            self.assertTrue(set(secrets).isdisjoint(actual))
            self.assertTrue(all(str(Path(directory)/'artifacts') in actual[key]
                                for key in ('TMPDIR','PIP_CACHE_DIR','UV_CACHE_DIR','NPM_CONFIG_CACHE')))
            self.assertEqual(original['GH_TOKEN'],'private-value')

    def test_aliased_runtime_storage_is_refused(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            root=Path(directory);(root/'outside').mkdir();(root/'artifacts').symlink_to(root/'outside')
            with self.assertRaises(ValueError):environment.candidate_environment(root,{})
