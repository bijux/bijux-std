"""Controlled ORAS responses exercise transport policy, never real registry access."""
import base64
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import registry as MODULE, evidence, promotion
from tests.foundation_images import test_promotion as promotion_fixtures


class RegistryTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'artifacts/foundation-images/registry-controls';parent.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=parent);self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        fixture = promotion_fixtures.PromotionTests();fixture.setUp()
        self.request = fixture.request;self.body = fixture.index_body.encode();self.digest = fixture.digest
        self.target = fixture.target;self.package = self.request['destination']
        self.calls = [];self.qualifications = [];self.tags = b'v0.1.0\nv0.0.1\n';self.tags_status = 0
        self.cp_status = 0;self.root_bodies = [];self.graph_error = False
        self.local_resolve_status = 0
        self.ingest = 'absent'
        self.token = 'fixture-secret-value'
        tool = SimpleNamespace(qualify=self.qualify_tool)
        self.tool_patch = patch.object(MODULE, 'approved_tool', return_value=tool);self.tool_patch.start();self.addCleanup(self.tool_patch.stop)
        self.graph_patch = patch.object(MODULE.oci, 'inspect_layout', side_effect=self.graph);self.graph_patch.start();self.addCleanup(self.graph_patch.stop)
        self.local = self.root / 'local-layout';self.local.mkdir()
        (self.local / 'index.json').write_bytes(self.body)
        (self.local / 'oci-layout').write_bytes(evidence.canonical({'imageLayoutVersion': '1.0.0'}))

    def qualify_tool(self, executable):
        self.qualifications.append(str(executable))
        return {'version': '1.2.3', 'platform': 'linux/amd64', 'runtime_version': 'Version: 1.2.3'}

    def graph(self, directory, **kwargs):
        self.assertEqual(kwargs['expected_index'], self.digest)
        self.assertEqual(kwargs['expected_repository'], self.request['repository'])
        self.assertEqual(kwargs['expected_source'], self.request['source_revision'])
        if self.graph_error:raise ValueError('partial, substituted or foreign executable graph')
        return {'status': 'verified', 'image_digest': self.digest, 'index_json': self.body.decode(),
                'members': {name: {'size': (self.local / name).stat().st_size,
                    'sha256': 'sha256:' + evidence.sha256((self.local / name).read_bytes())}
                    for name in ('index.json', 'oci-layout')},
                'platforms': {name: {'manifest_digest': digest} for name, digest in self.request['platform_manifests'].items()}}

    def runner(self, argv, *, cwd, env, timeout, input_bytes=None):
        self.calls.append({'argv': argv, 'env': env, 'input': input_bytes})
        self.assertEqual(timeout, 180)
        self.assertEqual(env['HOME'], str(cwd));self.assertNotIn('GH_TOKEN', env);self.assertNotIn('DOCKER_CONFIG', env)
        if argv[1] == 'login':
            self.assertEqual(input_bytes, (self.token + '\n').encode())
            config = Path(argv[argv.index('--registry-config') + 1])
            credential = base64.b64encode(('bijux:' + self.token).encode()).decode()
            config.write_text(json.dumps({'auths': {'ghcr.io': {'auth': credential}}}))
            return b'login success', b'', 0
        self.assertIsNone(input_bytes)
        if argv[1:3] == ['repo', 'tags']:
            self.assertEqual(argv[-1], self.package)
            return self.tags, b'simulated403or404' if self.tags_status else b'', self.tags_status
        if argv[1:3] == ['manifest', 'fetch']:
            output = Path(argv[argv.index('--output') + 1])
            output.write_bytes(self.root_bodies.pop(0) if self.root_bodies else self.body)
            return b'', b'', self.local_resolve_status if '--oci-layout' in argv else 0
        if argv[1] == 'cp':
            if '--to-oci-layout' in argv:
                self.assertIn('--from-registry-config', argv)
                self.assertEqual(argv[-2], self.package + '@' + self.digest)
                target = Path(argv[-1].removesuffix(':subject'));target.mkdir()
                (target / 'blobs/sha256').mkdir(parents=True)
                (target / 'blobs/sha256' / self.digest.split(':')[1]).write_bytes(self.body)
                (target / 'index.json').write_bytes(evidence.canonical({'schemaVersion': 2, 'manifests': [{
                    'mediaType': 'application/vnd.oci.image.index.v1+json', 'digest': self.digest,
                    'size': len(self.body)}, *evidence.decode(self.body)['manifests']]}))
                if self.ingest != 'absent':
                    (target / 'ingest').mkdir()
                    if self.ingest == 'unfinished':(target / 'ingest/pending').write_bytes(b'incomplete')
            else:
                self.assertIn('--from-oci-layout', argv);self.assertIn('--to-registry-config', argv)
                self.assertTrue(argv[-2].endswith('@' + self.digest))
            return b'controlledcopy', b'', self.cp_status
        raise AssertionError(argv)

    def registry(self, *, anonymous=False, home=None):
        return MODULE.Registry(self.request, '/approved/oras', self.root / ('public-home' if anonymous else 'private-home') if home is None else home,
            token=None if anonymous else self.token, actor=None if anonymous else 'bijux', run_command=self.runner)

    def test_authenticated_full_tag_catalogue_is_the_only_positive_absence(self):
        self.tags = b'v0.0.1\n'
        registry = self.registry();fact = registry.read(self.root / 'read')
        self.assertEqual(fact, {'schema_version': 1, 'target': self.target, 'authenticated': True,
                              'complete': True, 'state': 'absent', 'digest': None, 'media_type': None, 'body': None})
        self.assertEqual([c['argv'][1] for c in self.calls], ['login', 'repo'])
        promotion.registry_fact(fact, self.request)

    def test_bootstrap_transport_cannot_assign_a_version_even_with_a_callback(self):
        self.request = {**self.request, 'operation': 'bootstrap'}
        registry = self.registry()
        with self.assertRaisesRegex(ValueError, 'digest-only bootstrap'):
            registry.copy_version(self.local, self.digest, registry.target,
                                  expected_before={}, authorize=lambda _: True)
        self.assertFalse(any(call['argv'][1] == 'cp' for call in self.calls))

    def test_403_404_and_other_nonzero_tag_reads_remain_unavailable(self):
        registry = self.registry()
        for status in (1, 3, 125):
            self.tags_status = status
            fact = registry.read(self.root / ('read-' + str(status)))
            self.assertEqual(fact['state'], 'unavailable');self.assertFalse(fact['complete'])
            with self.assertRaises(ValueError):promotion.registry_fact(fact, self.request)

    def test_present_root_requires_complete_pull_and_unchanged_raw_tag(self):
        registry = self.registry();fact = registry.read(self.root / 'read')
        self.assertTrue(fact['complete']);self.assertEqual(fact['digest'], self.digest)
        self.assertEqual([c['argv'][1:3] for c in self.calls[1:]], [['repo', 'tags'], ['manifest', 'fetch'], ['cp', '--from-registry-config'], ['manifest', 'fetch']])
        self.assertEqual(len(self.qualifications), len(self.calls))
        promotion.registry_fact(fact, self.request, require_present=True)

    def test_root_only_or_failed_partial_graph_is_never_complete(self):
        registry = self.registry();self.graph_error = True
        fact = registry.read(self.root / 'partial')
        self.assertEqual(fact['state'], 'present');self.assertFalse(fact['complete'])
        with self.assertRaises(ValueError):promotion.registry_fact(fact, self.request)

    def test_only_empty_ordinary_oras_ingestion_directory_can_be_retired(self):
        registry = self.registry();self.ingest = 'empty'
        fact = registry.read(self.root / 'completed-ingest')
        self.assertTrue(fact['complete'])
        self.assertFalse((self.root / 'completed-ingest/layout/ingest').exists())
        self.ingest = 'unfinished'
        fact = registry.read(self.root / 'unfinished-ingest')
        self.assertFalse(fact['complete'])
        self.assertEqual((self.root / 'unfinished-ingest/layout/ingest/pending').read_bytes(), b'incomplete')

    def test_foreign_tag_digest_is_present_nonaccepting_not_absent(self):
        registry = self.registry();self.body = b'{"foreign":"archive"}'
        fact = registry.read(self.root / 'foreign')
        self.assertEqual(fact['state'], 'present');self.assertFalse(fact['complete']);self.assertIsNone(fact['body'])
        self.assertFalse(any(c['argv'][1] == 'cp' for c in self.calls))

    def test_tag_changed_during_full_pull_cannot_be_accepted(self):
        registry = self.registry();self.root_bodies = [self.body, self.body + b'\n']
        fact = registry.read(self.root / 'changed')
        self.assertFalse(fact['complete'])

    def test_login_secret_is_stdin_only_private_config_not_output_or_environment(self):
        with patch.dict(os.environ, {'GH_TOKEN': 'ambient-credential', 'DOCKER_CONFIG': '/ambient/credentials',
                                    'ORAS_AUTH_TOKEN': 'ambient-credential'}):
            registry = self.registry();registry.read(self.root / 'read')
        self.assertEqual(registry.home.stat().st_mode & 0o777, 0o700)
        self.assertEqual(registry.config.stat().st_mode & 0o777, 0o600)
        for call in self.calls:
            self.assertNotIn(self.token, ' '.join(call['argv']))
            self.assertNotIn(self.token, str(call['env']))
            self.assertNotIn('ORAS_AUTH_TOKEN', call['env'])
        for path in (self.root / 'read').rglob('*'):
            if path.is_file():self.assertNotIn(self.token.encode(), path.read_bytes())
        self.assertEqual(sum(call['input'] is not None for call in self.calls), 1)

    def test_anonymous_absence_cannot_authorize_and_public_pull_has_no_token(self):
        registry = self.registry(anonymous=True);self.tags = b''
        fact = registry.read(self.root / 'anonymous-read')
        self.assertFalse(fact['authenticated']);self.assertEqual(fact['state'], 'unavailable')
        with self.assertRaises(ValueError):promotion.registry_fact(fact, self.request)
        report = registry.public_pull(self.root / 'anonymous-pull', self.digest)
        self.assertFalse(report['authenticated']);self.assertFalse(report['execution_performed'])
        self.assertTrue(report['complete']);self.assertTrue(all(call['input'] is None for call in self.calls))
        self.assertFalse(any(call['argv'][1] == 'login' for call in self.calls))

    def test_authenticated_instance_cannot_impersonate_fresh_anonymous_pull(self):
        registry = self.registry()
        with self.assertRaises(ValueError):registry.public_pull(self.root / 'public', self.digest)

    def test_content_upload_only_addresses_digest_then_verifies_full_remote_graph(self):
        registry = self.registry();authorizations = []
        def authorize(descriptor):authorizations.append(descriptor);return True
        self.assertTrue(registry.copy_content(self.local, self.digest, authorize=authorize))
        uploads = [call['argv'] for call in self.calls if '--from-oci-layout' in call['argv']]
        self.assertEqual(uploads[0][-1], self.package + '@' + self.digest)
        self.assertNotEqual(uploads[0][-1], self.target)
        self.assertEqual(len(authorizations), 2)
        self.assertFalse(any(call['argv'][1:3] == ['repo', 'tags'] for call in self.calls))
        with self.assertRaises(ValueError):registry.copy_content(self.local, self.digest, authorize=authorize)

    def test_version_copy_requires_fresh_positive_absence_and_live_claim(self):
        registry = self.registry();self.tags = b'v0.0.1\n'
        before = registry._fact('absent', complete=True);authorizations = []
        def authorize(descriptor):authorizations.append(descriptor);return True
        self.assertTrue(registry.copy_version(self.local, self.digest, self.target, expected_before=before, authorize=authorize))
        uploads = [call['argv'] for call in self.calls if '--from-oci-layout' in call['argv']]
        self.assertEqual(len(uploads), 1);self.assertEqual(uploads[0][-1], self.target)
        self.assertEqual(len(authorizations), 2)
        self.assertFalse(any(flag in uploads[0] for flag in ('--force', '--recursive', '--latest')))

    def test_existing_conflicted_or_unavailable_slot_prevents_version_upload(self):
        registry = self.registry();before = registry._fact('absent', complete=True)
        with self.assertRaises(ValueError):registry.copy_version(self.local, self.digest, self.target, expected_before=before, authorize=lambda _: True)
        self.tags_status = 1
        with self.assertRaises(ValueError):registry.copy_version(self.local, self.digest, self.target, expected_before=before, authorize=lambda _: True)
        self.assertFalse(any('--from-oci-layout' in call['argv'] for call in self.calls))

    def test_authorization_must_be_exact_true_and_is_refreshed_before_upload(self):
        registry = self.registry()
        for value in (False, None, 1):
            with self.assertRaises(ValueError):registry.copy_content(self.local, self.digest, authorize=lambda _: value)
        count = []
        def changed(_):count.append(None);return len(count) == 1
        with self.assertRaises(ValueError):registry.copy_content(self.local, self.digest, authorize=changed)
        self.assertFalse(any('--from-oci-layout' in call['argv'] for call in self.calls))

    def test_partial_copy_or_exception_is_unknown_and_never_automatically_retried(self):
        registry = self.registry();self.cp_status = 1
        with self.assertRaises(ValueError):registry.copy_content(self.local, self.digest, authorize=lambda _: True)
        self.assertEqual(json.loads((registry.home / 'copy-content.json').read_bytes())['state'], 'unknown')
        self.cp_status = 0
        with self.assertRaises(ValueError):registry.copy_content(self.local, self.digest, authorize=lambda _: True)
        self.assertEqual(len([call for call in self.calls if '--from-oci-layout' in call['argv']]), 1)

    def test_actual_tool_source_resolution_must_succeed_before_protected_copy(self):
        registry = self.registry();self.local_resolve_status = 1
        with self.assertRaises(ValueError):registry.copy_content(self.local, self.digest, authorize=lambda _: True)
        self.assertFalse(any('--from-oci-layout' in call['argv'] for call in self.calls))
        failure,commands = registry.failure_diagnostics(ValueError('opaque'))
        self.assertEqual(failure['stage'], 'local-source-resolution')
        self.assertEqual(failure['outcome'], 'not-attempted');self.assertFalse(failure['command_started'])
        self.assertEqual(commands['commands'][-1]['operation'], 'resolve-local-source')
        self.assertEqual(commands['commands'][-1]['exit_status'], 1)

    def test_copy_exception_and_unconfirmed_content_readback_remain_unknown(self):
        registry = self.registry();real = self.runner
        def uncertain(argv, **kwargs):
            if '--from-oci-layout' in argv:raise TimeoutError('opaque credential-bearing provider diagnostic')
            return real(argv, **kwargs)
        registry._runner = uncertain
        with self.assertRaisesRegex(ValueError, 'outcome is unconfirmed'):
            registry.copy_content(self.local, self.digest, authorize=lambda _: True)
        state = json.loads((registry.home / 'copy-content.json').read_bytes())
        self.assertEqual(state['state'], 'unknown');self.assertEqual(state['error_kind'], 'TimeoutError')
        self.assertNotIn('diagnostic', str(state))
        registry = self.registry(home=self.root / 'another-private-home')
        def partial(argv, **kwargs):
            result = real(argv, **kwargs)
            if '--from-oci-layout' in argv:self.graph_error = True
            return result
        registry._runner = partial
        with self.assertRaises(ValueError):registry.copy_content(self.local, self.digest, authorize=lambda _: True)
        self.assertEqual(json.loads((registry.home / 'copy-content.json').read_bytes())['state'], 'unknown')

    def test_failed_admission_is_distinguished_from_a_started_unknown_copy_without_raw_errors(self):
        registry = self.registry();count = []
        def refuse_final(_):
            count.append(None)
            if len(count) > 1:raise ValueError(self.token + ' reflected signed URL')
            return True
        with self.assertRaises(ValueError):registry.copy_content(self.local, self.digest, authorize=refuse_final)
        failure,commands = registry.failure_diagnostics(ValueError(self.token))
        self.assertEqual(failure['stage'], 'copy-source-admission')
        self.assertFalse(failure['command_started']);self.assertEqual(failure['outcome'], 'not-attempted')
        self.assertFalse(failure['retry_authorized'])
        self.assertNotIn(self.token, json.dumps([failure,commands]))
        registry = self.registry(home=self.root / 'failed-command-home');self.cp_status = 23
        with self.assertRaises(ValueError):registry.copy_content(self.local, self.digest, authorize=lambda _: True)
        failure,commands = registry.failure_diagnostics(ValueError('provider reflected ' + self.token))
        self.assertTrue(failure['command_started']);self.assertEqual(failure['outcome'], 'unknown')
        self.assertEqual(commands['commands'][-1]['exit_status'], 23)
        self.assertNotIn(self.token, json.dumps([failure,commands]))

    def test_local_layout_mutation_after_initial_admission_refuses_before_copy(self):
        registry = self.registry();count = []
        def changed(_):
            count.append(None)
            self.graph_error = True
            return True
        with self.assertRaises(ValueError):registry.copy_content(self.local, self.digest, authorize=changed)
        self.assertFalse(any('--from-oci-layout' in call['argv'] for call in self.calls))

    def test_foreign_target_unavailable_absence_or_borrowed_digest_refuse(self):
        registry = self.registry();before = registry._fact('absent', complete=True)
        for target in (self.package + ':latest', 'ghcr.io/bijux/bijux-cli:v0.1.0'):
            with self.assertRaises(ValueError):registry.copy_version(self.local, self.digest, target, expected_before=before, authorize=lambda _: True)
        with self.assertRaises(ValueError):registry.copy_content(self.local, 'sha256:' + 'f' * 64, authorize=lambda _: True)
        with self.assertRaises(ValueError):registry.copy_version(self.local, self.digest, self.target, expected_before=registry._fact(), authorize=lambda _: True)
        self.assertFalse(any('--from-oci-layout' in call['argv'] for call in self.calls))

    def test_private_home_alias_output_overlap_and_oversized_token_refuse(self):
        existing = self.root / 'existing';existing.mkdir();alias = self.root / 'alias';alias.symlink_to(existing, target_is_directory=True)
        with self.assertRaises(ValueError):self.registry(home=alias / 'private')
        registry = self.registry()
        with self.assertRaises(ValueError):registry.read(registry.home / 'upload')
        with self.assertRaises(ValueError):registry.read(self.root)
        with self.assertRaises(ValueError):MODULE.Registry(self.request, '/approved/oras', self.root / 'too-large', token='x' * 32769, actor='bijux', run_command=self.runner)

    def test_default_runner_bounds_stdin_output_and_deadline_without_registry_access(self):
        env = {'PATH': os.environ.get('PATH', '')}
        stdout, stderr, status = MODULE.run_bounded([sys.executable, '-I', '-c',
            'import sys; print(len(sys.stdin.buffer.read()))'], cwd=self.root, env=env, timeout=5, input_bytes=b'x' * 32768)
        self.assertEqual((stdout, stderr, status), (b'32768\n', b'', 0))
        with patch.object(MODULE, 'MAX_OUTPUT', 10), self.assertRaises(ValueError):
            MODULE.run_bounded([sys.executable, '-I', '-c', 'print("x"*1000)'], cwd=self.root, env=env, timeout=5)
        with self.assertRaises((ValueError, __import__('subprocess').TimeoutExpired)):
            MODULE.run_bounded([sys.executable, '-I', '-c', 'import time;time.sleep(5)'], cwd=self.root, env=env, timeout=0.02)

    def test_tool_is_qualified_before_every_exec_and_tampering_blocks_transport(self):
        registry = self.registry();before = len(self.calls)
        MODULE.approved_tool.return_value.qualify = lambda _: (_ for _ in ()).throw(ValueError('approved ELF digest mismatch'))
        fact = registry.read(self.root / 'refused')
        self.assertEqual(fact['state'], 'unavailable');self.assertEqual(len(self.calls), before)
