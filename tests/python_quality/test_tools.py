import json

from .fixtures import DOCUMENTED, QualityFixture
from pathlib import Path


class ToolEvidenceTests(QualityFixture):
    def evidence(self, name):
        return json.loads((self.output / (name + '.result.json')).read_text())

    def test_silent_vulture_failure_is_not_empty_success(self):
        self.modes['vulture'] = {'exit': 17}
        result = self.command()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.marker.exists())
        self.assertNotIn('no dead code found', (self.output / 'vulture.log').read_text())
        self.assertEqual(self.evidence('vulture')['tool_exit_code'], 17)
        self.assertEqual(self.evidence('vulture')['status'], 'failed')

    def test_valid_empty_vulture_succeeds_and_findings_preserve_output(self):
        result = self.command()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('no dead code found', (self.output / 'vulture.log').read_text())
        self.modes['vulture'] = {'exit': 3, 'stdout': 'module.py: unused function\n', 'stderr': 'finding diagnostic\n'}
        result = self.command()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.evidence('vulture')['status'], 'findings')
        for body in ('unused function', 'finding diagnostic'):
            self.assertIn(body, (self.output / 'vulture.log').read_text())

    def test_unavailable_vulture_fails_without_findings_claim(self):
        result = self.command('VULTURE=/nonexistent/bijux-quality-tool')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.evidence('vulture')['tool_exit_code'], 127)
        self.assertNotIn('no dead code found', (self.output / 'vulture.log').read_text())

    def test_interrupted_tool_invalidates_old_result_and_retains_current_output(self):
        self.assertEqual(self.command().returncode, 0)
        self.assertEqual(self.evidence('vulture')['status'], 'passed')
        self.modes['vulture'] = {'interrupt': True, 'stdout': 'current incomplete diagnostic\n'}
        result = self.command(interrupt=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.evidence('vulture')['status'], 'pending')
        self.assertIsNone(self.evidence('vulture')['tool_exit_code'])
        self.assertIn('current incomplete diagnostic', (self.output / 'vulture.stdout.txt').read_text())

    def test_failed_or_malformed_documentation_never_claims_full_coverage(self):
        for mode in ({'exit': 17}, {'stdout': ''}, {'stdout': 'unstructured tool output'},
                     {'stdout': DOCUMENTED.replace('100%', '37%')},
                     {'stdout': DOCUMENTED.replace('| 1     | 0', '| 2     | 0')}):
            with self.subTest(mode=mode):
                self.modes['interrogate'] = {**mode, 'stderr': 'current coverage diagnostic\n'}
                for target in ('quality', 'interrogate-report'):
                    result = self.command(target=target)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn('100% documented', result.stdout)
                    self.assertIn('current coverage diagnostic', (self.output / 'interrogate.stderr.txt').read_text())
                    self.assertFalse(self.marker.exists())

    def test_valid_documentation_and_valid_empty_population_are_distinct(self):
        result = self.command(target='interrogate-report')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('All files 100% documented', result.stdout)
        self.modes['interrogate'] = {'stdout': DOCUMENTED.replace('1     | 0    | 1', '0     | 0    | 0')}
        result = self.command(target='interrogate-report')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('valid empty documentation population', result.stdout)
        self.assertNotIn('100% documented', result.stdout)

    def test_native_interrogate_tables_are_validated_through_both_make_interfaces(self):
        for name, tool_status in [('documented', 0), ('undocumented', 1), ('partial', 1), ('empty', 0)]:
            body = (Path(__file__).with_name('records') / ('interrogate-1.7.0-' + name + '.txt')).read_text()
            self.modes['interrogate'] = {'stdout': body, 'exit': tool_status}
            for target in ('quality', 'interrogate-report'):
                with self.subTest(case=name, target=target):
                    result = self.command(target=target)
                    self.assertEqual(result.returncode, 2 if tool_status else 0, result.stderr)
                    self.assertEqual(self.evidence('interrogate')['tool_exit_code'], tool_status)
                    self.assertEqual(self.evidence('interrogate')['status'], 'findings' if tool_status else 'passed')

    def test_truncated_native_summary_or_missing_total_cannot_publish_coverage(self):
        native = (Path(__file__).with_name('records') / 'interrogate-1.7.0-documented.txt').read_text()
        truncated = native[:native.index('| TOTAL')]
        mismatched = native.replace('| TOTAL                |           2', '| TOTAL                |           3')
        for body in (truncated, DOCUMENTED[:DOCUMENTED.index('| TOTAL')], mismatched):
            self.modes['interrogate'] = {'exit': 0, 'stdout': body}
            for target in ('quality', 'interrogate-report'):
                with self.subTest(target=target, body=body):
                    result = self.command(target=target)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn('100% documented', result.stdout)
                    self.assertFalse(self.marker.exists())
                    self.assertEqual(self.evidence('interrogate')['status'], 'invalid')

    def test_coverage_findings_keep_the_original_tool_failure(self):
        self.modes['interrogate'] = {'exit': 1, 'stdout': DOCUMENTED.replace('| 0    | 1     | 100%', '| 1    | 0     | 0%  ')}
        result = self.command()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.marker.exists())
        evidence = self.evidence('interrogate')
        self.assertEqual((evidence['tool_exit_code'], evidence['status']), (1, 'findings'))
        self.assertIn('module.py (0%)', (self.output / 'interrogate.offenders.txt').read_text())

    def test_requested_documentation_build_failure_does_not_publish_success(self):
        with self.makefile.open('a') as makefile:
            makefile.write('\n.PHONY: docs-check\ndocs-check:\n\t@echo current documentation build failure >&2; exit 17\n')
        self.assertEqual(self.command().returncode, 0)
        result = self.command('QUALITY_RUN_MKDOCS=1')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.marker.exists())
        self.assertIn('current documentation build failure', result.stderr)

    def test_requested_documentation_runs_the_consumer_target(self):
        with self.makefile.open('a') as makefile:
            makefile.write('\n.PHONY: docs-check\ndocs-check:\n\t@echo checked > "$(PROJECT_ARTIFACTS_DIR)/docs-check"\n')
        result = self.command('QUALITY_RUN_MKDOCS=1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'artifacts/docs-check').read_text().strip(), 'checked')
        self.assertTrue(self.marker.exists())

    def test_legacy_renderer_settings_are_not_silently_ignored(self):
        result = self.command('QUALITY_RUN_MKDOCS=1', 'QUALITY_MKDOCS_CONFIG=custom.yml')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Documentation settings now belong', result.stderr)
        self.assertFalse(self.marker.exists())
