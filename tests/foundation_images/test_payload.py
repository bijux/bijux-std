"""Represented payload inventories do not authenticate actual package provenance."""
import copy
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from consumer import ConsumerError
from foundation_image import payload as MODULE


class PayloadTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.image = 'sha256:' + 'a' * 64
        self.record = {'schema_version': 1,
            'apk_database': ''.join('P:package-' + str(n) + '\nV:1.0-r0\nA:aarch64\nL:MIT\nF:usr/lib\nR:library\n\n' for n in range(23)),
            'python': {'version': '3.14.11', 'implementation': 'CPython', 'machine': 'aarch64', 'sys_platform': 'linux'},
            'distributions': [{'name': 'example-library', 'version': '1.0.0', 'declared_license': 'BSD-3-Clause', 'metadata_sha256': 'b' * 64}],
            'commands': {name: None for name in MODULE.COMMANDS}, 'modules': {name: False for name in MODULE.MODULES},
            'source_data': {'root': MODULE.ROOTS['bijux/bijux-std'], 'manifest': {
                'bijux-checks/consumer/interface.py': {'sha256': 'c' * 64, 'size': 100, 'mode': 0o644},
                'bijux-js/recipes/example.js': {'sha256': 'd' * 64, 'size': 300, 'mode': 0o644}}}}

    def transport(self, engine, arguments):
        self.calls.append(arguments)
        return MODULE.canonical(self.record), 0

    def observe(self, **kwargs):
        options = {'repository': 'bijux/bijux-std', 'source_revision': 'e' * 40,
                   'version': '0.1.0', 'run_owned': self.transport}
        options.update(kwargs)
        return MODULE.observe(self.image, 'linux/arm64', **options)

    def test_complete_23_package_and_python_census_generates_deterministic_cyclonedx(self):
        first = self.observe();second = self.observe()
        self.assertEqual(len(first['apk_packages']), 23)
        self.assertEqual(first['sbom'], second['sbom'])
        self.assertEqual(first['sbom_sha256'], hashlib.sha256(MODULE.canonical(first['sbom'])).hexdigest())
        self.assertEqual(first['sbom']['specVersion'], '1.6')
        self.assertEqual(first['reader_stdout_sha256'], hashlib.sha256(MODULE.canonical(first['captured_reader_document'])).hexdigest())
        self.assertEqual(len(first['sbom']['components']), 25)
        self.assertFalse(first['vulnerability_scan'])
        self.assertFalse(first['third_party_license_compliance_verified'])
        self.assertFalse(first['producer_approval'])
        self.assertFalse(first['registry_verified'])

    def test_payload_retains_the_oci_subject_and_records_its_physical_execution_identity(self):
        physical = 'sha256:' + 'f' * 64
        result = self.observe(execution_image=physical)
        self.assertEqual(result['image_digest'], self.image)
        self.assertEqual(result['execution_image'], physical)
        self.assertIn(physical, self.calls[0]);self.assertNotIn(self.image, self.calls[0])

    def test_fixed_reader_executes_only_immutable_digest_in_bounded_mount_free_sandbox(self):
        self.observe();argv = self.calls[0]
        self.assertEqual(argv[0], 'create')
        self.assertIn(self.image, argv)
        for flag in ('--pull=never', '--network=none', '--read-only', '--cap-drop=ALL',
                     '--security-opt=no-new-privileges', '--user=65532:65532'):
            self.assertIn(flag, argv)
        self.assertNotIn('--mount', argv);self.assertNotIn('--env', argv);self.assertNotIn('--name', argv)
        self.assertEqual(argv[argv.index('--platform') + 1], 'linux/arm64')
        self.assertEqual(argv[argv.index('--entrypoint') + 1], 'python')
        self.assertEqual(argv[argv.index('-c') + 1], MODULE.READER)

    def test_javascript_shared_recipe_is_not_an_installed_node_runtime(self):
        report = self.observe()
        self.assertEqual(report['source_data']['javascript_source_recipe_files'], ['bijux-js/recipes/example.js'])
        self.assertEqual(report['source_data']['consumer_implementation_files'], ['bijux-checks/consumer/interface.py'])
        self.assertFalse(any(report['forbidden_runtime'].values()))

    def test_noarch_apk_is_supported_but_opposite_native_architecture_refuses(self):
        self.record['apk_database'] = 'P:certificates\nV:1-r0\nA:noarch\nL:MPL-2.0\n'
        self.assertEqual(self.observe()['apk_packages'][0]['architecture'], 'noarch')
        self.record['apk_database'] = self.record['apk_database'].replace('noarch', 'x86_64')
        with self.assertRaises(ConsumerError):self.observe()

    def test_known_python_virtual_metapackage_preserves_explicit_empty_licence(self):
        body = 'P:.python-rundeps\nV:20261216.030231\nA:noarch\nT:virtual meta package\nL:\n'
        packages = MODULE.parse_apk_database(body, 'linux/arm64')
        self.assertEqual(packages[0]['name'], '.python-rundeps')
        self.assertTrue(packages[0]['virtual_meta_package'])
        self.assertIsNone(packages[0]['declared_license'])
        for changed in (body.replace('virtual meta package', 'ordinary package'), body.replace('noarch', 'aarch64'),
                        body.replace('.python-rundeps', '.unknown'), body + 'F:usr/bin\nR:runtime\n'):
            with self.subTest(changed=changed), self.assertRaises(ConsumerError):
                MODULE.parse_apk_database(changed, 'linux/arm64')

    def test_each_required_apk_field_missing_empty_or_duplicate_refuses(self):
        original = 'P:git\nV:2.56.1-r0\nA:aarch64\nL:GPL-2.0-only\n'
        for field in ('P', 'V', 'A', 'L'):
            line = next(line for line in original.splitlines() if line.startswith(field + ':'))
            for mutated in (original.replace(line + '\n', ''), original.replace(line, field + ':'), original + line + '\n'):
                with self.subTest(field=field, mutated=mutated), self.assertRaises(ConsumerError):
                    MODULE.parse_apk_database(mutated, 'linux/arm64')

    def test_malformed_empty_duplicate_and_oversized_apk_database_refuses(self):
        valid = 'P:git\nV:2.56.1-r0\nA:aarch64\nL:GPL-2.0-only\n'
        for value in ('', valid + '\n' + valid, valid + 'untagged bytes\n', valid.replace('P:git', 'P:../git'), valid + '\0'):
            with self.subTest(value=value), self.assertRaises(ConsumerError):
                MODULE.parse_apk_database(value, 'linux/arm64')
        with patch.object(MODULE, 'MAX_APK_BYTES', 1), self.assertRaises(ConsumerError):
            MODULE.parse_apk_database(valid, 'linux/arm64')
        with patch.object(MODULE, 'MAX_PACKAGES', 1), self.assertRaises(ConsumerError):self.observe()

    def test_each_forbidden_runtime_command_and_python_module_refuses(self):
        for command in MODULE.COMMANDS:
            self.record['commands'][command] = '/usr/bin/' + command
            with self.subTest(command=command), self.assertRaisesRegex(ConsumerError, 'forbidden installed'):
                self.observe()
            self.record['commands'][command] = None
        for module in MODULE.MODULES:
            self.record['modules'][module] = True
            with self.subTest(module=module), self.assertRaisesRegex(ConsumerError, 'forbidden installed'):
                self.observe()
            self.record['modules'][module] = False

    def test_forbidden_apk_and_distribution_packages_refuse_without_execution(self):
        original = self.record['apk_database']
        for name in sorted(MODULE.FORBIDDEN_APK):
            self.record['apk_database'] = 'P:' + name + '\nV:1-r0\nA:aarch64\nL:MIT\n'
            with self.subTest(package=name), self.assertRaisesRegex(ConsumerError, 'forbidden installed'):self.observe()
        self.record['apk_database'] = original
        for name in sorted(MODULE.FORBIDDEN_DISTRIBUTIONS):
            self.record['distributions'][0]['name'] = name
            with self.subTest(distribution=name), self.assertRaisesRegex(ConsumerError, 'forbidden installed'):self.observe()

    def test_duplicate_normalized_python_names_and_missing_metadata_refuse(self):
        original = copy.deepcopy(self.record['distributions'])
        self.record['distributions'].append({**original[0], 'name': 'EXAMPLE_library'})
        with self.assertRaisesRegex(ConsumerError, 'duplicate'):self.observe()
        self.record['distributions'] = original
        del self.record['distributions'][0]['metadata_sha256']
        with self.assertRaisesRegex(ConsumerError, 'incomplete'):self.observe()

    def test_multiline_declared_licence_text_is_recorded_without_compliance_claim(self):
        self.record['distributions'][0]['declared_license'] = 'Copyright example\nPermission is granted.\n'
        report = self.observe()
        component = next(row for row in report['sbom']['components'] if row['name'] == 'example-library')
        self.assertEqual(component['licenses'][0]['license']['name'], self.record['distributions'][0]['declared_license'])
        self.assertFalse(report['third_party_license_compliance_verified'])

    def test_iac_implementation_is_not_misclassified_as_source_recipe_data(self):
        self.record['source_data'] = {'root': MODULE.ROOTS['bijux/bijux-iac'], 'manifest': {
            'consumer/__main__.py': {'sha256': 'c' * 64, 'size': 100, 'mode': 0o644}}}
        report = self.observe(repository='bijux/bijux-iac')
        self.assertEqual(report['source_data']['consumer_implementation_files'], ['consumer/__main__.py'])
        self.assertEqual(report['source_data']['source_recipe_files'], [])

    def test_invalid_runtime_platform_and_implementation_refuse(self):
        original = copy.deepcopy(self.record['python'])
        for key, value in (('machine', 'x86_64'), ('implementation', 'PyPy'), ('sys_platform', 'darwin'), ('version', '3.11.18')):
            self.record['python'] = {**original, key: value}
            with self.subTest(key=key), self.assertRaises(ConsumerError):self.observe()

    def test_unknown_repository_mutable_digest_platform_and_engine_refuse_before_reader(self):
        for kwargs in ({'repository': 'bijux/bijux-cli'}, {'source_revision': 'main'}, {'version': 'latest'}, {'engine': None}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):self.observe(**kwargs)
        with self.assertRaises(ValueError):
            MODULE.observe('latest', 'linux/arm64', repository='bijux/bijux-std', source_revision='e' * 40, version='0.1.0', run_owned=self.transport)
        with self.assertRaises(ValueError):
            MODULE.observe(self.image, 'linux/s390x', repository='bijux/bijux-std', source_revision='e' * 40, version='0.1.0', run_owned=self.transport)
        self.assertEqual(self.calls, [])

    def test_missing_hygiene_census_and_nonboolean_module_visibility_refuse(self):
        original = copy.deepcopy(self.record['modules'])
        del self.record['modules']['pip']
        with self.assertRaises(ConsumerError):self.observe()
        self.record['modules'] = {**original, 'pip': 0}
        with self.assertRaises(ConsumerError):self.observe()

    def test_source_path_alias_bad_mode_and_population_bounds_refuse(self):
        original = copy.deepcopy(self.record['source_data'])
        for key in ('../unowned.js', '/absolute.js', 'source\\alias.js'):
            self.record['source_data'] = copy.deepcopy(original)
            self.record['source_data']['manifest'][key] = {'sha256': 'a' * 64, 'size': 1, 'mode': 0o644}
            with self.subTest(path=key), self.assertRaises(ValueError):self.observe()
        self.record['source_data'] = copy.deepcopy(original)
        self.record['source_data']['manifest']['bijux-js/recipes/example.js']['mode'] = 0o777
        with self.assertRaises(ConsumerError):self.observe()
        self.record['source_data'] = original
        with patch.object(MODULE, 'MAX_SOURCE_FILES', 1), self.assertRaises(ConsumerError):self.observe()
        with patch.object(MODULE, 'MAX_SOURCE_BYTES', 1), self.assertRaises(ConsumerError):self.observe()

    def test_failed_invalid_duplicate_or_oversized_reader_output_never_yields_inventory(self):
        for response in ((b'{}', 1), (b'not JSON', 0), (b'{"schema_version":1,"schema_version":1}', 0), (b'{}', True)):
            with self.subTest(response=response), self.assertRaises(ValueError):
                self.observe(run_owned=lambda *_: response)
        with patch('foundation_image.qualification.MAX_RESULT', 1), self.assertRaises(ConsumerError):self.observe()
