"""Green subsets cannot replace required check, test or compiled-product identities."""
from __future__ import annotations

import copy
import importlib
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared/bijux-makes"))
IDENTITY = importlib.import_module("gate_reporting.identity")
MEMBERSHIP = importlib.import_module("gate_reporting.membership")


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
