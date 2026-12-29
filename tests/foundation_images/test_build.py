"""Represented build sequencing with real local Git admission; no image builds."""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import build as MODULE, contracts, evidence


class BuildTests(unittest.TestCase):
    def setUp(self):
        directory = ROOT / 'artifacts/foundation-images/build-controls';directory.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=directory);self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / 'source';self.root.mkdir()
        (self.root / 'LICENSE').write_text('MIT fixture licence\n');(self.root / 'NOTICE').write_text('fixture notice\n')
        (self.root / 'source.py').write_text('source = True\n');(self.root / '.gitignore').write_text('artifacts/\nsitecustomize.py\n')
        self.git('init', '--quiet');self.git('remote', 'add', 'origin', 'https://github.com/bijux/bijux-std.git')
        self.git('add', 'LICENSE', 'NOTICE', 'source.py', '.gitignore');self.git('commit', '--quiet', '-m', 'fixture: bind immutable image source')
        self.revision = self.git('rev-parse', 'HEAD').decode().strip()
        self.request = self.request_for('bijux/bijux-std')
        self.output = self.root / 'artifacts/platform-build'
        self.digest = 'sha256:' + 'b' * 64;self.leaf = 'sha256:' + 'c' * 64
        self.configuration = 'sha256:' + 'e' * 64
        self.calls = [];self.environments = [];self.metadata_digest = self.digest
        self.which = patch.object(MODULE.shutil, 'which', return_value='/qualified/docker');self.which.start();self.addCleanup(self.which.stop)
        self.extract_original = MODULE.layout.extract
        self.extract_patch = patch.object(MODULE.layout, 'extract', side_effect=self.extract)
        self.extract_patch.start();self.addCleanup(self.extract_patch.stop)
        self.graph_patch = patch.object(MODULE.oci, 'inspect_layout', side_effect=self.graph)
        self.graph_patch.start();self.addCleanup(self.graph_patch.stop)
        self.qualifier_patch = patch.object(MODULE.qualification, 'qualify_layout', side_effect=self.qualify)
        self.qualifier_patch.start();self.addCleanup(self.qualifier_patch.stop)
        self.payload_patch = patch.object(MODULE.payload, 'observe', return_value={'status': 'observed', 'sbom': {'bomFormat': 'CycloneDX', 'components': []}})
        self.payload_patch.start();self.addCleanup(self.payload_patch.stop)
        self.load_patch = patch.object(MODULE.local_image, 'load', side_effect=self.load)
        self.load_patch.start();self.addCleanup(self.load_patch.stop)

    def git(self, *arguments):
        env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
        result = subprocess.run(['git', '-c', 'core.hooksPath=' + os.devnull, '-c', 'core.fsmonitor=false',
            '-c', 'init.templateDir=' + os.devnull, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
            '-C', str(self.root), *arguments], env=env, capture_output=True, check=True)
        return result.stdout

    def request_for(self, repository):
        raw = {key: '' for key in contracts.FIELDS}
        raw.update(operation='candidate', accepted_commit=self.revision, release_tag='v0.1.0')
        return contracts.inputs(raw, repository)

    def version(self):
        return {'version': '0.1.0', 'digest_kind': 'consumer-implementation' if self.request['profile'] == 'standards' else 'consumer-source',
                'content_sha256': 'd' * 64, 'interface': {'schema_version': 1, 'commands': sorted(MODULE.qualification.HOST_COMMANDS)
                  if self.request['profile'] == 'standards' else ['version', 'validate', 'compare']}}

    def context(self, argv):
        if '--output' in argv:
            output = Path(argv[argv.index('--output') + 1]);output.mkdir()
            (output / 'Dockerfile').write_text('FROM pinned-fixture\n')
            source = output / 'source';source.mkdir()
            for name in ('LICENSE', 'NOTICE', 'source.py', '.gitignore'):
                shutil.copyfile(self.root / name, source / name)
            shutil.copytree(self.root / '.git', source / '.git')
        else:
            archive = Path(argv[argv.index('--archive') + 1])
            with tarfile.open(archive, 'w') as bundle:
                body = b'FROM pinned-IaC-fixture\n';info = tarfile.TarInfo('Dockerfile');info.size = len(body);bundle.addfile(info, io.BytesIO(body))

    def runner(self, argv, *, cwd, env, timeout):
        self.calls.append(list(argv));self.environments.append(env)
        self.assertEqual(cwd, self.root);self.assertGreater(timeout, 0)
        if argv[0] == '/qualified/docker':
            if argv[1:] == ['--version']:return b'Docker version qualified-fixture', b'', 0
            if argv[1:] == ['buildx', 'version']:return b'Buildx qualified-fixture', b'', 0
            if argv[1:3] == ['buildx', 'create']:
                return (argv[argv.index('--name') + 1] + '\n').encode(), b'', 0
            if argv[1:3] == ['buildx', 'inspect']:
                return ('Name: '+argv[3]+'\nDriver: docker-container\nNodes:\n').encode(), b'', 0
            if argv[1:3] == ['buildx', 'rm']:return b'', b'', 0
            if argv[1:3] == ['buildx', 'build']:
                Path(argv[argv.index('--metadata-file') + 1]).write_bytes(evidence.canonical({'containerimage.digest': self.metadata_digest}))
                output = argv[argv.index('--output') + 1].split('dest=', 1)[1];Path(output).write_bytes(b'represented OCI transport')
                return b'controlled build completed', b'', 0
            if argv[1] == 'load':return b'controlled load', b'', 0
        if 'images/standards/context.py' in argv or 'scripts.images.consumer_manifest' in argv:
            self.context(argv);return b'{}', b'', 0
        if '-c' in argv:
            command = 'check' if "'check'],embedded_source" in argv[-1] else 'plan'
            return evidence.canonical({'status': 'drift'}), b'', 1 if command == 'check' else 0
        if '-m' in argv and 'scripts.consumer' in argv:
            command = argv[argv.index('scripts.consumer') + 1]
            if command != 'version':return evidence.canonical({'status': 'drifted' if command == 'compare' else 'valid'}), b'', 2 if command == 'compare' else 0
        return evidence.canonical(self.version()), b'', 0

    def extract(self, archive, destination, *, layout_only=True):
        if not layout_only:return self.extract_original(archive, destination, layout_only=False)
        destination = Path(destination);destination.mkdir();(destination / 'index.json').write_text('{}')
        return destination

    def graph(self, root, **kwargs):
        if kwargs['expected_index'] != self.digest:raise ValueError('independent Buildx digest differs from physical graph')
        self.assertEqual(kwargs['expected_platforms'], ['linux/arm64'])
        self.assertFalse(any(argv[1:2] == ['load'] for argv in self.calls if argv[0] == '/qualified/docker'))
        return {'status': 'verified', 'image_digest': self.digest, 'platforms': {
            'linux/arm64': {'manifest_digest': self.leaf, 'configuration_digest': self.configuration}}}

    def load(self, root, graph, platforms, output, *, engine, run):
        self.assertEqual(graph['image_digest'], self.digest);self.assertEqual(platforms, ['linux/arm64'])
        run('load-image', [engine, 'load', '--input', str(output)])
        return {'linux/arm64': self.configuration}

    def qualify(self, root, **kwargs):
        self.assertEqual(kwargs['expected_index'], self.digest)
        self.assertTrue(any(argv[1:2] == ['load'] for argv in self.calls if argv[0] == '/qualified/docker'))
        self.assertEqual(kwargs['execution_images'], {'linux/arm64': self.configuration})
        output = Path(kwargs['output']);output.mkdir();inputs = output / 'input';inputs.mkdir()
        if self.request['profile'] == 'standards':
            for command in ('plan', 'check'):
                value, status = kwargs['source_observe'](command, inputs)
                self.assertEqual(status, 1 if command == 'check' else 0)
        else:
            (inputs / 'snapshot.json').write_bytes(evidence.canonical({'observed_revision': 'e' * 40, 'observed_at': '2026-01-01T00:00:00Z'}))
            for command in ('validate', 'compare'):
                value, status = kwargs['source_observe'](command, inputs)
                self.assertEqual(status, 2 if command == 'compare' else 0)
        result = {'status': 'qualified', 'source_plan_parity_verified': True}
        (output / 'qualification.json').write_bytes(evidence.canonical(result));return result

    def build(self, **changes):
        options = {'source_root': self.root, 'request': self.request, 'platform': 'linux/arm64',
                   'output': self.output, 'run_command': self.runner}
        options.update(changes)
        return MODULE.build_platform(**options)

    def test_one_build_metadata_admission_precedes_load_then_runtime_and_payload(self):
        result = self.build()
        builds = [argv for argv in self.calls if argv[0] == '/qualified/docker' and argv[1:3] == ['buildx', 'build']]
        self.assertEqual(len(builds), 1);self.assertEqual(result['build_invocations'], 1)
        self.assertIn('--network=none', builds[0]);self.assertIn('--provenance=false', builds[0]);self.assertIn('--sbom=false', builds[0])
        self.assertNotIn('--tag', builds[0]);self.assertNotIn('--push', builds[0])
        self.assertEqual(set(result['files']), {'context', 'graph', 'qualification', 'source_version', 'payload', 'sbom'})
        for row in result['files'].values():self.assertTrue((self.output / row['path']).is_file())
        self.assertEqual(result['context_sha256'], result['files']['context']['sha256'])
        self.assertTrue((self.output / 'image.tar').is_file());self.assertTrue((self.output / 'layout').is_dir())
        self.assertFalse(result['final_multi_platform_index_executed']);self.assertFalse(result['native_execution_claim'])
        self.assertFalse(result['registry_publication'])
        with self.assertRaises(ValueError):self.build()
        self.assertEqual(len(builds), 1)

    def test_oci_export_uses_an_owned_builder_when_the_default_driver_is_classic(self):
        original = self.runner
        def classic_driver(argv, **kwargs):
            if argv[1:3] == ['buildx', 'build'] and '--builder' not in argv:
                return b'', b'OCI exporter is not supported for the docker driver', 1
            return original(argv, **kwargs)
        result = self.build(run_command=classic_driver)
        self.assertEqual(result['status'], 'qualified')
        creates = [row for row in self.calls if row[1:3] == ['buildx', 'create']]
        self.assertEqual(len(creates), 1)
        self.assertIn('docker-container', creates[0]);self.assertNotIn('--use', creates[0])

    def test_wrong_builder_digest_refuses_before_load_or_runtime(self):
        self.metadata_digest = 'sha256:' + 'f' * 64
        with self.assertRaisesRegex(ValueError, 'Buildx digest'):self.build()
        self.assertFalse(any(argv[1:2] == ['load'] for argv in self.calls if argv[0] == '/qualified/docker'))
        MODULE.qualification.qualify_layout.assert_not_called();MODULE.payload.observe.assert_not_called()
        self.assertTrue((self.output / 'failure.json').is_file())

    def test_malformed_or_missing_builder_digest_refuses_before_oci_load(self):
        self.metadata_digest = 'latest'
        with self.assertRaises(ValueError):self.build()
        MODULE.oci.inspect_layout.assert_not_called()
        self.assertFalse(any(argv[1:2] == ['load'] for argv in self.calls if argv[0] == '/qualified/docker'))

    def test_build_timeout_never_retries_and_retains_unknown_disposition(self):
        real = self.runner
        def timeout(argv, **kwargs):
            if argv[1:3] == ['buildx', 'build']:
                self.calls.append(argv);raise TimeoutError('controlled client deadline')
            return real(argv, **kwargs)
        with self.assertRaises(TimeoutError):self.build(run_command=timeout)
        failure = json.loads((self.output / 'failure.json').read_bytes())
        self.assertTrue(failure['build_attempted']);self.assertFalse(failure['retry_allowed'])
        self.assertEqual(len([argv for argv in self.calls if argv[1:3] == ['buildx', 'build']]), 1)
        with self.assertRaises(ValueError):self.build(run_command=timeout)

    def test_current_source_version_mismatch_refuses_before_context_or_build(self):
        real = self.version
        self.version = lambda: {**real(), 'version': '0.2.0'}
        with self.assertRaises(ValueError):self.build()
        self.assertFalse(any('images/standards/context.py' in argv or argv[1:3] == ['buildx', 'build'] for argv in self.calls))

    def test_dirty_tracked_staged_and_ignored_source_code_refuse(self):
        (self.root / 'source.py').write_text('changed = True\n')
        with self.assertRaisesRegex(ValueError, 'modified or staged'):self.build()
        self.git('checkout', '--', 'source.py');(self.root / 'source.py').write_text('changed = True\n');self.git('add', 'source.py')
        with self.assertRaisesRegex(ValueError, 'modified or staged'):self.build()
        self.git('reset', '--hard', '--quiet', self.revision);(self.root / 'sitecustomize.py').write_text('untracked shadow module\n')
        with self.assertRaisesRegex(ValueError, 'untracked or ignored'):self.build()
        self.assertEqual(self.calls, [])

    def test_wrong_head_or_foreign_origin_refuses_before_commands(self):
        request = {**self.request, 'source_revision': 'f' * 40}
        with self.assertRaisesRegex(ValueError, 'HEAD differs'):self.build(request=request)
        self.git('remote', 'set-url', 'origin', 'https://example.invalid/foreign.git')
        with self.assertRaisesRegex(ValueError, 'canonical owning origin'):self.build()
        self.assertEqual(self.calls, [])

    def test_output_escape_alias_existing_and_delimiter_refuse(self):
        existing = self.root / 'artifacts/existing';existing.mkdir(parents=True)
        alias = self.root / 'artifacts/alias';alias.symlink_to(existing, target_is_directory=True)
        for output in (self.root / 'elsewhere', existing, alias / 'child', self.root / 'artifacts/comma,name'):
            with self.subTest(output=output), self.assertRaises(ValueError):self.build(output=output)
        self.assertEqual(self.calls, [])

    def test_unknown_profile_promotion_request_and_unavailable_engine_refuse(self):
        with self.assertRaises(ValueError):self.build(request={**self.request, 'operation': 'promote'})
        with self.assertRaises(ValueError):self.build(platform='darwin/arm64')
        with patch.object(MODULE.shutil, 'which', return_value=None), self.assertRaises(ValueError):self.build()
        self.assertEqual(self.calls, [])

    def test_command_environment_does_not_forward_publisher_or_git_credentials(self):
        with patch.dict(os.environ, {'GH_TOKEN': 'fixture-secret', 'GITHUB_TOKEN': 'fixture-secret',
                                    'AWS_SECRET_ACCESS_KEY': 'fixture-secret', 'GIT_DIR': '/untrusted/repository'}):
            self.build()
        self.assertTrue(self.environments)
        for env in self.environments:
            self.assertNotIn('GH_TOKEN', env);self.assertNotIn('GITHUB_TOKEN', env)
            self.assertNotIn('AWS_SECRET_ACCESS_KEY', env);self.assertNotIn('GIT_DIR', env)

    def test_iac_closed_source_command_and_safe_tar_adapter_are_retained(self):
        self.git('remote', 'set-url', 'origin', 'https://github.com/bijux/bijux-iac.git')
        self.request = self.request_for('bijux/bijux-iac')
        result = self.build()
        contexts = [argv for argv in self.calls if 'scripts.images.consumer_manifest' in argv]
        self.assertEqual(contexts[0][:6], ['python3', '-E', '-s', '-B', '-m', 'scripts.images.consumer_manifest'])
        self.assertEqual(result['repository'], 'bijux/bijux-iac')
        self.assertTrue((self.output / 'context/Dockerfile').is_file())

    def test_source_change_during_context_prevents_image_build(self):
        real = self.context
        def changed(argv):
            real(argv)
            (self.root / 'source.py').write_text('changed during context acquisition\n')
        self.context = changed
        with self.assertRaises(ValueError):self.build()
        self.assertFalse(any(argv[1:3] == ['buildx', 'build'] for argv in self.calls))
        self.assertFalse((self.output / 'result.json').exists())

    def test_source_change_during_qualification_prevents_successful_result(self):
        real = self.qualify
        def changed(*args, **kwargs):
            result = real(*args, **kwargs);(self.root / 'source.py').write_text('changed during execution\n');return result
        MODULE.qualification.qualify_layout.side_effect = changed
        with self.assertRaises(ValueError):self.build()
        self.assertFalse((self.output / 'result.json').exists())
        self.assertTrue((self.output / 'failure.json').is_file())

    def test_bounded_local_runner_stops_excess_output_and_deadline(self):
        env = {'PATH': os.environ.get('PATH', '')}
        with patch.object(MODULE, 'MAX_COMMAND_BYTES', 10), self.assertRaises(ValueError):
            MODULE.run_bounded([sys.executable, '-I', '-c', 'print("x"*1000)'], cwd=self.root, env=env, timeout=5)
        with self.assertRaises((ValueError, subprocess.TimeoutExpired)):
            MODULE.run_bounded([sys.executable, '-I', '-c', 'import time;time.sleep(5)'], cwd=self.root, env=env, timeout=0.02)

    def test_native_exact_https_origin_accepts_checkout_suffix_forms_only(self):
        for repository in ('bijux/bijux-std','bijux/bijux-iac'):
            request=self.request_for(repository)
            for suffix in ('','.git'):
                with self.subTest(repository=repository,suffix=suffix):
                    self.git('remote','set-url','origin','https://github.com/'+repository+suffix)
                    self.assertEqual(MODULE.admit_source(self.root,request)['commit'],self.revision)
        for origin in ('https://github.com/other/bijux-std','https://github.com/bijux/bijux-std/',
                       'https://github.com/bijux/bijux-std.git.git','http://github.com/bijux/bijux-std',
                       'https://user@github.com/bijux/bijux-std','https://github.com:443/bijux/bijux-std'):
            self.git('remote','set-url','origin',origin)
            with self.subTest(origin=origin),self.assertRaises(ValueError):MODULE.admit_source(self.root,self.request)
        self.git('remote','set-url','origin','https://github.com/bijux/bijux-std')
        self.git('config','--add','remote.origin.url','https://github.com/bijux/bijux-std.git')
        with self.assertRaises(ValueError):MODULE.admit_source(self.root,self.request)
