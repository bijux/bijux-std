"""The installed pytest owns discovery, deselection and execution outcomes."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
WRAPPER = ROOT / "shared/bijux-makes/scripts/gate_pytest.py"


class NativePytestMembershipTests(unittest.TestCase):
    def setUp(self):
        directory = ROOT / "artifacts/gate-membership/pytest-tests"
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=directory)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.python = os.environ.get("BIJUX_GATE_NATIVE_PYTHON", sys.executable)
        self.available = subprocess.run([self.python, "-c", "import pytest"], capture_output=True).returncode == 0

    def execute(self, content, arguments=()):
        (self.root / "test_cases.py").write_text(content)
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "add", "--", "test_cases.py"], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=bijux-fixture", "-c",
                        "user.email=fixture@invalid.example", "commit", "--quiet", "-m", "test(checks): bind native pytest input"], check=True)
        output = self.root / "artifacts/report"
        environment = dict(os.environ, BIJUX_GATE_REPORT_DIR=str(output), BIJUX_GATE_SOURCE_ROOT=str(self.root),
                           PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
        result = subprocess.run([self.python, str(WRAPPER), "-q", "-o", "cache_dir=artifacts/cache", *arguments],
                                cwd=self.root, env=environment, text=True, capture_output=True)
        reports = sorted(output.glob("pytest-*/decision.json"))
        return result, json.loads(reports[0].read_text()) if reports else None

    def test_real_native_complete_collection_and_outcomes_or_explicit_missing_tool(self):
        result, report = self.execute("def test_one():\n    assert 2 + 2 == 4\ndef test_two():\n    assert 'native'.upper() == 'NATIVE'\n")
        if not self.available:
            self.assertNotEqual(result.returncode, 0)
            self.assertIsNone(report)
            return
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(report["complete_required_decision"])
        self.assertFalse(report["complete_workspace"])
        self.assertEqual(set(report["outcomes"][0]["tests"]), {"test_cases.py::test_one", "test_cases.py::test_two"})
        print(json.dumps({"native_pytest": self.python, "executed_tests": report["outcomes"][0]["tests"],
                          "scope": report["decision_scope"], "release_decision": report["release_decision"]}), flush=True)

    def test_native_deselection_never_becomes_complete(self):
        result, report = self.execute("def test_one():\n    assert True\ndef test_two():\n    assert True\n", ["-k", "one"])
        if self.available:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(report["selected_gate_passed"])
            self.assertFalse(report["complete_required_decision"])
            self.assertIn("test_cases.py::test_two", {row["id"] for row in report["exclusions"]})

    def test_native_fail_fast_records_omitted_execution(self):
        result, report = self.execute("def test_one():\n    assert False\ndef test_two():\n    assert True\n", ["--maxfail=1"])
        self.assertNotEqual(result.returncode, 0)
        if self.available:
            self.assertFalse(report["selected_gate_passed"])
            self.assertEqual(report["outcomes"][0]["not_run"], ["test_cases.py::test_two"])

    def test_native_collect_all_retains_both_failures(self):
        result, report = self.execute("def test_one():\n    assert False\ndef test_two():\n    assert False\n")
        self.assertNotEqual(result.returncode, 0)
        if self.available:
            self.assertFalse(report["selected_gate_passed"])
            self.assertEqual(len(report["outcomes"][0]["tests"]), 2)
            self.assertEqual(report["outcomes"][0]["not_run"], [])

    def test_skip_and_empty_selection_do_not_pass_complete(self):
        result, report = self.execute("import pytest\n@pytest.mark.skip(reason='native skip')\ndef test_one():\n    assert False\n")
        self.assertNotEqual(result.returncode, 0)
        if self.available:
            self.assertFalse(report["selected_gate_passed"])

    def test_native_no_selected_tests_is_explicit(self):
        result, report = self.execute("def test_one():\n    assert True\n", ["-k", "absent"])
        self.assertNotEqual(result.returncode, 0)
        if self.available:
            self.assertFalse(report["selected_gate_passed"])
            self.assertIn("native pytest selected no tests", {row["reason"] for row in report["exclusions"]})

    def test_native_precollection_ignore_is_an_explicit_required_exclusion(self):
        tests = self.root / "tests"
        tests.mkdir()
        (tests / "test_ok.py").write_text("def test_ok():\n    assert True\n")
        (tests / "test_hidden.py").write_text("def test_hidden():\n    assert False\n")
        result, report = self.execute("", ["tests", "--ignore=tests/test_hidden.py"])
        if self.available:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(report["selected_gate_passed"])
            self.assertFalse(report["complete_required_decision"])
            self.assertIn("native precollection control: ignore", {row["reason"] for row in report["exclusions"]})

    def test_native_conftest_precollection_hook_cannot_silently_complete(self):
        (self.root / "conftest.py").write_text('collect_ignore = ["test_hidden.py"]\n')
        (self.root / "test_hidden.py").write_text("def test_hidden():\n    assert False\n")
        result, report = self.execute("def test_ok():\n    assert True\n")
        if self.available:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse(report["complete_required_decision"])
            self.assertIn("native conftest precollection exclusion", {row["reason"] for row in report["exclusions"]})

    def test_native_norecursedirs_cannot_hide_a_source_test_file(self):
        hidden = self.root / "build"
        hidden.mkdir()
        (hidden / "test_hidden.py").write_text("def test_hidden():\n    assert False\n")
        result, report = self.execute("def test_ok():\n    assert True\n")
        if self.available:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse(report["complete_required_decision"])
            self.assertIn("configured native norecursedirs excludes a source test file", {row["reason"] for row in report["exclusions"]})
