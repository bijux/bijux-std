import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

from .fixtures import QualityFixture, ROOT, TOOLS

spec = importlib.util.spec_from_file_location('python_quality_complexity', TOOLS / 'quality/complexity.py')
complexity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(complexity)
CAPTURE = Path(__file__).with_name('records') / 'radon-6.0.1.json'


class ComplexityTests(QualityFixture):
    def setUp(self):
        super().setUp()
        self.payload = json.loads(CAPTURE.read_text())
        self.lint = self.root / 'lint.mk'
        self.lint.write_text(f'SHELL := /bin/bash\nMONOREPO_ROOT := {self.root}\n'
                            f'PROJECT_ARTIFACTS_DIR := {self.root}/artifacts\n'
                            f'VENV_PYTHON := {sys.executable}\nRUFF := /usr/bin/true\nMYPY := /usr/bin/true\n'
                            f'RADON := {sys.executable} -B {self.tool} radon\n'
                            'RADON_COMPLEXITY_MAX := 3\nENABLE_CODESPELL := 0\nENABLE_PYDOCSTYLE := 0\n'
                            f'include {TOOLS}/lint.mk\n')
        self.output = self.root / 'artifacts/lint'

    def lint_command(self, payload=None, status=0):
        # The command status and payload are controlled; the captured JSON is native Radon output.
        self.modes['radon'] = {'stdout': json.dumps(self.payload if payload is None else payload), 'exit': status}
        original = self.makefile
        self.makefile = self.lint
        try:
            return self.command(target='lint-artifacts')
        finally:
            self.makefile = original

    def test_native_function_class_methods_and_closure_have_per_item_decisions(self):
        decisions = complexity.interpret(CAPTURE.read_text(), 3)
        self.assertEqual(len(decisions), 6)
        scores = {row['name']: (row['complexity'], row['exceeded']) for row in decisions}
        self.assertEqual(scores, {'benign': (1, False), 'module_above': (4, True),
                                 'ThresholdCases.method_at': (3, False), 'ThresholdCases.method_above': (4, True),
                                 'containing': (1, False), 'containing.nested_above': (4, True)})
        result = self.lint_command()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.output / '_passed').exists())
        evidence = json.loads((self.output / 'radon-json.result.json').read_text())
        self.assertEqual(evidence['tool_exit_code'], 0)
        self.assertEqual(evidence['decisions'], decisions)

    def test_nested_closure_alone_cannot_disappear_and_benign_population_passes(self):
        rows = self.payload['mixed.py']
        closure = {'mixed.py': [next(row for row in rows if row['name'] == 'containing')]}
        result = self.lint_command(closure)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('containing.nested_above (4) exceeds maximum 3', result.stdout)
        benign = {'mixed.py': [next(row for row in rows if row['name'] == 'benign')]}
        result = self.lint_command(benign)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.output / '_passed').is_file())

    def test_conflicting_duplicate_unsupported_or_malformed_blocks_refuse(self):
        cases = [[], {'mixed.py': 'error'}, {'mixed.py': [{'type': 'unsupported'}]}]
        duplicate = copy.deepcopy(self.payload)
        method = next(row for row in duplicate['mixed.py'] if row['type'] == 'method' and row['name'] == 'method_above')
        method['complexity'] += 1
        cases.append(duplicate)
        invalid = copy.deepcopy(self.payload); invalid['mixed.py'][0]['complexity'] = True; cases.append(invalid)
        for payload in cases:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                complexity.interpret(json.dumps(payload), 3)
            result = self.lint_command(payload)
            self.assertNotEqual(result.returncode, 0)
        with self.assertRaises(ValueError):
            complexity.interpret('{"mixed.py":[],"mixed.py":[]}', 3)

    def test_json_producer_failure_and_unavailable_output_do_not_publish_success(self):
        # Exercise only the JSON-stage failure; the text Radon stage succeeds.
        tool = self.root / 'json-producer.py'
        tool.write_text("import sys\nif '-j' in sys.argv:\n print('{}');raise SystemExit(17)\n")
        result = subprocess.run([self.make, '--no-print-directory', '-f', str(self.lint), 'lint-artifacts',
                                 f'RADON={sys.executable} -B {tool}'], cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.output / '_passed').exists())
        evidence = json.loads((self.output / 'radon-json.result.json').read_text())
        self.assertEqual((evidence['tool_exit_code'], evidence['status']), (17, 'failed'))
        self.assertEqual((self.output / 'radon-threshold.log').read_text(), '')

    def test_valid_empty_json_is_not_a_failed_producer(self):
        result = self.lint_command({})
        self.assertEqual(result.returncode, 0, result.stderr)
        evidence = json.loads((self.output / 'radon-json.result.json').read_text())
        self.assertEqual((evidence['tool_exit_code'], evidence['status'], evidence['decisions']), (0, 'passed', []))

    def test_failed_text_report_cannot_be_masked_by_successful_json(self):
        benign = {'mixed.py': [next(row for row in self.payload['mixed.py'] if row['name'] == 'benign')]}
        self.assertEqual(self.lint_command(benign).returncode, 0)
        self.assertTrue((self.output / '_passed').exists())
        self.assertEqual(json.loads((self.output / 'radon-json.result.json').read_text())['status'], 'passed')
        tool = self.root / 'text-producer.py'
        tool.write_text("import sys\nif '-j' in sys.argv:\n print('{}');raise SystemExit(0)\nprint('current Radon diagnostic',file=sys.stderr)\nraise SystemExit(17)\n")
        result = subprocess.run([self.make, '--no-print-directory', '-f', str(self.lint), 'lint-artifacts',
                                 f'RADON={sys.executable} -B {tool}'], cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.output / '_passed').exists())
        self.assertIn('current Radon diagnostic', (self.output / 'radon.log').read_text())
        self.assertEqual(json.loads((self.output / 'radon-json.result.json').read_text())['status'], 'pending')
        self.assertEqual((self.output / 'radon-threshold.log').read_text(), '')

    def test_lint_pre_hook_failure_invalidates_prior_success_and_radon_decision(self):
        benign = {'mixed.py': [next(row for row in self.payload['mixed.py'] if row['name'] == 'benign')]}
        self.assertEqual(self.lint_command(benign).returncode, 0)
        with self.lint.open('a') as stream:
            stream.write(f'SELF_MAKE := {self.make} --no-print-directory -f {self.lint}\n.PHONY: failed-hook\nfailed-hook:\n\t@echo current lint hook diagnostic; exit 17\n')
        result = subprocess.run([self.make, '--no-print-directory', '-f', str(self.lint), 'lint-artifacts',
                                 'LINT_PRE_TARGETS=failed-hook'], cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.output / '_passed').exists())
        self.assertEqual(json.loads((self.output / 'radon-json.result.json').read_text())['status'], 'pending')
        self.assertIn('current lint hook diagnostic', result.stdout)

    def test_missing_lint_runtime_invalidates_evidence_before_prerequisite_failure(self):
        benign = {'mixed.py': [next(row for row in self.payload['mixed.py'] if row['name'] == 'benign')]}
        for parallel in (False, True):
            self.assertEqual(self.lint_command(benign).returncode, 0)
            result = subprocess.run([self.make, '--no-print-directory', *(['-j2'] if parallel else []),
                                     '-f', str(self.lint), 'lint-artifacts', 'VENV_PYTHON=/nonexistent/bijux-python'],
                                    cwd=self.root, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((self.output / '_passed').exists())
            self.assertEqual(json.loads((self.output / 'radon-json.result.json').read_text())['status'], 'pending')

    def test_interrupted_lint_text_stage_retains_diagnostic_without_prior_success(self):
        benign = {'mixed.py': [next(row for row in self.payload['mixed.py'] if row['name'] == 'benign')]}
        self.assertEqual(self.lint_command(benign).returncode, 0)
        self.modes['radon'] = {'interrupt': True, 'stdout': 'current incomplete Radon diagnostic\n'}
        original = self.makefile
        self.makefile = self.lint
        try:
            result = self.command(target='lint-artifacts', interrupt=True)
        finally:
            self.makefile = original
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.output / '_passed').exists())
        self.assertEqual(json.loads((self.output / 'radon-json.result.json').read_text())['status'], 'pending')
        self.assertIn('current incomplete Radon diagnostic', (self.output / 'radon.log').read_text())
        self.assertEqual((self.output / 'radon-threshold.log').read_text(), '')

    def test_missing_helper_runtime_cannot_retain_prior_lint_success(self):
        benign = {'mixed.py': [next(row for row in self.payload['mixed.py'] if row['name'] == 'benign')]}
        self.assertEqual(self.lint_command(benign).returncode, 0)
        result = subprocess.run([self.make, '--no-print-directory', '-f', str(self.lint), 'lint-artifacts',
                                 'PYTHON=/nonexistent/bijux-quality-python'], cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.output / '_passed').exists())
        self.assertFalse((self.output / 'radon-json.result.json').exists())
        self.assertFalse((self.output / 'radon-threshold.log').exists())
        self.assertIn('bijux-quality-python', result.stderr)

    def test_successful_json_producer_with_no_output_is_invalid_evidence(self):
        tool = self.root / 'empty-producer.py'
        tool.write_text('raise SystemExit(0)\n')
        result = subprocess.run([self.make, '--no-print-directory', '-f', str(self.lint), 'lint-artifacts',
                                 f'RADON={sys.executable} -B {tool}'], cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.output / '_passed').exists())
        evidence = json.loads((self.output / 'radon-json.result.json').read_text())
        self.assertEqual((evidence['tool_exit_code'], evidence['status']), (0, 'invalid'))
