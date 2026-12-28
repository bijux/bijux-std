"""Fixed provider denial must be real and precede unchanged production commands."""
from __future__ import annotations

from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-ci'))
from bijux_ci.runtime import isolation, compatibility


class ProviderIsolationTests(unittest.TestCase):
    def fixture(self):
        owner = ROOT / 'artifacts/tests/provider-isolation'
        owner.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=owner)
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        hosts = root / 'hosts'
        hosts.write_text('127.0.0.1 localhost\n')
        return root, hosts

    def admitted(self, root, hosts, *, addresses=('127.0.0.1',), available=False, git_exit=128):
        with ExitStack() as stack:
            stack.enter_context(patch.object(isolation.sys, 'platform', 'linux'))
            stack.enter_context(patch.dict(os.environ, {}, clear=True))
            stack.enter_context(patch.object(isolation.socket, 'getaddrinfo', return_value=[(2, 1, 6, '', (ip, 443)) for ip in addresses]))
            stack.enter_context(patch.object(isolation.socket, 'create_connection', side_effect=None if available else ConnectionRefusedError()))
            query = stack.enter_context(patch.object(isolation.subprocess, 'run', return_value=subprocess.CompletedProcess([], git_exit, b'', b'')))
            result = isolation.block(root, hosts)
        return result, query

    def test_fixed_hosts_and_failed_git_query_produce_a_precise_container_only_receipt(self):
        root, hosts = self.fixture()
        result, query = self.admitted(root, hosts)
        self.assertEqual(result['status'], 'unavailable')
        self.assertFalse(result['provider_settings_changed'])
        self.assertEqual([row['host'] for row in result['hosts']], list(isolation.HOSTS))
        self.assertIn('127.0.0.1 gitlab.com registry.gitlab.com altssh.gitlab.com', hosts.read_text())
        argv = query.call_args.args[0]
        self.assertEqual(argv[-2:], ['https://gitlab.com/bijux-oss/bijux-std.git', 'HEAD'])
        self.assertNotIn('GH_TOKEN', query.call_args.kwargs['env'])
        self.assertEqual(json.loads((root / 'artifacts/ci/runtime/gitlab-unavailable.json').read_text()), result)
        with self.assertRaisesRegex(ValueError, 'Preserve previous'):
            self.admitted(root, hosts)

    def test_proxy_alias_and_conflicting_mapping_refuse_before_hosts_mutation(self):
        for kind in ('proxy', 'alias', 'conflict'):
            root, hosts = self.fixture()
            if kind == 'alias':
                alias = root / 'hosts-link'
                alias.symlink_to(hosts)
                candidate = alias
            else:
                candidate = hosts
            if kind == 'conflict':
                hosts.write_text('192.0.2.1 gitlab.com\n')
            original = hosts.read_bytes()
            with patch.object(isolation.sys, 'platform', 'linux'), patch.dict(os.environ, {}, clear=True):
                if kind == 'proxy':
                    os.environ['HTTPS_PROXY'] = 'http://inert.invalid'
                with self.subTest(kind=kind), self.assertRaises(ValueError):
                    isolation.block(root, candidate)
            self.assertEqual(hosts.read_bytes(), original)

    def test_public_resolution_available_connection_or_successful_git_query_cannot_claim_denial(self):
        for changed in ({'addresses': ('192.0.2.1',)}, {'available': True}, {'git_exit': 0}):
            root, hosts = self.fixture()
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.admitted(root, hosts, **changed)
            self.assertFalse((root / 'artifacts/ci/runtime/gitlab-unavailable.json').exists())

    def test_consumer_child_environment_excludes_native_identity_tokens_and_source_overrides(self):
        root, _ = self.fixture()
        with patch.dict(os.environ, PATH='/usr/bin', GH_TOKEN='inert-token', GITHUB_TOKEN='inert-token',
                        ACTIONS_RUNTIME_TOKEN='inert-token', GITHUB_REPOSITORY='bijux/bijux-std',
                        BIJUX_STD_REPO='/inert-override', PYTHONPATH='/inert-override',
                        GIT_DIR='/inert-override', HTTPS_PROXY='http://inert.invalid'):
            environment = compatibility.environment(root)
        self.assertNotIn('inert', json.dumps(environment))
        self.assertEqual(environment['PYTHONDONTWRITEBYTECODE'], '1')
        self.assertTrue(Path(environment['HOME']).is_relative_to(root / 'artifacts'))
        self.assertEqual(compatibility.REPOSITORY, 'https://github.com/bijux/bijux-iac.git')
        self.assertEqual(len(compatibility.REVISION), 40)

    def test_consumer_run_refuses_missing_denial_and_existing_evidence_before_transport(self):
        root, _ = self.fixture()
        with patch.object(compatibility.subprocess, 'run') as run:
            with self.assertRaises(FileNotFoundError):
                compatibility.run(root)
            owner = root / 'artifacts/ci/consumer-compatibility'
            owner.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, 'Preserve previous'):
                compatibility.run(root)
        run.assert_not_called()
