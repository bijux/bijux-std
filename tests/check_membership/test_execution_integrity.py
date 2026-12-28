"""Terminal decisions preserve cancellation, source identity and native shell duties."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from .test_membership import EXECUTION, IDENTITY, MAKE_GRAPH, NativeMakeFixture


class ExecutionIntegrityTests(NativeMakeFixture):
    def graph(self):
        makefile = self.repository(".PHONY: all\nall:\n\t@true\n")
        return MAKE_GRAPH.discover(self.root, makefile, ["all"], self.root / "artifacts/selection", make=self.make)

    def controlled(self, graph, name, *, cancel=False, terminal=None, unknown=0, identical=False):
        """Control only the process/observation boundary; these are synthetic frames."""
        real_loads = json.loads
        comparisons = []

        class Counted(dict):
            def __eq__(self, other):
                comparisons.append(1)
                return super().__eq__(other)

        class Process:
            pid = 2147483647

            def __init__(self, command, **options):
                self.command, self.waits = command, 0
                config = real_loads(Path(options["env"]["BIJUX_GATE_OBSERVER"]).read_text())
                for index in range(unknown + 1):
                    identifier = f"frame-{index:04d}"
                    log = Path(config["logs"]) / (identifier + ".log")
                    log.write_bytes(b"controlled recipe frame\n")
                    row = {"directory": str(graph["directory"]), "target": "all" if index == 0 else "unknown",
                           "selection_sha256": config["selection_sha256"], "status": "passed", "exit_code": 0,
                           "logger_exit_code": 0, "log_sha256": IDENTITY.file_digest(log),
                           "event_serial": 0 if identical else index}
                    (Path(config["events"]) / (identifier + ".json")).write_text(json.dumps(row))

            def wait(self, timeout=None):
                self.waits += 1
                if cancel and self.waits == 1:
                    raise subprocess.TimeoutExpired(self.command, timeout)
                return 0

        def counted(body, *args, **kwargs):
            value = real_loads(body, *args, **kwargs)
            return Counted(value) if isinstance(value, dict) and "target" in value else value

        states = [graph["source"], terminal or graph["source"]]
        # A third read deliberately differs: the decision must use exactly one
        # terminal snapshot, rather than producing a contradictory receipt.
        changed = {**graph["source"], "snapshot_sha256": "0" * 64}
        with patch.object(EXECUTION.subprocess, "Popen", side_effect=Process), \
             patch.object(EXECUTION.os, "killpg") as killed, \
             patch.object(EXECUTION, "source", side_effect=[*states, changed]) as observed, \
             patch.object(EXECUTION.json, "loads", side_effect=counted):
            result = EXECUTION.run(graph, self.root / ("artifacts/" + name), timeout=.01 if cancel else None)
        return result, observed.call_count, len(comparisons), killed.call_count

    def test_timeout_vetoes_success_even_when_child_and_all_frames_pass(self):
        graph = self.graph()
        ordinary, _, _, _ = self.controlled(graph, "ordinary")
        self.assertTrue(ordinary["complete_required_decision"])
        result, _, _, signals = self.controlled(graph, "cancelled", cancel=True)
        self.assertEqual(result["native_make_exit_code"], 0)
        self.assertTrue(result["cancelled"])
        self.assertEqual(signals, 1)
        self.assertTrue(all(row["status"] == "passed" for row in result["outcomes"]))
        self.assertFalse(result["selected_gate_passed"])
        self.assertFalse(result["complete_required_decision"])
        self.assertFalse(result["complete_workspace"])

    def test_one_terminal_source_snapshot_drives_both_verdict_and_receipt(self):
        graph = self.graph()
        stable, reads, _, _ = self.controlled(graph, "stable")
        self.assertEqual(reads, 2)  # initial admission plus one terminal observation
        self.assertTrue(stable["source_unchanged"])
        self.assertTrue(stable["complete_required_decision"])
        changed = {**graph["source"], "snapshot_sha256": "0" * 64}
        result, reads, _, _ = self.controlled(graph, "changed", terminal=changed)
        self.assertEqual(reads, 2)
        self.assertFalse(result["source_unchanged"])
        self.assertFalse(result["selected_gate_passed"])
        self.assertFalse(result["complete_required_decision"])

    def test_unknown_events_remain_distinct_without_pairwise_row_comparisons(self):
        graph = self.graph()
        for count in (32, 64):
            with self.subTest(count=count):
                result, _, comparisons, _ = self.controlled(graph, "unknown-" + str(count), unknown=count)
                self.assertEqual(len(result["unsupported_recursive_recipes"]), count)
                self.assertEqual(comparisons, 0)
                self.assertEqual(len(result["outcomes"][0]["physical_recipes"]), 1)
                self.assertFalse(result["selected_gate_passed"])
                self.assertFalse(result["complete_required_decision"])
        duplicate, _, _, _ = self.controlled(graph, "duplicate-unknown", unknown=2, identical=True)
        rows = duplicate["unsupported_recursive_recipes"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0], rows[1])

    def test_native_parent_and_child_keep_their_own_one_shell_recipe_counts(self):
        for parent_mode, child_mode in [(False, False), (False, True), (True, False), (True, True)]:
            with self.subTest(parent=parent_mode, child=child_mode):
                nested = self.root / (str(int(parent_mode)) + "-" + str(int(child_mode)))
                nested.mkdir()
                original, self.root = self.root, nested
                try:
                    (nested / "packages/child").mkdir(parents=True)
                    (nested / "makes").mkdir()
                    child = nested / "makes/child.mk"
                    child.write_text((".ONESHELL:\n" if child_mode else "") + "SHELL := /bin/sh\n.SHELLFLAGS := -c\n"
                                     + ".PHONY: check\ncheck:\n\t@echo first-child-duty\n\t@echo second-child-duty\n")
                    parent = (".ONESHELL:\n" if parent_mode else "") + """SHELL := /bin/sh
.SHELLFLAGS := -c
BIJUX_PY_ROOT_DISPATCH := 1
ALL_PACKAGES := child
PACKAGE_PROFILE_MAPPINGS := child=makes/child.mk
ROOT_PACKAGE_TARGETS := check
ROOT_TARGET_PACKAGES_check := child
ROOT_TARGET_SHARED_ENV_check := 0
ROOT_PACKAGE_CLEANUP_TARGET := cleanup
.PHONY: check cleanup
check:
	@$(MAKE) --no-print-directory cleanup
	@$(MAKE) --no-print-directory -C packages/child -f ../../makes/child.mk check
cleanup:
	@true
"""
                    makefile = self.repository(parent)
                    subprocess.run(["git", "-C", str(nested), "add", "--", "makes/child.mk"], check=True)
                    subprocess.run(["git", "-C", str(nested), "-c", "user.name=bijux-fixture", "-c",
                                    "user.email=fixture@invalid.example", "commit", "--quiet", "-m",
                                    "test(checks): bind native child shell"], check=True)
                    graph = MAKE_GRAPH.discover(nested, makefile, ["check"], nested / "artifacts/selection", make=self.make)
                    result = EXECUTION.run(graph, nested / "artifacts/execution")
                    self.assertTrue(result["complete_required_decision"], (nested / "artifacts/execution/make.log").read_text())
                    row = next(row for row in result["outcomes"] if row["id"].endswith("/check"))
                    self.assertEqual(row["expected_recipe_count"], 1 if child_mode else 2)
                    self.assertEqual(len(row["physical_recipes"]), row["expected_recipe_count"])
                    parent_row = next(row for row in result["outcomes"] if row["id"] == "check")
                    self.assertEqual(parent_row["expected_recipe_count"], 1 if parent_mode else 2)
                finally:
                    self.root = original

    def test_native_one_shell_keeps_configured_shell_error_policy(self):
        makefile = self.repository(".ONESHELL:\nSHELL := /bin/sh\n.SHELLFLAGS := -ec\n.PHONY: all\nall:\n\t@false\n\t@echo must-not-run\n")
        graph = MAKE_GRAPH.discover(self.root, makefile, ["all"], self.root / "artifacts/selection", make=self.make)
        result = EXECUTION.run(graph, self.root / "artifacts/execution")
        self.assertFalse(result["selected_gate_passed"])
        self.assertNotEqual(result["native_make_exit_code"], 0)
        self.assertNotIn("must-not-run", (self.root / "artifacts/execution/make.log").read_text())
