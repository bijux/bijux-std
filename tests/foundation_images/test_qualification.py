"""Represented transport controls; actual images are qualified separately."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from consumer import ConsumerError
from foundation_image import qualification as MODULE


class QualificationTests(unittest.TestCase):
    def setUp(self):
        artifacts = ROOT / 'artifacts/foundation-images/qualification-controls'
        artifacts.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=artifacts)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.layout = self.root / 'layout';self.layout.mkdir()
        self.output = self.root / 'evidence'
        self.repository = 'bijux/bijux-std'
        self.revision = 'a' * 40
        self.image = 'sha256:' + 'b' * 64
        self.graph = {'image_digest': self.image, 'package_repository': 'ghcr.io/' + self.repository}
        self.version = {'schema_version': 1, 'version': '0.1.0', 'content_sha256': 'c' * 64,
                        'digest_kind': 'consumer-implementation', 'interface': {'schema_version': 1,
                        'commands': sorted(MODULE.HOST_COMMANDS), 'consumer_schemas': [1, 2, 3]},
                        'capabilities': ['rust']}
        self.licences = {path: hashlib.sha256(path.encode()).hexdigest() for path in MODULE.oci.PROFILES[self.repository]['licence_paths']}
        self.calls = []
        self.inspect = patch.object(MODULE.oci, 'inspect_layout', return_value=self.graph)
        self.inspect.start();self.addCleanup(self.inspect.stop)

    def plan(self, inputs):
        declaration = json.loads((inputs / 'bijux-std.json').read_bytes())
        return {'schema': 3, 'source': declaration['selection']['source'], 'status': 'drift',
                'conflicts': [], 'changes': [{'path': '.bijux/shared/fixture.txt', 'operation': 'create'}],
                'runtimes': declaration['runtimes']}

    def source_observe(self, command, inputs):
        if command in ('plan', 'check'):
            return self.plan(inputs), 0 if command == 'plan' else 1
        if command == 'validate':
            return {'status': 'valid'}, 0
        return {'status': 'drifted', 'differences': ['required ruleset absent'], 'unavailable': []}, 2

    def transport(self, engine, arguments):
        self.calls.append(arguments)
        if '--entrypoint' in arguments:
            return MODULE.canonical(self.licences), 0
        if arguments[-1] == 'version':
            version = copy.deepcopy(self.version)
            version['interface']['commands'] = sorted(MODULE.IMAGE_COMMANDS[self.repository])
            return MODULE.canonical(version), 0
        inputs = Path(arguments[arguments.index('--mount') + 1].split('src=')[1].split(',dst=')[0])
        operation = arguments[-1]
        if 'compare' in arguments:
            operation = 'compare'
        elif 'validate' in arguments:
            operation = 'validate'
        value, status = self.source_observe(operation, inputs)
        return MODULE.canonical(value), status

    def qualify(self, **changes):
        arguments = {'expected_repository': self.repository, 'expected_source': self.revision,
                     'expected_version': '0.1.0', 'expected_platforms': ('linux/arm64', 'linux/amd64'),
                     'expected_index': self.image,
                     'source_version': self.version, 'license_hashes': self.licences,
                     'output': self.output, 'run_owned': self.transport, 'source_observe': self.source_observe}
        arguments.update(changes)
        return MODULE.qualify_layout(self.layout, **arguments)

    def test_two_platform_readonly_runtime_matches_independent_source_and_project_licences(self):
        report = self.qualify()
        self.assertEqual(report['status'], 'qualified')
        self.assertEqual(report['executed_platforms'], ['linux/arm64', 'linux/amd64'])
        self.assertTrue(report['all_platforms_executed'])
        self.assertTrue(report['source_plan_parity_verified'])
        self.assertEqual(len(self.calls), 8)
        for argv in self.calls:
            self.assertEqual(argv[0], 'create')
            for option in ('--pull=never', '--network=none', '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges'):
                self.assertIn(option, argv)
            self.assertIn('--user=65532:65532', argv)
            self.assertIn(self.image, argv)
            self.assertNotIn('--name', argv)
            self.assertNotIn('--env', argv)
            self.assertNotIn('--privileged', argv)
        self.assertFalse(report['registry_verified'])
        self.assertFalse(report['native_execution_claim'])

    def test_full_graph_can_be_verified_while_only_native_platform_executes(self):
        report = self.qualify(execution_platforms=['linux/amd64'])
        self.assertEqual(report['status'], 'partial')
        self.assertEqual(report['platforms'], ['linux/arm64', 'linux/amd64'])
        self.assertEqual(report['executed_platforms'], ['linux/amd64'])
        self.assertFalse(report['all_platforms_executed'])
        self.assertEqual(len(self.calls), 4)
        self.assertTrue(all(argv[argv.index('--platform') + 1] == 'linux/amd64' for argv in self.calls))
        MODULE.oci.inspect_layout.assert_called_once()
        self.assertEqual(MODULE.oci.inspect_layout.call_args.kwargs['expected_platforms'], ('linux/arm64', 'linux/amd64'))

    def test_physical_execution_is_bound_to_each_admitted_manifest_or_configuration(self):
        self.graph['platforms'] = {name: {'manifest_digest': 'sha256:' + digit * 64,
            'configuration_digest': 'sha256:' + other * 64} for name, digit, other in (
                ('linux/arm64', 'd', 'e'), ('linux/amd64', 'f', '1'))}
        identities = {'linux/arm64': self.graph['platforms']['linux/arm64']['configuration_digest'],
                      'linux/amd64': self.graph['platforms']['linux/amd64']['manifest_digest']}
        report = self.qualify(execution_images=identities)
        self.assertEqual(report['image_digest'], self.image);self.assertEqual(report['execution_images'], identities)
        for observed in report['observations']:
            self.assertEqual(observed['execution_image'], identities[observed['platform']])
            self.assertIn(observed['execution_image'], observed['create_argv'])

    def test_foreign_or_incomplete_physical_execution_map_refuses_before_any_engine(self):
        self.graph['platforms'] = {name: {'manifest_digest': self.image,
            'configuration_digest': 'sha256:' + 'd' * 64} for name in ('linux/arm64', 'linux/amd64')}
        for identities in ({}, {'linux/arm64': self.image},
                           {'linux/arm64': self.image, 'linux/amd64': 'sha256:' + 'f' * 64},
                           {'linux/arm64': self.image, 'linux/amd64': []}):
            with self.subTest(identities=identities), self.assertRaisesRegex(ValueError, 'execution identities'):
                self.qualify(execution_images=identities)
        self.assertFalse(self.calls);self.assertFalse(self.output.exists())

    def test_invalid_execution_subsets_refuse_before_graph_or_engine(self):
        for selected in ([], ['linux/arm64', 'linux/arm64'], ['linux/ppc64le'], 'linux/arm64', [None]):
            with self.subTest(selected=selected), self.assertRaises(ConsumerError):
                self.qualify(execution_platforms=selected)
        self.assertEqual(self.calls, [])
        MODULE.oci.inspect_layout.assert_not_called()

    def test_missing_source_parity_is_explicit_partial_not_full_candidate_qualification(self):
        report = self.qualify(source_observe=None)
        self.assertEqual(report['status'], 'partial')
        self.assertFalse(report['source_plan_parity_verified'])

    def test_invalid_source_and_licence_inputs_refuse_before_graph_or_output(self):
        for changes in ({'license_hashes': {}}, {'expected_repository': 'bijux/bijux-cli'},
                        {'source_version': {}}, {'source_version': {**self.version, 'content_sha256': 'short'}}):
            with self.subTest(changes=changes), self.assertRaises(ConsumerError):
                self.qualify(**changes)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.calls, [])
        MODULE.oci.inspect_layout.assert_not_called()

    def test_graph_refusal_never_loads_or_executes_engine_capability(self):
        MODULE.oci.inspect_layout.side_effect = ConsumerError('unapproved immutable graph')
        with self.assertRaisesRegex(ConsumerError, 'immutable graph'):
            self.qualify()
        self.assertFalse(self.output.exists())
        self.assertEqual(self.calls, [])

    def test_wrong_independently_expected_index_refuses_before_execution(self):
        def admitted(*args, **kwargs):
            self.assertEqual(kwargs['expected_index'], 'sha256:' + 'd' * 64)
            raise ConsumerError('OCI selected index differs from independently expected digest')
        MODULE.oci.inspect_layout.side_effect = admitted
        with self.assertRaisesRegex(ConsumerError, 'independently expected digest'):
            self.qualify(expected_index='sha256:' + 'd' * 64)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.output.exists())

    def test_wrong_runtime_implementation_and_host_only_commands_cannot_qualify(self):
        real = self.transport
        def altered(engine, argv):
            raw, status = real(engine, argv)
            if argv[-1] == 'version':
                value = json.loads(raw);value['content_sha256'] = 'd' * 64
                return MODULE.canonical(value), status
            return raw, status
        with self.assertRaisesRegex(ConsumerError, 'independently verified source'):
            self.qualify(run_owned=altered)
        self.assertFalse((self.output / 'qualification.json').exists())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(json.loads((self.output / 'failure.json').read_bytes())['status'], 'not-qualified')

    def test_image_cannot_advertise_host_recovery_even_when_source_has_it(self):
        def host_version(engine, argv):
            return MODULE.canonical(self.version), 0
        with self.assertRaisesRegex(ConsumerError, 'host mutation'):
            self.qualify(run_owned=host_version)

    def test_physical_project_licence_mismatch_refuses_before_consumer_workload(self):
        real = self.transport
        def altered(engine, argv):
            raw, status = real(engine, argv)
            if '--entrypoint' in argv:
                value = json.loads(raw);value[next(iter(value))] = 'd' * 64
                return MODULE.canonical(value), status
            return raw, status
        with self.assertRaisesRegex(ConsumerError, 'physical root project licence'):
            self.qualify(run_owned=altered)
        self.assertEqual(len(self.calls), 2)

    def test_mutating_independent_source_callback_refuses(self):
        def source(command, inputs):
            (inputs / 'research.txt').write_text('unexpected mutation')
            return self.source_observe(command, inputs)
        with self.assertRaisesRegex(ConsumerError, 'source observation mutated'):
            self.qualify(source_observe=source)
        self.assertFalse((self.output / 'qualification.json').exists())

    def test_mutating_container_transport_cannot_claim_readonly_success(self):
        real = self.transport
        def altered(engine, argv):
            raw, status = real(engine, argv)
            if argv[-1] == 'version':
                (self.output / 'input/research.txt').write_text('unexpected mutation')
            return raw, status
        with self.assertRaisesRegex(ConsumerError, 'readonly qualification inputs changed'):
            self.qualify(run_owned=altered)

    def test_self_consistent_image_plan_does_not_replace_independent_source_parity(self):
        def different(command, inputs):
            value, status = self.source_observe(command, inputs)
            value['independent_difference'] = True
            return value, status
        with self.assertRaisesRegex(ConsumerError, 'independent accepted-source'):
            self.qualify(source_observe=different)

    def test_failed_or_malformed_transport_preserves_nonaccepting_evidence(self):
        for number, result in enumerate(((b'{}', 125), (b'not JSON', 0), (b'{"version":1,"version":2}', 0))):
            with self.subTest(result=result), self.assertRaises(ConsumerError):
                self.qualify(output=self.root / ('refused-' + str(number)), run_owned=lambda *_: result)
            self.assertTrue((self.root / ('refused-' + str(number)) / 'failure.json').is_file())
            self.assertFalse((self.root / ('refused-' + str(number)) / 'qualification.json').exists())

    def test_unknown_cleanup_preserves_exact_owned_identity_without_retry(self):
        identity = 'e' * 64
        attempts = []
        def uncertain(*args):
            attempts.append(args)
            raise ConsumerError('owned container cleanup is unconfirmed; preserve this identity: ' + identity)
        with self.assertRaises(ConsumerError):
            self.qualify(run_owned=uncertain)
        failure = json.loads((self.output / 'failure.json').read_bytes())
        self.assertEqual(failure['unconfirmed_container_ids'], [identity])
        self.assertFalse(failure['retry_authorized'])
        self.assertEqual(len(attempts), 1)

    def test_existing_alias_and_layout_overlapping_output_refuse_before_engine(self):
        existing = self.root / 'existing';existing.mkdir()
        alias = self.root / 'alias';alias.symlink_to(existing, target_is_directory=True)
        for output in (existing, alias, self.layout / 'inside'):
            with self.subTest(output=output), self.assertRaises(ConsumerError):
                self.qualify(output=output)
        self.assertEqual(self.calls, [])

    def test_iac_readonly_compare_retains_authoritative_absence_as_drift_not_healthy(self):
        self.repository = 'bijux/bijux-iac'
        self.graph['package_repository'] = 'ghcr.io/' + self.repository
        self.version = {'version': '0.1.0', 'content_sha256': 'c' * 64, 'digest_kind': 'consumer-source',
                        'interface': {'schema_version': 1, 'commands': ['version', 'validate', 'compare'],
                                      'profile_schemas': [1], 'snapshot_schemas': [1]}}
        self.licences = {path: 'd' * 64 for path in MODULE.oci.PROFILES[self.repository]['licence_paths']}
        report = self.qualify()
        self.assertEqual(report['status'], 'qualified')
        compare = [row for row in report['observations'] if row['name'].endswith('-compare')]
        self.assertEqual([row['exit_status'] for row in compare], [2, 2])
