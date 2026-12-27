"""Native Cargo/nextest selection stays authoritative for crates and test cases."""
from __future__ import annotations

import copy
import importlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared/bijux-makes"))
NEXTEST = importlib.import_module("gate_reporting.nextest_observer")
IDENTITY = importlib.import_module("gate_reporting.identity")
WRAPPER = ROOT / "shared/bijux-makes/scripts/gate_nextest.py"


class NextestInventoryTests(unittest.TestCase):
    def test_only_native_matches_enter_expected_population(self):
        value = {"rust-suites": {"crate": {"status": "listed", "package-name": "crate", "binary-path": "/binary",
            "testcases": {"fast": {"filter-match": {"status": "matches"}},
                          "slow": {"filter-match": {"status": "mismatch", "reason": "expression"}}}}}}
        tests, exclusions, binaries, packages = NEXTEST.inventory(value)
        self.assertEqual(tests, ['["crate","fast"]'])
        self.assertEqual(exclusions[0]["reason"], "native nextest: expression")
        self.assertTrue(exclusions[0]["required"])
        self.assertEqual(binaries, ["/binary"])
        self.assertEqual(packages, ["crate"])
        value["rust-suites"]["crate"]["status"] = "skipped"
        with self.assertRaises(ValueError):
            NEXTEST.inventory(value)

    def test_unhandled_native_options_refuse_without_guessing_their_selection(self):
        for command in [["cargo", "nextest", "run", "--partition", "count:1/2"],
                        ["cargo", "nextest", "run", "--archive-file", "unbound.tar.zst"],
                        ["cargo", "nextest", "run", "--features"], ["cargo", "test"]]:
            with self.subTest(command=command), self.assertRaises(ValueError):
                NEXTEST.arguments(command)


class NativeNextestMembershipTests(unittest.TestCase):
    def setUp(self):
        directory = ROOT / "artifacts/gate-membership/nextest-tests"
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=directory)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.available = bool(shutil.which("cargo-nextest") and shutil.which("cargo") and shutil.which("rustc"))
        (self.root / "Cargo.toml").write_text('[workspace]\nmembers = ["alpha", "beta", "gamma"]\nresolver = "2"\n')
        (self.root / "nextest.toml").write_text('[store]\ndir = "artifacts/nextest"\n[profile.default.junit]\npath = "junit.xml"\n')
        for name in ("alpha", "beta", "gamma"):
            crate = self.root / name
            (crate / "src").mkdir(parents=True)
            (crate / "Cargo.toml").write_text(f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n')
            (crate / "src/lib.rs").write_text('#[test]\nfn fast_case() { assert_eq!(2 + 2, 4); }\n'
                                             '#[test]\nfn slow_case() { assert!(true); }\n'
                                             '#[test]\n#[ignore]\nfn ignored_case() { assert!(true); }\n')
        if self.available:
            subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "add", "--", "Cargo.toml", "nextest.toml", "alpha", "beta", "gamma",
                        *( ["Cargo.lock"] if self.available else [])], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=bijux-fixture", "-c",
                        "user.email=fixture@invalid.example", "commit", "--quiet", "-m", "test(checks): bind native Rust workspace"], check=True)

    def execute(self, selectors):
        report = self.root / "artifacts/report"
        environment = dict(os.environ, BIJUX_GATE_SOURCE_ROOT=str(self.root), BIJUX_GATE_REPORT_DIR=str(report),
                           CARGO_TERM_COLOR="never", PYTHONDONTWRITEBYTECODE="1")
        command = ["cargo", "nextest", "run", *selectors, "--all-features", "--locked", "--offline",
                   "--config-file", "nextest.toml", "--target-dir", str(self.root / "artifacts/target"),
                   "--profile", "default", "--retries", "0"]
        result = subprocess.run([sys.executable, str(WRAPPER), *command], cwd=self.root, env=environment,
                                text=True, capture_output=True)
        decisions = sorted(report.glob("nextest-*/decision.json"))
        return result, json.loads(decisions[0].read_text()) if decisions else None, report

    def test_native_crate_group_and_workspace_membership_or_missing_tools_refuse(self):
        selectors = [(["-p", "alpha"], 3, False), (["-p", "alpha", "-p", "beta"], 6, False), (["--workspace"], 9, True)]
        for index, (packages, count, workspace) in enumerate(selectors):
            result, decision, report = self.execute([*packages, "--run-ignored", "all"])
            if not self.available:
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(decision)
                return
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(decision["complete_required_decision"])
            self.assertEqual(decision["complete_workspace"], workspace)
            self.assertEqual(len(decision["outcomes"][0]["tests"]), count)
            print(json.dumps({"native_nextest_cases": count, "scope": decision["decision_scope"],
                              "elapsed_seconds": decision["outcomes"][0]["elapsed_seconds"], "release_decision": False}), flush=True)
            (report / next(path.name for path in report.iterdir())).rename(self.root / f"artifacts/retained-{index}")

    def test_native_fast_lane_exclusions_do_not_complete(self):
        result, decision, _ = self.execute(["--workspace", "-E", "not test(slow)"])
        if not self.available:
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(decision["selected_gate_passed"])
        self.assertFalse(decision["complete_required_decision"])
        self.assertEqual(len(decision["outcomes"][0]["tests"]), 3)
        self.assertEqual(len(decision["exclusions"]), 6)

    def test_real_compiled_products_reject_each_changed_identity_and_modified_bytes(self):
        result, decision, report = self.execute(["--workspace", "--run-ignored", "all"])
        if not self.available:
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        receipt = json.loads(next(report.glob("nextest-*/compiled-products.json")).read_text())
        self.assertEqual(len(IDENTITY.verify_artifacts(receipt, receipt["context"])), 3)
        for dimension in ("source", "lockfiles", "compiler", "target", "features", "configuration"):
            changed = copy.deepcopy(receipt["context"])
            changed[dimension] = "different actual producer context"
            with self.subTest(dimension=dimension), self.assertRaises(ValueError):
                IDENTITY.verify_artifacts(receipt, changed)
        binary = Path(next(iter(receipt["members"])))
        binary.write_bytes(b"changed compiled product")
        with self.assertRaises(ValueError):
            IDENTITY.verify_artifacts(receipt, receipt["context"])
