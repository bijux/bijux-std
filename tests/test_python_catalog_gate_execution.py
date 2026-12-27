"""Run the actual package catalog/dispatcher and native pytest through one gate."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REPORTER = ROOT / "shared/bijux-makes/scripts/gate_report.py"


class PythonCatalogGateExecutionTests(unittest.TestCase):
    def setUp(self):
        directory = ROOT / "artifacts/gate-membership/catalog-tests"
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=directory)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.python = os.environ.get("BIJUX_GATE_NATIVE_PYTHON", sys.executable)
        self.available = subprocess.run([self.python, "-c", "import pytest"], capture_output=True).returncode == 0
        self.make = shutil.which("gmake") or shutil.which("make")
        shutil.copytree(ROOT / "shared/bijux-makes", self.root / ".bijux/shared/bijux-makes", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        source = ROOT / "shared/bijux-makes-py"
        for name in ("package-catalog.mk", "root/package-dispatch.mk", "ci/test.mk", "ci/util.mk"):
            target = self.root / "makes/bijux-py" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, target)
        (self.root / "pytest.ini").write_text('[pytest]\n')
        profiles = self.root / "makes/packages"
        profiles.mkdir()
        for name in ("alpha", "beta", "gamma"):
            tests = self.root / "packages" / name / "tests"
            tests.mkdir(parents=True)
            (tests / ("test_" + name + ".py")).write_text(f'def test_{name}():\n    assert 2 + 2 == 4\n')
            (profiles / (name + ".mk")).write_text(f'''TEST_PYTHON := {self.python}
PYTEST_CONFIG := $(MONOREPO_ROOT)/pytest.ini
PYTEST_ROOTDIR := $(MONOREPO_ROOT)
BIJUX_GATE_PYTEST_SCRIPT := $(MONOREPO_ROOT)/.bijux/shared/bijux-makes/scripts/gate_pytest.py
ENABLE_BENCH := 0
include $(ROOT_MAKE_DIR)/bijux-py/ci/test.mk
PYTEST_FLAGS := -o cache_dir=$(PROJECT_ARTIFACTS_DIR)/cache --junitxml=$(PROJECT_ARTIFACTS_DIR)/junit.xml
''')
        (self.root / "Makefile").write_text('''MONOREPO_ROOT := $(CURDIR)
ROOT_MAKE_DIR := $(CURDIR)/makes
ROOT_MAKEFILE_DIR := $(ROOT_MAKE_DIR)
ROOT_ARTIFACTS_DIR := $(CURDIR)/artifacts/root
ROOT_PACKAGE_PROFILE_DIR := $(ROOT_MAKE_DIR)/packages
ROOT_TARGET_SHARED_ENV_test := 0
PACKAGE_RECORDS := alpha|test,check|alpha.mk beta|test,check|beta.mk gamma|check|gamma.mk
PACKAGE_ALIASES := chosen=beta
include makes/bijux-py/package-catalog.mk
include makes/bijux-py/root/package-dispatch.mk
.PHONY: clean-root-artifacts
clean-root-artifacts:
\t@true
''')
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "add", "--", ".bijux", "Makefile", "makes", "packages", "pytest.ini"], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=bijux-fixture", "-c",
                        "user.email=fixture@invalid.example", "commit", "--quiet", "-m", "test(checks): bind native Python catalog consumer"], check=True)

    def test_actual_package_alias_group_and_workspace_use_existing_dispatch(self):
        for label, assignments, expected in [
            ("package", ["PACKAGE=chosen"], {"beta"}),
            ("group", [], {"alpha", "beta"}),
            ("workspace", ["ROOT_TARGET_GROUPS_test=all"], {"alpha", "beta", "gamma"}),
        ]:
            command = [sys.executable, str(REPORTER), "run", "--repo", str(self.root), "--make", self.make,
                       "--target", "test", "--output", "artifacts/" + label]
            for assignment in assignments:
                command += ["--set", assignment]
            result = subprocess.run(command, cwd=self.root,
                env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"), text=True, capture_output=True)
            decision_path = self.root / "artifacts" / label / "execution/decision.json"
            self.assertTrue(decision_path.is_file(), result.stderr)
            decision = json.loads(decision_path.read_text())
            if not self.available:
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(decision["complete_required_decision"])
                return
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout + decision_path.with_name("make.log").read_text())
            self.assertTrue(decision["complete_required_decision"])
            self.assertEqual(decision["complete_workspace"], label == "workspace")
            self.assertFalse(decision["unsupported_recursive_recipes"])
            actual = {row["selection"]["scope"]["package"] for row in decision["native_tests"]["sessions"]}
            self.assertEqual(actual, expected)
            self.assertEqual(len(decision["native_tests"]["required_population"]), len(expected))
            print(json.dumps({"native_python_catalog": label, "packages": sorted(actual),
                              "complete_configured_gate": True, "elapsed_seconds": decision["elapsed_seconds"],
                              "release_decision": False}), flush=True)
