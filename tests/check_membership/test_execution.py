"""The public report entrypoint executes native Make and reconciles its test session."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
REPORTER = ROOT / "shared/bijux-makes/scripts/gate_report.py"
PYTEST = ROOT / "shared/bijux-makes/scripts/gate_pytest.py"


class GateReportExecutionTests(unittest.TestCase):
    def setUp(self):
        directory = ROOT / "artifacts/gate-membership/interface-tests"
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=directory)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.python = os.environ.get("BIJUX_GATE_NATIVE_PYTHON", sys.executable)
        self.available = subprocess.run([self.python, "-c", "import pytest"], capture_output=True).returncode == 0
        import shutil
        self.make = shutil.which("gmake") or shutil.which("make")

    def repository(self, recipe):
        (self.root / "Makefile").write_text(f'.PHONY: all test\nPYTEST := "{self.python}" "{PYTEST}"\nall: test\ntest:\n\t@{recipe}\n')
        (self.root / "test_native.py").write_text('def test_native():\n    assert 2 + 2 == 4\n')
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "add", "--", "Makefile", "test_native.py"], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=bijux-fixture", "-c",
                        "user.email=fixture@invalid.example", "commit", "--quiet", "-m", "test(checks): bind report entrypoint input"], check=True)

    def invoke(self, operation):
        return subprocess.run([sys.executable, str(REPORTER), operation, "--repo", str(self.root), "--make", self.make,
                               "--target", "all", "--output", "artifacts/report"], cwd=self.root,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"),
                              text=True, capture_output=True)

    def test_plan_does_not_execute_selected_recipes(self):
        self.repository("touch must-not-run")
        result = self.invoke("plan")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "must-not-run").exists())
        self.assertFalse(json.loads(result.stdout)["executed"])

    def test_native_make_and_pytest_are_bound_or_missing_tool_refuses(self):
        self.repository("$(PYTEST) -q -o cache_dir=artifacts/pytest-cache")
        result = self.invoke("run")
        decision = json.loads((self.root / "artifacts/report/execution/decision.json").read_text())
        if not self.available:
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(decision["selected_gate_passed"])
            return
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertTrue(decision["selected_gate_passed"])
        self.assertTrue(decision["complete_required_decision"])
        self.assertEqual(decision["native_tests"]["required_population"][0]["id"], "pytest:test")

    def test_missing_native_session_cannot_be_replaced_with_recipe_success(self):
        self.repository("echo '$(PYTEST) was disabled'")
        result = self.invoke("run")
        decision = json.loads((self.root / "artifacts/report/execution/decision.json").read_text())
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(decision["complete_required_decision"])
        self.assertEqual(decision["native_tests"]["missing"], ["pytest:test"])

    def test_braced_pytest_requires_the_same_native_session(self):
        self.repository("echo '${PYTEST} was disabled'")
        result = self.invoke("run")
        decision = json.loads((self.root / "artifacts/report/execution/decision.json").read_text())
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(decision["native_tests"]["missing"], ["pytest:test"])

    def test_shell_comment_does_not_invent_a_native_session(self):
        self.repository("true # $(PYTEST) is only a shell comment")
        result = self.invoke("run")
        decision = json.loads((self.root / "artifacts/report/execution/decision.json").read_text())
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertTrue(decision["complete_required_decision"])
        self.assertEqual(decision["native_tests"]["required_population"], [])

    def test_braced_pytest_executes_the_native_positive(self):
        self.repository("${PYTEST} -q -o cache_dir=artifacts/pytest-cache")
        result = self.invoke("run")
        decision = json.loads((self.root / "artifacts/report/execution/decision.json").read_text())
        self.assertEqual(result.returncode, 0 if self.available else 2, result.stderr + result.stdout)
        self.assertEqual(decision["complete_required_decision"], self.available)
        self.assertEqual(decision["native_tests"]["required_population"][0]["id"], "pytest:test")

    def test_public_native_make_interface_preserves_selection_and_executes(self):
        import shutil
        self.repository("$(PYTEST) -q -o cache_dir=artifacts/pytest-cache")
        shutil.copytree(ROOT / "shared/bijux-makes", self.root / ".bijux/shared/bijux-makes",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        makefile = self.root / "Makefile"
        makefile.write_text(makefile.read_text() + "\nPROJECT_ROOT := $(CURDIR)\ninclude .bijux/shared/bijux-makes/reporting.mk\n")
        subprocess.run(["git", "add", "--", "Makefile", ".bijux"], cwd=self.root, check=True)
        subprocess.run(["git", "-c", "user.name=bijux-fixture", "-c", "user.email=fixture@invalid.example", "commit", "--quiet",
                        "-m", "test(checks): bind public Make reporting interface"], cwd=self.root, check=True)
        result = subprocess.run([self.make, "--no-print-directory", "gate-run", "GATE_TARGETS=all",
                                 "GATE_REPORT_PATH=" + str(self.root / "artifacts/interface")], cwd=self.root,
                                env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"),
                                text=True, capture_output=True)
        path = self.root / "artifacts/interface/execution/decision.json"
        self.assertTrue(path.is_file(), result.stdout + result.stderr)
        decision = json.loads(path.read_text())
        self.assertEqual(result.returncode, 0 if self.available else 2, result.stdout + result.stderr)
        self.assertEqual(decision["complete_required_decision"], self.available)
