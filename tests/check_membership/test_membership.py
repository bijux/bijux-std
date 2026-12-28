"""Green subsets cannot replace required check, test or compiled-product identities."""
from __future__ import annotations

import copy
import importlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "shared/bijux-makes"))
IDENTITY = importlib.import_module("gate_reporting.identity")
MEMBERSHIP = importlib.import_module("gate_reporting.membership")
MAKE_GRAPH = importlib.import_module("gate_reporting.make_graph")
EXECUTION = importlib.import_module("gate_reporting.execution")


class GateMembershipTests(unittest.TestCase):
    def selection(self):
        return {"schema_version": 1, "coverage": "complete-configured-scope",
                "source": {"commit": "a" * 40, "snapshot_sha256": "b" * 64},
                "obligations": [{"id": "fmt"}, {"id": "test", "tests": ["package::one", "package::two"]}],
                "tools": [{"command": ["native-tool"], "status": "available"}], "exclusions": []}

    def receipts(self, selection):
        return [{"id": row["id"], "selection_sha256": IDENTITY.digest(selection), "status": "passed",
                 "exit_code": 0, "logger_exit_code": 0, **({"tests": row["tests"]} if "tests" in row else {})}
                for row in selection["obligations"]]

    def test_complete_scope_requires_every_independent_obligation_and_test(self):
        plan = self.selection()
        result = MEMBERSHIP.aggregate(plan, self.receipts(plan))
        self.assertTrue(result["complete_required_decision"])
        self.assertFalse(result["release_decision"])
        result = MEMBERSHIP.aggregate(plan, self.receipts(plan)[:1])
        self.assertFalse(result["selected_gate_passed"])
        self.assertEqual(result["missing_obligations"], ["test"])

    def test_duplicate_unknown_unbound_or_incomplete_test_receipts_refuse(self):
        plan = self.selection()
        for change in [lambda rows: rows.append(copy.deepcopy(rows[0])),
                       lambda rows: rows[0].update(id="other"),
                       lambda rows: rows[0].update(selection_sha256="0" * 64),
                       lambda rows: rows[1].update(tests=["package::one"]),
                       lambda rows: rows[1].update(tests=["package::one", "package::one"]),
                       lambda rows: rows[0].update(logger_exit_code=23),
                       lambda rows: rows[0].update(exit_code=True)]:
            rows = self.receipts(plan)
            change(rows)
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                MEMBERSHIP.aggregate(plan, rows)

    def test_fast_lane_and_required_exclusions_are_not_a_complete_gate(self):
        for coverage, exclusions in [("fast-selected-scope", []),
                                     ("complete-configured-scope", [{"id": "slow-test", "reason": "native selector excluded it", "required": True}])]:
            plan = self.selection()
            plan.update(coverage=coverage, exclusions=exclusions)
            result = MEMBERSHIP.aggregate(plan, self.receipts(plan))
            self.assertTrue(result["selected_gate_passed"])
            self.assertFalse(result["complete_required_decision"])

    def test_unavailable_disabled_cancelled_and_skipped_dependencies_stay_explicit(self):
        plan = self.selection()
        for state in ["unavailable", "disabled", "cancelled", "not-run-policy", "skipped-dependency", "unsupported", "failed"]:
            rows = self.receipts(plan)
            rows[1].update(status=state, reason="native execution did not complete")
            result = MEMBERSHIP.aggregate(plan, rows)
            self.assertFalse(result["selected_gate_passed"])
            self.assertEqual(result["outcomes"][1]["status"], state)
        plan["tools"][0].update(status="unavailable", reason="executable not found")
        self.assertTrue(MEMBERSHIP.aggregate(plan, self.receipts(plan))["unavailable_tools"])

    def test_empty_or_duplicate_required_populations_refuse(self):
        for change in [lambda p: p.update(obligations=[]),
                       lambda p: p["obligations"].append(copy.deepcopy(p["obligations"][0])),
                       lambda p: p["obligations"][1].update(tests=[]),
                       lambda p: p["exclusions"].append({"id": "silent"}),
                       lambda p: p.update(schema_version=True)]:
            plan = self.selection()
            change(plan)
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                MEMBERSHIP.aggregate(plan, self.receipts(plan))

    def test_native_test_identities_are_nonempty_strings_before_reconciliation(self):
        invalid = [None, "", " \t", True, False, 0, 1, 1.5, [], {}]
        for value in invalid:
            plan = self.selection()
            plan["obligations"][1]["tests"] = [value]
            with self.subTest(value=value, population="selected"), self.assertRaises(ValueError):
                MEMBERSHIP.aggregate(plan, self.receipts(plan))
            with self.subTest(value=value, population="unexecuted"), self.assertRaises(ValueError):
                MEMBERSHIP.aggregate(plan, [])
            plan = self.selection()
            receipts = self.receipts(plan)
            receipts[1]["tests"] = [value]
            with self.subTest(value=value, population="observed"), self.assertRaises(ValueError):
                MEMBERSHIP.aggregate(plan, receipts)
        plan = self.selection()
        plan["obligations"][1]["tests"] = ["tests/path with spaces.py::test_case[λ]", "crate::native_case"]
        self.assertTrue(MEMBERSHIP.aggregate(plan, self.receipts(plan))["complete_required_decision"])

    def test_invalid_native_test_populations_cannot_hide_behind_failed_receipts(self):
        plan = self.selection()
        receipts = self.receipts(plan)
        receipts[1].update(status="failed", tests=[None])
        with self.assertRaises(ValueError):
            MEMBERSHIP.aggregate(plan, receipts)


class GateArtifactIdentityTests(unittest.TestCase):
    def setUp(self):
        directory = ROOT / "artifacts/gate-membership/tests"
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=directory)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def context(self):
        return IDENTITY.artifact_context(source_identity={"commit": "a" * 40, "snapshot_sha256": "b" * 64},
            lockfiles={"Cargo.lock": "c" * 64}, compiler={"status": "available", "version": "native compiler"},
            target="native-target", features=["feature-a"], configuration={"native-config": "d" * 64})

    def test_all_producer_context_dimensions_and_actual_artifact_bytes_are_required(self):
        artifact = self.root / "compiled"
        artifact.write_bytes(b"producer-owned compiled bytes")
        context = self.context()
        receipt = IDENTITY.artifact_receipt([artifact], context)
        self.assertEqual(IDENTITY.verify_artifacts(receipt, context), [str(artifact)])
        for key in ["source", "lockfiles", "compiler", "target", "features", "configuration"]:
            changed = copy.deepcopy(context)
            changed[key] = "different identity"
            with self.subTest(key=key), self.assertRaises(ValueError):
                IDENTITY.verify_artifacts(receipt, changed)
        artifact.write_bytes(b"different compiled bytes")
        with self.assertRaisesRegex(ValueError, "bytes differ"):
            IDENTITY.verify_artifacts(receipt, context)
        with self.assertRaises(ValueError):
            IDENTITY.verify_artifacts({"legacy": "success"}, context)

    def test_native_proxy_invocation_retains_argv_zero(self):
        native = self.root / "native-proxy"
        native.write_text('#!/bin/sh\nprintf "%s\\n" "$0:$1"\n')
        native.chmod(0o755)
        alias = self.root / "cargo-like"
        alias.symlink_to(native)
        result = IDENTITY.tool([str(alias), "--version"])
        self.assertEqual(result["status"], "available")
        self.assertIn("cargo-like:--version", result["version"])
        self.assertEqual(result["realpath"], str(native))

    def test_artifact_population_rejects_normalized_and_physical_aliases(self):
        artifact = self.root / "compiled"
        artifact.write_bytes(b"compiled product")
        (self.root / "nested").mkdir()
        hardlink = self.root / "compiled-link"
        os.link(artifact, hardlink)
        for alias in [str(self.root) + "/./compiled", str(self.root / "nested") + "/../compiled", str(hardlink)]:
            with self.subTest(alias=alias), self.assertRaises(ValueError):
                IDENTITY.artifact_receipt([str(artifact), alias], self.context())
        second = self.root / "compiled-copy"
        second.write_bytes(artifact.read_bytes())
        receipt = IDENTITY.artifact_receipt([artifact, second], self.context())
        self.assertEqual(len(receipt["members"]), 2)
        self.assertEqual(IDENTITY.verify_artifacts(receipt, self.context()), sorted([str(artifact), str(second)]))

    def test_recorded_artifact_population_cannot_collapse_aliases(self):
        artifact = self.root / "compiled"
        artifact.write_bytes(b"compiled product")
        receipt = IDENTITY.artifact_receipt([artifact], self.context())
        receipt["members"][str(self.root) + "/./compiled"] = copy.deepcopy(receipt["members"][str(artifact)])
        with self.assertRaises(ValueError):
            IDENTITY.verify_artifacts(receipt, self.context())

    def test_artifact_context_and_size_preserve_json_scalar_types(self):
        artifact = self.root / "compiled"
        artifact.write_bytes(b"x")
        context = self.context()
        context["configuration"]["enabled"] = False
        receipt = IDENTITY.artifact_receipt([artifact], context)
        changed = copy.deepcopy(receipt)
        changed["context"]["configuration"]["enabled"] = 0
        with self.assertRaises(ValueError):
            IDENTITY.verify_artifacts(changed, context)
        changed = copy.deepcopy(receipt)
        changed["members"][str(artifact)]["size"] = True
        with self.assertRaises(ValueError):
            IDENTITY.verify_artifacts(changed, context)
        reordered = dict(reversed(list(context.items())))
        self.assertEqual(IDENTITY.verify_artifacts(receipt, reordered), [str(artifact)])


class NativeMakeFixture(unittest.TestCase):
    def setUp(self):
        directory = ROOT / "artifacts/gate-membership/tests"
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=directory)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.make = shutil.which("gmake") or shutil.which("make")
        self.assertIsNotNone(self.make, "Native Make is required for this contract")

    def repository(self, content):
        makefile = self.root / "Makefile"
        makefile.write_text(content)
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "add", "--", "Makefile"], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=bijux-fixture", "-c",
                        "user.email=fixture@invalid.example", "commit", "--quiet", "-m", "test(checks): bind native fixture"], check=True)
        return makefile


class NativeMakeGraphTests(NativeMakeFixture):
    def test_target_specific_exports_are_metadata_and_selected_shell_overrides_refuse(self):
        makefile = self.repository(".PHONY: all\nall: export LABEL = actual-native-value\nall:\n\t@test \"$$LABEL\" = actual-native-value\n")
        graph = MAKE_GRAPH.discover(self.root, makefile, ["all"], self.root / "artifacts/selection", make=self.make)
        self.assertEqual(graph["targets"]["all"]["scoped_variables"], ["LABEL"])
        result = EXECUTION.run(graph, self.root / "artifacts/execution")
        self.assertTrue(result["selected_gate_passed"])
        makefile.write_text(".PHONY: all\nall: SHELL = /bin/sh\nall:\n\t@true\n")
        with self.assertRaisesRegex(ValueError, "Target-specific shell"):
            MAKE_GRAPH.discover(self.root, makefile, ["all"], self.root / "artifacts/refused", make=self.make)

    def test_native_make_owns_target_population_prerequisites_and_exclusions(self):
        makefile = self.repository(""".PHONY: all prepare check optional
ALL_PACKAGES := alpha beta
ROOT_TARGET_PACKAGES_all := alpha beta
all: prepare check
prepare:
\t@touch must-not-run
check: prepare
\t@false
optional:
\t@echo optional
""")
        result = MAKE_GRAPH.discover(self.root, makefile, ["all"], self.root / "artifacts/selection", make=self.make)
        self.assertEqual(set(result["targets"]), {"prepare", "check", "all"})
        self.assertEqual(result["targets"]["check"]["prerequisites"], ["prepare"])
        self.assertEqual(result["configuration"]["selected_packages_all"], "alpha beta")
        self.assertEqual(result["configuration"]["packages"], "alpha beta")
        self.assertTrue(result["targets"]["check"]["phony"])
        self.assertEqual(result["targets"]["check"]["recipes"], ["@false"])
        self.assertIn("optional", {row["id"] for row in result["exclusions"]})
        self.assertFalse((self.root / "must-not-run").exists())

    def test_missing_duplicate_cyclic_or_deferred_required_membership_refuses(self):
        for index, (content, goals) in enumerate([
            (".PHONY: all\nall: absent\n", ["all"]),
            (".PHONY: all\nall:\n", ["all", "all"]),
            (".PHONY: all other\nall: other\nother: all\n", ["all"]),
            (".SECONDEXPANSION:\n.PHONY: all\nall:\n", ["all"]),
        ]):
            fixture = self.root / str(index)
            fixture.mkdir()
            original = self.root
            self.root = fixture
            makefile = self.repository(content)
            with self.subTest(content=content), self.assertRaises(ValueError):
                MAKE_GRAPH.discover(fixture, makefile, goals, fixture / "artifacts/selection", make=self.make)
            self.root = original


class NativeMakeExecutionTests(NativeMakeFixture):
    def test_explicit_assignments_bind_receipts_at_the_same_output_path(self):
        import json
        makefile = self.repository(".PHONY: all\nall:\n\t@printf '%s\\n' '$(BUILD_FLAG)'\n")
        selections, receipts = [], []
        for value in ("alpha", "beta"):
            graph = MAKE_GRAPH.discover(self.root, makefile, ["all"], self.root / "artifacts/selection",
                                        make=self.make, assignments=["BUILD_FLAG=" + value])
            result = EXECUTION.run(graph, self.root / "artifacts/execution")
            self.assertTrue(result["complete_required_decision"])
            selections.append(json.loads((self.root / "artifacts/execution/selection.json").read_text()))
            receipts.append(json.loads((self.root / "artifacts/execution/receipts.json").read_text()))
            self.assertIn(value, (self.root / "artifacts/execution/make.log").read_text())
            (self.root / "artifacts/selection").rename(self.root / ("artifacts/selection-" + value))
            (self.root / "artifacts/execution").rename(self.root / ("artifacts/execution-" + value))
        self.assertNotEqual(IDENTITY.digest(selections[0]), IDENTITY.digest(selections[1]))
        with self.assertRaisesRegex(ValueError, "unbound"):
            MEMBERSHIP.aggregate(selections[1], receipts[0])

    def execute(self, text, *, policy="fail-fast", jobs=1, timeout=None):
        makefile = self.repository(text)
        graph = MAKE_GRAPH.discover(self.root, makefile, ["all"], self.root / "artifacts/selection", make=self.make)
        return EXECUTION.run(graph, self.root / "artifacts/execution", policy=policy, jobs=jobs, timeout=timeout)

    def test_native_success_and_empty_hook_are_distinct(self):
        result = self.execute(".PHONY: all one two\nall: one two\none:\n\t@printf one\\n\ntwo:\n\t@printf two\\n\n")
        self.assertTrue(result["complete_required_decision"])
        self.assertEqual(len(result["outcomes"][0]["physical_recipes"]), 1)
        self.assertEqual(result["native_make_exit_code"], 0)

    def test_fail_fast_retains_unrun_checks_and_collect_all_runs_independent_checks(self):
        for policy in ["fail-fast", "collect-all"]:
            with self.subTest(policy=policy):
                nested = self.root / policy
                nested.mkdir()
                original, self.root = self.root, nested
                result = self.execute(".PHONY: all fail blocked other\nall: blocked other\nblocked: fail\n\t@exit 0\nfail:\n\t@exit 19\nother:\n\t@echo observed\n", policy=policy)
                rows = {row["id"]: row for row in result["outcomes"]}
                self.assertFalse(result["selected_gate_passed"])
                self.assertEqual(rows["fail"]["physical_recipes"][0]["exit_code"], 19)
                self.assertEqual(rows["blocked"]["status"], "skipped-dependency")
                self.assertEqual(rows["other"]["status"], "passed" if policy == "collect-all" else "not-run-policy")
                self.root = original

    def test_parallel_failures_and_native_ignored_errors_do_not_pass(self):
        result = self.execute(".PHONY: all one two\nall: one two\none:\n\t-@exit 17\ntwo:\n\t-@exit 23\n", policy="collect-all", jobs=2)
        self.assertEqual(result["native_make_exit_code"], 0)
        self.assertFalse(result["selected_gate_passed"])
        self.assertEqual({row["physical_recipes"][0]["exit_code"] for row in result["outcomes"] if row["physical_recipes"]}, {17, 23})

    def test_logger_failure_propagates_when_the_native_command_passes(self):
        result = self.execute(".PHONY: all\nall:\n\t@rm -r artifacts/execution/recipes\n")
        self.assertFalse(result["selected_gate_passed"])
        row = result["outcomes"][0]["physical_recipes"][0]
        self.assertEqual(row["exit_code"], 0)
        self.assertEqual(row["logger_exit_code"], 74)
        self.assertNotEqual(result["native_make_exit_code"], 0)

    def test_cancellation_retains_started_and_unrun_population(self):
        result = self.execute(".PHONY: all one two\nall: one two\none:\n\t@sleep 30\ntwo:\n\t@exit 0\n", timeout=0.3)
        self.assertTrue(result["cancelled"])
        rows = {row["id"]: row for row in result["outcomes"]}
        self.assertEqual(rows["one"]["status"], "cancelled")
        self.assertEqual(rows["two"]["status"], "cancelled")
        self.assertFalse(result["complete_required_decision"])

    def test_unconfigured_hook_and_source_mutation_do_not_complete(self):
        result = self.execute(".PHONY: all empty mutate\nall: empty mutate\nempty:\nmutate:\n\t@echo changed >> Makefile\n")
        rows = {row["id"]: row for row in result["outcomes"]}
        self.assertEqual(rows["empty"]["status"], "disabled")
        self.assertFalse(result["source_unchanged"])
        self.assertFalse(result["complete_required_decision"])

    def test_recursive_unmapped_make_is_explicitly_unsupported(self):
        result = self.execute(".PHONY: all child\nall:\n\t+@$(MAKE) --no-print-directory child\nchild:\n\t@echo actual-child\n")
        self.assertTrue(result["unsupported_recursive_recipes"])
        self.assertFalse(result["complete_required_decision"])
