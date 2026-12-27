"""Locked inputs and verified cache bytes cannot be replaced by version labels."""
import copy
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
BOOTSTRAP=importlib.import_module('bijux_ci.runtime.bootstrap')


class RuntimeSupplyTests(unittest.TestCase):
    def test_supply_uses_no_gitlab_and_retains_exact_accepted_language_versions(self):
        lock=BOOTSTRAP.read_lock()
        self.assertNotIn('gitlab',json.dumps(lock).lower())
        self.assertEqual({name:row['version'] for name,row in lock['tools'].items()},
                         dict(node='24.21.0',uv='0.11.17',ruby='3.3.12',python='3.14.4'))
        self.assertEqual((ROOT/'shared/bijux-ci/bijux_ci/runtime/openapi-requirements.lock').read_bytes(),
                         (ROOT/'shared/bijux-gitlab/runtime/openapi-requirements.lock').read_bytes())

    def test_frozen_base_plus_locked_overlay_matches_complete_native_population(self):
        base=(ROOT/'tests/ci_runtime/fixtures/base-packages.txt').read_bytes()
        lock=BOOTSTRAP.read_lock()
        self.assertEqual(hashlib.sha256(base).hexdigest(),lock['base_packages_sha256'])
        expected=BOOTSTRAP.expected_inventory(base,lock['packages'])
        self.assertEqual(hashlib.sha256(expected).hexdigest(),lock['installed_packages_sha256'])
        self.assertEqual(BOOTSTRAP.expected_inventory(b'package-z=1\npackage=1\n',[]),
                         b'package-z=1\npackage=1\n')

    def test_mutated_base_runtime_version_hash_origin_or_duplicate_member_refuses(self):
        original=BOOTSTRAP.read_lock()
        for mutation in ('base','platform','version','hash','origin','duplicate'):
            row=copy.deepcopy(original)
            if mutation=='base':row['base_image']='registry.gitlab.com/unaccepted@sha256:'+'a'*64
            elif mutation=='platform':row['platform']='linux/arm64'
            elif mutation=='version':row['tools']['node']['version']='24.20.0'
            elif mutation=='hash':row['tools']['python']['executable_sha256']='missing'
            elif mutation=='origin':row['tools']['uv']['url']='https://registry.gitlab.com/uv.tar.gz'
            else:row['packages'].append(row['packages'][0])
            with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
                path=Path(directory)/'supply.lock.json';path.write_text(json.dumps(row))
                with self.subTest(mutation=mutation),self.assertRaises(ValueError):BOOTSTRAP.read_lock(path)

    def test_offline_missing_or_poisoned_cache_never_becomes_acceptance(self):
        data=b'locked public bytes';row=dict(file='runtime.tar.gz',sha256=hashlib.sha256(data).hexdigest())
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            cache=Path(directory)
            with self.assertRaises(ValueError):BOOTSTRAP.member(row,cache,offline=True)
            target=cache/row['file'];target.write_bytes(data)
            self.assertEqual(BOOTSTRAP.member(row,cache,offline=True),target)
            target.write_bytes(b'poisoned cache')
            with self.assertRaises(ValueError):BOOTSTRAP.member(row,cache,offline=True)
            self.assertEqual(target.read_bytes(),b'poisoned cache')

    def test_ruby_loader_excludes_ambient_paths_and_binds_its_complete_tree(self):
        row=BOOTSTRAP.read_lock()['tools']['ruby']
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            destination=Path(directory);(destination/'library.so').write_bytes(b'approved library')
            before=BOOTSTRAP.tool_tree_digest(destination)
            with patch.dict(BOOTSTRAP.os.environ,LD_LIBRARY_PATH='/untrusted',RUBYLIB='/untrusted',RUBYOPT='-runtrusted'):
                environment=BOOTSTRAP.tool_environment('ruby',destination,row)
            self.assertNotIn('/untrusted',json.dumps(environment))
            self.assertEqual(environment['LD_LIBRARY_PATH'],str(destination/'x64/lib'))
            self.assertEqual(environment['RUBYOPT'],'--disable-gems')
            (destination/'library.so').write_bytes(b'poisoned library')
            self.assertNotEqual(BOOTSTRAP.tool_tree_digest(destination),before)

    def test_aliased_cache_and_nonpublic_redirects_are_refused(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            root=Path(directory);(root/'outside').mkdir();(root/'alias').symlink_to(root/'outside')
            with self.assertRaises(ValueError):BOOTSTRAP.ordinary(root/'alias/member',root)
        for url in ('http://github.com/asset','https://github.com.example.invalid/asset',
                    'https://registry.gitlab.com/asset','https://secret@github.com/asset'):
            with self.subTest(url=url),self.assertRaises(ValueError):
                BOOTSTRAP.PublicRedirect().redirect_request(None,None,302,'',{},url)
