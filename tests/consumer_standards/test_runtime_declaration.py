"""The image selection and the old SHA contract have one reviewed ownership plan."""
import copy
import contextlib
import io
import json
from pathlib import Path
from unittest.mock import patch

from .fixtures import ConsumerFixture
from . import test_cli
from .test_runtime_resolution import release
from consumer import ConsumerError, cli, declaration, ownership, source
from consumer.runtime import engine, resolver


class RuntimeDeclarationTests(ConsumerFixture):
    call = test_cli.CliTests.call

    def setUp(self):
        super().setUp()
        self.row = release(state='local-candidate')
        self.row['reference']['source_revision'] = self.revision
        self.row['producer']['source_revision'] = self.revision
        self.catalogue = self.base / 'candidate.json'
        self.catalogue.write_text(json.dumps({'schema_version': 1, 'releases': [self.row]}))
        self.image_value = {'schema': 3, 'selection': self.value,
                            'runtimes': {'standards': self.row['reference']}}

    def test_one_declaration_resolves_from_all_product_roots_without_writes_or_engine(self):
        self.write_declaration(self.image_value)
        for filename, body in [('pyproject.toml', '[project]\nname="arbitrary"\n'),
                               ('Cargo.toml', '[workspace]\nmembers=[]\n'),
                               ('package.json', '{"name":"arbitrary"}')]:
            (self.root / filename).write_text(body)
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        status, result = self.call('resolve', '--candidate-catalogue', str(self.catalogue))
        self.assertEqual(status, 0)
        self.assertFalse(result['execution_authorized'])
        self.assertEqual(result['reference']['source_revision'], self.revision)
        self.assertEqual({p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}, before)
        self.assertFalse((self.root / 'artifacts').exists())

    def test_schema_runtime_contract_is_source_derived_and_repeated_generation_is_stable(self):
        from consumer.runtime import schema
        from .fixtures import ROOT
        path = ROOT / 'shared/bijux-checks/consumer/declaration.schema.json'
        body = path.read_bytes()
        value = json.loads(body)
        self.assertEqual(schema.render(value), body)
        runtime = value['oneOf'][2]['properties']['runtimes']
        self.assertEqual(runtime['required'], ['standards'])
        self.assertEqual(set(runtime['properties']), {'standards', 'governance-read-only'})
        for profile, reference_schema in runtime['properties'].items():
            self.assertEqual(set(reference_schema['required']), set(self.row['reference']))
            self.assertEqual(reference_schema['properties']['profile']['const'], profile)

    def test_public_cli_cannot_switch_image_mode_to_an_embedded_host_source(self):
        import os
        import subprocess
        import sys
        from .fixtures import ROOT
        self.write_declaration(self.image_value)
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'shared/bijux-checks/bijux-std.py'),
                                 '--root', str(self.root), '--embedded-source', str(self.source), 'check'],
                                env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'), capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b'error:', result.stderr)
        self.assertFalse((self.root / 'artifacts').exists())

    def test_bind_roots_cannot_hide_runtime_identity_or_inject_mount_options(self):
        with self.assertRaisesRegex(ConsumerError, 'reserved runtime'):
            engine.mount(Path('/'))
        ambiguous = self.base / 'consumer,readonly=false'
        ambiguous.mkdir()
        with self.assertRaisesRegex(ConsumerError, 'delimiter'):
            engine.mount(ambiguous)

    def test_independent_governance_revision_is_read_only_and_never_compared_to_std_pin(self):
        row = release('governance-read-only', state='local-candidate')
        value = copy.deepcopy(self.image_value)
        value['runtimes']['governance-read-only'] = row['reference']
        self.write_declaration(value)
        self.catalogue.write_text(json.dumps({'schema_version': 1, 'releases': [self.row, row]}))
        self.assertEqual(self.call('resolve', '--profile', 'governance-read-only', '--operation', 'compare',
                                   '--candidate-catalogue', str(self.catalogue))[0], 0)
        self.assertEqual(self.call('resolve', '--profile', 'governance-read-only', '--operation', 'update',
                                   '--candidate-catalogue', str(self.catalogue))[0], 2)

    def test_mismatched_image_and_compatibility_pin_refuse_before_any_engine_or_mutation(self):
        value = copy.deepcopy(self.image_value)
        value['runtimes']['standards']['source_revision'] = '0' * 40
        with self.assertRaisesRegex(ConsumerError, 'pin disagree'):
            declaration.validate(value)
        self.write_declaration(self.image_value)
        path = self.root / declaration.PIN; path.parent.mkdir(parents=True)
        path.write_text('0' * 40 + '\n')
        self.assertEqual(self.call('resolve', '--candidate-catalogue', str(self.catalogue))[0], 2)
        self.assertFalse((self.root / 'artifacts').exists())

    def test_unavailable_engine_never_falls_back_to_materialized_host_source(self):
        self.write_declaration(self.image_value)
        cache = source.cache_path(self.root, self.revision); cache.parent.mkdir(parents=True)
        self.source.rename(cache)
        for command in ('check', 'plan', 'discover'):
            status, result = self.call('--candidate-catalogue', str(self.catalogue),
                                       '--engine', '/nonexistent/bijux-container-engine', command)
            self.assertEqual(status, 2)
            self.assertIn('engine is unavailable', result['error'])
        self.assertFalse((self.root / '.bijux').exists())

    def test_runtime_only_change_invalidates_reviewed_plan_and_prior_receipt_is_reconstructible(self):
        self.write_declaration(self.image_value)
        before, files = cli.prepare(self.root, embedded=self.source)
        desired = ownership.receipt(self.image_value, *source.project(self.source, self.image_value))
        self.assertEqual(desired['schema'], 3)
        changed = copy.deepcopy(self.image_value)
        changed['runtimes']['standards']['image'] = 'ghcr.io/bijux/bijux-std@sha256:' + '2' * 64
        self.write_declaration(changed)
        after = cli.prepare(self.root, embedded=self.source)[0]
        self.assertNotEqual(before['plan_sha256'], after['plan_sha256'])
        self.assertEqual(before['owned_paths'], after['owned_paths'])

    def test_genuine_source_pack_import_uses_host_configuration_and_offline_identity(self):
        objects = source.git(self.source, 'rev-list', '--objects', '--no-object-names', self.revision + '^{tree}')
        body = source.git(self.source, 'pack-objects', '--stdout', input=objects + (self.revision + '\n').encode())
        cache = source.install_pack(self.root, self.revision, body)
        self.assertEqual(cache.stat().st_mode & 0o777, 0o755)
        source.verify_identity(cache, self.revision)
        self.assertEqual(source.project(cache, self.value), source.project(self.source, self.value))
        self.assertEqual(source.install_pack(self.root, self.revision, body), cache)
        self.assertFalse((cache / '.git/hooks').is_symlink())

    def test_sparse_source_import_never_requires_omitted_nonconsumer_blobs(self):
        (self.source / 'unshipped.txt').write_text('not part of the consumer source')
        self.git('add', 'unshipped.txt')
        self.commit_source()
        objects = {self.revision, self.git('rev-parse', self.revision + '^{tree}')}
        for row in source.git(self.source, 'ls-tree', '-rtz', '--full-tree', self.revision).split(b'\0'):
            if not row:
                continue
            header, name = row.split(b'\t', 1)
            mode, kind, oid = header.decode().split()
            if kind == 'tree' or name.startswith(b'shared/'):
                objects.add(oid)
        pack = source.git(self.source, 'pack-objects', '--stdout', input=('\n'.join(sorted(objects)) + '\n').encode())
        cache = source.install_pack(self.root, self.revision, pack)
        source.verify_identity(cache, self.revision)
        self.assertEqual(source.project(cache, self.value), source.project(self.source, self.value))
        self.assertFalse((cache / 'unshipped.txt').exists())
        with self.assertRaises(ConsumerError):
            source.git(cache, 'cat-file', '-e', self.revision + ':unshipped.txt')

    def test_embedded_api_refuses_all_host_operations_before_any_mutation(self):
        for arguments in (['recover'], ['materialize'], ['resolve'],
                          ['declare', '--revision', self.revision, '--capability', 'rust']):
            output = io.StringIO()
            with self.subTest(command=arguments[0]), contextlib.redirect_stdout(output):
                status = cli.main(['--root', str(self.root), '--engine', 'unused', *arguments], embedded_source=self.source)
            self.assertEqual(status, 2)
            self.assertIn('host operations', json.loads(output.getvalue())['error'])
            self.assertFalse((self.root / 'artifacts').exists())
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(cli.main(['version'], embedded_source=self.source), 0)
        self.assertEqual(json.loads(output.getvalue())['interface']['commands'], ['check', 'discover', 'plan', 'update', 'version'])

    def test_physical_platform_config_entrypoint_and_source_are_checked_before_run(self):
        resolved = resolver.resolve(self.row['reference'], {'schema_version': 1, 'releases': [self.row]},
                                    command='check', allow_candidate=True)
        image = {'Id': resolved['configuration_digest'], 'Os': 'linux', 'Architecture': 'amd64',
                 'Config': {'User': '65532:65532', 'Entrypoint': engine.ENTRYPOINT,
                            'Labels': {'org.opencontainers.image.revision': self.revision,
                                       'org.opencontainers.image.version': '0.1.0', 'io.bijux.interface': '1'}}}
        for corrupt in (lambda row: row.update(Architecture='arm64'),
                        lambda row: row['Config'].update(User='0'),
                        lambda row: row['Config'].update(Entrypoint=['sh']),
                        lambda row: row['Config']['Labels'].update({'org.opencontainers.image.revision': '0' * 40})):
            wrong = copy.deepcopy(image); corrupt(wrong)
            with patch.object(engine, 'invoke', return_value=(json.dumps([wrong]).encode(), 0)) as invoke:
                with self.assertRaisesRegex(ConsumerError, 'physical image'):
                    engine.run('docker', self.root, resolved, 'check')
                self.assertEqual(invoke.call_count, 1)

    def test_actual_run_transport_has_no_container_writes_network_or_credentials(self):
        resolved = resolver.resolve(self.row['reference'], {'schema_version': 1, 'releases': [self.row]},
                                    command='check', allow_candidate=True)
        with patch.object(engine, 'inspect', return_value=resolved['configuration_digest']), \
                patch.object(engine, 'invoke', side_effect=[(b'1' * 64, 0), (b'{"status":"matched"}', 0), (b'1' * 64, 0)]) as invoke:
            self.assertEqual(engine.run('docker', self.root, resolved, 'check')[1], 0)
            arguments = invoke.call_args_list[0].args[1]
            for flag in ('--network=none', '--read-only', '--cap-drop=ALL', '--pull=never', '--user=65532:65532'):
                self.assertIn(flag, arguments)
            self.assertTrue(all('readonly' in arguments[index + 1] for index, flag in enumerate(arguments) if flag == '--mount'))
            self.assertNotIn('--env', arguments)
            self.assertNotIn('update', arguments)

    def test_containerd_leaf_and_classic_configuration_ids_bind_the_same_reviewed_graph(self):
        resolved = resolver.resolve(self.row['reference'], {'schema_version': 1, 'releases': [self.row]},
                                    command='check', allow_candidate=True)
        config = {'User': '65532', 'Entrypoint': engine.ENTRYPOINT,
                  'Labels': {'org.opencontainers.image.revision': self.revision,
                             'org.opencontainers.image.version': '0.1.0', 'io.bijux.interface': '1'}}
        leaf = {'Id': resolved['manifest_digest'], 'Os': 'linux', 'Architecture': 'amd64',
                'Descriptor': {'digest': resolved['manifest_digest']}, 'Config': config}
        with patch.object(engine, 'invoke', return_value=(json.dumps([leaf]).encode(), 0)):
            self.assertEqual(engine.inspect('docker', resolved), resolved['reference']['image'].split('@')[1])
        leaf['Descriptor']['digest'] = 'sha256:' + '0' * 64
        with patch.object(engine, 'invoke', return_value=(json.dumps([leaf]).encode(), 0)):
            with self.assertRaisesRegex(ConsumerError, 'physical image'):
                engine.inspect('docker', resolved)
        classic = {'Id': resolved['configuration_digest'], 'Os': 'linux', 'Architecture': 'amd64', 'Config': config}
        with patch.object(engine, 'invoke', side_effect=[(b'', 1), (json.dumps([classic]).encode(), 0)]):
            self.assertEqual(engine.inspect('docker', resolved), resolved['configuration_digest'])

    def test_deadline_output_refusal_and_interruption_remove_only_owned_container_id(self):
        resolved = resolver.resolve(self.row['reference'], {'schema_version': 1, 'releases': [self.row]},
                                    command='check', allow_candidate=True)
        for error in (ConsumerError('deadline'), ConsumerError('output bound'), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__), \
                    patch.object(engine, 'inspect', return_value=resolved['configuration_digest']), \
                    patch.object(engine, 'invoke', side_effect=[(b'2' * 64, 0), error, (b'2' * 64, 0)]) as invoke:
                with self.assertRaises(type(error)):
                    engine.run('docker', self.root, resolved, 'check')
                self.assertEqual(invoke.call_args.args[1], ['rm', '--force', '2' * 64])
                self.assertEqual(invoke.call_args.kwargs['deadline'], 30)

    def test_uncertain_create_never_starts_or_removes_an_unidentified_container(self):
        resolved = resolver.resolve(self.row['reference'], {'schema_version': 1, 'releases': [self.row]},
                                    command='check', allow_candidate=True)
        with patch.object(engine, 'inspect', return_value=resolved['configuration_digest']), \
                patch.object(engine, 'invoke', return_value=(b'unknown', 1)) as invoke:
            with self.assertRaisesRegex(ConsumerError, 'no workload was started'):
                engine.run('docker', self.root, resolved, 'check')
            self.assertEqual(invoke.call_count, 1)
        with patch.object(engine, 'inspect', return_value=resolved['configuration_digest']), \
                patch.object(engine, 'invoke', side_effect=KeyboardInterrupt()) as invoke:
            with self.assertRaisesRegex(ConsumerError, 'preserve this name: bijux-standards-'):
                engine.run('docker', self.root, resolved, 'check')
            self.assertEqual(invoke.call_count, 1)

    def test_cleanup_failure_reports_exact_identity_instead_of_a_passing_check(self):
        resolved = resolver.resolve(self.row['reference'], {'schema_version': 1, 'releases': [self.row]},
                                    command='check', allow_candidate=True)
        with patch.object(engine, 'inspect', return_value=resolved['configuration_digest']), \
                patch.object(engine, 'invoke', side_effect=[(b'3' * 64, 0), (b'{"status":"matched"}', 0), (b'', 1)]):
            with self.assertRaisesRegex(ConsumerError, 'preserve this identity: ' + '3' * 64):
                engine.run('docker', self.root, resolved, 'check')
