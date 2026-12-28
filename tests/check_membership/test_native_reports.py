"""Parent selection, native package membership and terminal receipts must agree."""
from __future__ import annotations

import copy
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "shared/bijux-makes"))
REPORTS = importlib.import_module("gate_reporting.native_reports")
IDENTITY = importlib.import_module("gate_reporting.identity")


class GateNativeReportTests(unittest.TestCase):
    def test_pytest_references_preserve_quotes_escapes_and_shell_comment_boundaries(self):
        self.graph = {"targets": {}, "goals": [], "configuration": {"rust_test_targets": "", "packages": ""}}
        for recipe, required in [("# $(PYTEST)", False), ("@true # ${PYTEST}", False),
                                 ("echo '# $(PYTEST)'", True), ('echo "# ${PYTEST}"', True),
                                 (r"echo \# $(PYTEST)", True), ("echo word#word $(PYTEST)", True),
                                 ("true;# $(PYTEST)", False), ("echo 'quoted'; ${PYTEST}", True),
                                 ("# ignored\n${PYTEST}", True)]:
            self.graph["targets"] = {"test": {"recipes": [recipe]}}
            with self.subTest(recipe=recipe):
                self.assertEqual(bool(REPORTS.expected(self.graph)), required)

    def setUp(self):
        root = ROOT / "artifacts/gate-membership/report-tests"
        root.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.directory.cleanup)
        self.output = Path(self.directory.name)
        self.graph = {"source": {"commit": "a" * 40, "snapshot_sha256": "b" * 64}, "targets": {}, "goals": ["test"],
            "configuration": {"packages": "alpha beta gamma", "package": "", "resolved_package": "",
                "rust_test_targets": "", "selected_packages_test": "alpha beta gamma", "test_component_test": "pytest"}}

    def session(self, package, suffix=""):
        path = self.output / ("pytest-" + package + suffix)
        path.mkdir()
        selection = {"schema_version": 1, "source": self.graph["source"], "parent_selection_sha256": "c" * 64,
            "scope": {"kind": "test-roots", "package": package}, "make_target": "test", "coverage": "complete-configured-scope",
            "obligations": [{"id": "pytest", "tests": ["native-case"]}], "tools": [], "exclusions": []}
        receipt = {"id": "pytest", "selection_sha256": IDENTITY.digest(selection), "status": "passed",
                   "exit_code": 0, "logger_exit_code": 0, "tests": ["native-case"]}
        (path / "selection.json").write_text(json.dumps(selection))
        (path / "receipt.json").write_text(json.dumps(receipt))
        return path

    def test_complete_expected_population_and_omission(self):
        for name in ("alpha", "beta", "gamma"):
            self.session(name)
        result = REPORTS.collect(self.graph, self.output, "c" * 64)
        self.assertTrue(result["complete_native_tests"])
        (self.output / "pytest-beta/selection.json").unlink()
        result = REPORTS.collect(self.graph, self.output, "c" * 64)
        self.assertFalse(result["selected_tests_passed"])
        self.assertEqual(result["missing"], ["package:beta:test"])

    def test_duplicate_unknown_source_and_parent_are_rejected(self):
        path = self.session("alpha")
        selection = json.loads((path / "selection.json").read_text())
        for change in [lambda value: value.update(parent_selection_sha256="different"),
                       lambda value: value.update(source={"commit": "different"}),
                       lambda value: value["scope"].update(package="other")]:
            modified = copy.deepcopy(selection)
            change(modified)
            (path / "selection.json").write_text(json.dumps(modified))
            with self.assertRaises(ValueError):
                REPORTS.collect(self.graph, self.output, "c" * 64)
        (path / "selection.json").write_text(json.dumps(selection))
        self.session("alpha", "-duplicate")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            REPORTS.collect(self.graph, self.output, "c" * 64)

    def test_native_catalog_alias_and_selected_group_are_not_a_second_roster(self):
        self.graph["configuration"].update(package="alias", resolved_package="beta")
        self.assertEqual([row["package"] for row in REPORTS.expected(self.graph)], ["beta"])
        self.graph["configuration"].update(package="", selected_packages_test="alpha gamma")
        self.assertEqual([row["package"] for row in REPORTS.expected(self.graph)], ["alpha", "gamma"])
        self.graph["configuration"]["selected_packages_test"] = "alpha alpha"
        with self.assertRaises(ValueError):
            REPORTS.expected(self.graph)

    def test_missing_terminal_receipt_and_explicit_native_refusal_do_not_pass(self):
        path = self.session("alpha")
        (path / "receipt.json").unlink()
        with self.assertRaises(ValueError):
            REPORTS.collect(self.graph, self.output, "c" * 64)

    def test_required_tool_absence_is_machine_readable_and_unbound_tool_refuses(self):
        for name in ("alpha", "beta", "gamma"):
            self.session(name)
        path = self.output / "tool-native.json"
        value = {"parent_selection_sha256": "c" * 64, "command": ["required-native-tool"],
                 "status": "unavailable", "reason": "executable not found"}
        path.write_text(json.dumps(value))
        result = REPORTS.collect(self.graph, self.output, "c" * 64)
        self.assertFalse(result["selected_tests_passed"])
        self.assertEqual(result["unavailable_tools"][0]["command"], ["required-native-tool"])
        value["parent_selection_sha256"] = "other"
        path.write_text(json.dumps(value))
        with self.assertRaises(ValueError):
            REPORTS.collect(self.graph, self.output, "c" * 64)
