"""Public browser evidence must bind unique shards and consistent JUnit outcomes."""
import base64
import copy
import hashlib
import json
import os
import runpy
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "shared/bijux-ci"))
from bijux_ci.reporting.browser import aggregate, verify_inputs
from tests.ci_reporting import test_browser as fixtures


class BrowserIntegrityTests(unittest.TestCase):
    def fixture(self):
        return fixtures.BrowserCoverageTests().fixture()

    def inputs(self, inventories, reports, junit):
        source = inventories[0]["source_identity"]
        return dict(source_identity=source,
            inventories=[{key: value for key, value in row.items() if key != "source_identity"}
                         for row in inventories],
            reports=[{key: value for key, value in row.items() if key != "source_identity"}
                     for row in reports],
            junit={name: base64.b64encode(body).decode() for name, body in junit.items()})

    def qualify(self, inventories, reports, junit):
        direct = aggregate(inventories, reports, junit_bytes=junit.__getitem__)
        self.assertEqual(direct, verify_inputs(self.inputs(inventories, reports, junit)))
        return direct

    def refuses(self, inventories, reports, junit):
        with self.assertRaises(ValueError):
            aggregate(inventories, reports, junit_bytes=junit.__getitem__)
        with self.assertRaises(ValueError):
            verify_inputs(self.inputs(inventories, reports, junit))

    def test_child_failure_error_and_skip_totals_cannot_hide_behind_clean_root(self):
        for attribute in ("failures", "errors", "skipped"):
            inventory, report, junit = self.fixture()
            junit = junit.replace(b'<testsuite hostname=',
                ('<testsuite ' + attribute + '="1" hostname=').encode())
            report["junit"]["sha256"] = hashlib.sha256(junit).hexdigest()
            with self.subTest(attribute=attribute):
                self.refuses([inventory], [report], {"owned.xml": junit})

    def test_one_junit_member_cannot_back_two_independent_fixture_scopes(self):
        inventory, report, junit = self.fixture()
        other_inventory, other_report = copy.deepcopy(inventory), copy.deepcopy(report)
        other_inventory["qualification_scope"] = other_report["qualification_scope"] = "search"
        self.refuses([inventory, other_inventory], [report, other_report], {"owned.xml": junit})
        other_report["junit"]["path"] = "search.xml"
        value = self.qualify([inventory, other_inventory], [report, other_report],
                            {"owned.xml": junit, "search.xml": junit})
        self.assertEqual(value["executed_cases"], 4)

    def test_duplicate_project_and_missing_scope_identity_refuse(self):
        inventory, report, junit = self.fixture()
        inventory["canonical_projects"].append(copy.deepcopy(inventory["canonical_projects"][0]))
        report["canonical_projects"] = copy.deepcopy(inventory["canonical_projects"])
        self.refuses([inventory], [report], {"owned.xml": junit})
        for scope in (None, "", 42, True):
            inventory, report, junit = self.fixture()
            inventory["qualification_scope"] = report["qualification_scope"] = scope
            with self.subTest(scope=scope):
                self.refuses([inventory], [report], {"owned.xml": junit})

    def test_malformed_result_metadata_never_credits_an_execution(self):
        for change in ({"retry": False}, {"errors": ""}, {"errors": {}},
                       {"annotations": [{"type": "browser-version", "description": 42}]},
                       {"annotations": [{"type": "browser-version", "description": ["qualified"]}]},
                       {"annotations": [{"type": "browser-version", "description": "   "}]},
                       {"duration_ms": -1}, {"duration_ms": float("nan")},
                       {"duration_ms": True}, {"title": False}):
            inventory, report, junit = self.fixture()
            report["results"][0].update(change)
            with self.subTest(change=change):
                self.refuses([inventory], [report], {"owned.xml": junit})

    def test_clean_multi_project_report_accepts_optional_child_totals(self):
        inventory, report, junit = self.fixture()
        inventory["canonical_projects"].append(dict(name="phone", engine="firefox", count=1))
        inventory["cases"].append(dict(id="three", project="phone", title="third"))
        report["canonical_projects"] = copy.deepcopy(inventory["canonical_projects"])
        report["assigned_project_names"].append("phone")
        report["expected_cases"] = copy.deepcopy(inventory["cases"])
        report["projects"]["phone"] = dict(expected=1, executed=1, passed=1, failed=0, skipped=0)
        report["results"].append(dict(case_id="three", project="phone", title="third", duration_ms=0,
            status="passed", retry=0, errors=[], annotations=[dict(type="browser-version", description="qualified")]))
        junit = junit.replace(b'<testsuites tests="2"', b'<testsuites tests="3"').replace(b'</testsuites>',
            b'<testsuite hostname="phone" tests="1" failures="0" errors="0" skipped="0"><testcase name="third"/></testsuite></testsuites>')
        report["junit"]["sha256"] = hashlib.sha256(junit).hexdigest()
        value = self.qualify([inventory], [report], {"owned.xml": junit})
        self.assertEqual(value["executed_cases"], 3)
        self.assertEqual(set(value["engine_versions"]), {"chromium", "firefox"})


class BrowserPackingBoundaryTests(unittest.TestCase):
    def setUp(self):
        owner = ROOT / "artifacts/native-ci-browser-tests"
        owner.mkdir(parents=True, exist_ok=True)
        directory = tempfile.TemporaryDirectory(dir=owner)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.artifacts = self.root / "artifacts/bijux-docs"
        self.inventories = []
        self.reports = []
        self.junit = []
        for scope in ("navigation", "search", "persisted-reader-history"):
            inventory, report, junit = fixtures.BrowserCoverageTests().fixture()
            inventory["qualification_scope"] = report["qualification_scope"] = scope
            path = self.artifacts / "inventories" / (scope + ".json")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(inventory))
            path.with_name(path.name + ".contract.json").write_text(json.dumps(dict(assignedShard=False,
                scope=scope, canonicalProjects=inventory["canonical_projects"], requiredProjects=["desktop"])))
            if scope == "persisted-reader-history":
                continue
            shard = self.artifacts / "shards" / scope
            shard.mkdir(parents=True)
            report_path = shard / "qualification.json"
            report_path.write_text(json.dumps(report))
            junit_path = shard / "owned.xml"
            junit_path.write_bytes(junit)
            self.inventories.append(path); self.reports.append(report_path); self.junit.append(junit_path)
        registry = self.root / "tests/bijux-docs/execution/browser_partitions.json"
        registry.parent.mkdir(parents=True)
        registry.write_text(json.dumps(dict(groups=dict(pages=[dict(suite="navigation"), dict(suite="search")]))))
        (self.artifacts / "navigation-qualification.json").write_text(json.dumps(
            dict(status="passed", source_identity=dict(head="a" * 40))))
        namespace = runpy.run_path(str(ROOT / "shared/bijux-gh/ci/pack_frontend.py"))
        self.pack = namespace["main"]
        self.pack.__globals__["ROOT"] = self.root

    def legacy(self, expected_status):
        output = self.root / "legacy-browser-result.json"
        command = [sys.executable, "-B", str(ROOT / "tests/bijux-docs/reporting/aggregate.py")]
        for path in self.inventories:
            command.extend(["--inventory", str(path)])
        for path in self.reports:
            command.extend(["--report", str(path)])
        command.extend(["--output", str(output)])
        result = subprocess.run(command, capture_output=True, text=True,
                                env={"PATH": os.environ.get("PATH", "")})
        self.assertEqual(result.returncode, expected_status, result.stderr + result.stdout)
        return json.loads(output.read_text())

    def test_public_packer_and_legacy_cli_accept_distinct_members_and_refuse_hardlink_reuse(self):
        self.assertEqual(self.legacy(0)["executed_cases"], 4)
        self.pack()
        inputs = json.loads((self.root / "artifacts/ci/frontend-inputs.json").read_bytes())
        self.assertEqual(verify_inputs(inputs)["executed_cases"], 4)
        self.junit[1].unlink()
        os.link(self.junit[0], self.junit[1])
        with self.assertRaisesRegex(ValueError, "physical JUnit"):
            self.pack()
        self.assertIn("physical JUnit", self.legacy(1)["error"])

    def test_public_packer_and_legacy_cli_reject_conflicting_child_counts(self):
        body = self.junit[0].read_bytes().replace(b'<testsuite hostname=', b'<testsuite failures="1" hostname=')
        self.junit[0].write_bytes(body)
        report = json.loads(self.reports[0].read_text())
        report["junit"]["sha256"] = hashlib.sha256(body).hexdigest()
        self.reports[0].write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, "child outcome"):
            self.pack()
        self.assertIn("child outcome", self.legacy(1)["error"])
