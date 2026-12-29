from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from .policy_fixtures import MODULE, ROOT
import copy
import json


class DocumentationPublicationSourceTests(unittest.TestCase):
    def workflow(self):
        return MODULE.parse_workflow((ROOT / "shared/bijux-gh/workflows/deploy-docs.yml").read_bytes(), "deploy-docs")

    def test_full_publication_build_budget_preserves_separate_deployment_budget(self):
        workflow = self.workflow()
        self.assertEqual(workflow["jobs"]["build"]["timeout-minutes"], 60)
        self.assertEqual(workflow["jobs"]["deploy"]["timeout-minutes"], 10)
        self.assertEqual(workflow["jobs"]["deploy"]["needs"], "build")
        steps = workflow["jobs"]["build"]["steps"]
        names = [step.get("name", "") for step in steps]
        self.assertLess(names.index("Build docs site"), names.index("Verify docs site"))
        self.assertLess(names.index("Verify docs site"), names.index("Upload Pages artifact"))
        verifier = steps[names.index("Verify docs site")]
        uploader = steps[names.index("Upload Pages artifact")]
        self.assertNotIn("continue-on-error", verifier)
        self.assertNotIn("continue-on-error", uploader)
        self.assertNotIn("always()", uploader.get("if", ""))
        self.assertIn("verify_command", verifier["env"]["DOCS_COMMAND"])

    def test_every_docs_publisher_keeps_budget_and_source_admission(self):
        manifest = json.loads((ROOT / ".github/standards/repo-config.manifest.json").read_text())
        publishers = [repo for repo in manifest["repositories"] if "deploy-docs" in repo["workflow_allowlist"]]
        self.assertEqual(len(publishers), 12)
        source = self.workflow()
        before = copy.deepcopy(source)
        for repo in publishers:
            with self.subTest(repository=repo["name"]):
                policy = repo["workflow_execution_policy"]
                projected = MODULE.project_publication_entrypoints("deploy-docs", source, policy)
                self.assertEqual(set(projected["on"]), {"workflow_dispatch"})
                self.assertTrue(projected["on"]["workflow_dispatch"]["inputs"]["accepted_commit"]["required"])
                self.assertEqual(projected["jobs"]["build"]["timeout-minutes"], 60)
                self.assertEqual(projected["jobs"]["deploy"]["timeout-minutes"], 10)
                prior_source = copy.deepcopy(source)
                prior_source["jobs"]["build"]["timeout-minutes"] = 30
                prior = MODULE.project_publication_entrypoints("deploy-docs", prior_source, policy)
                prior["jobs"]["build"]["timeout-minutes"] = 60
                self.assertEqual(projected, prior)
                projected_steps = {step.get("name"): step for step in projected["jobs"]["build"]["steps"]}
                for name in ["Admit accepted documentation standards", "Verify docs site", "Upload Pages artifact"]:
                    original = next(step for step in source["jobs"]["build"]["steps"] if step.get("name") == name)
                    self.assertEqual(projected_steps[name], original)
                for identity in ["build", "deploy"]:
                    self.assertIn("publication_admission", projected["jobs"][identity]["needs"])
                    self.assertIn("needs.publication_admission.result == 'success'", projected["jobs"][identity]["if"])
        self.assertEqual(source, before)

    def test_source_admission_precedes_dependency_setup_and_build(self):
        steps = self.workflow()["jobs"]["build"]["steps"]
        names = [step.get("name", "") for step in steps]
        admission = names.index("Admit accepted documentation standards")
        self.assertGreater(admission, names.index("Checkout repository"))
        self.assertLess(admission, names.index("Resolve docs deploy configuration"))
        command = steps[admission]["run"]
        self.assertIn("https://github.com/bijux/bijux-std.git", command)
        self.assertIn("BIJUX_STD_ROOT=%s", command)
        self.assertIn("BIJUX_STD_REF=%s", command)
        self.assertNotIn("secrets.", command)

    def test_optional_ui_pin_is_validated_before_source_preparation(self):
        command = next(step["run"] for step in self.workflow()["jobs"]["build"]["steps"] if step.get("name") == "Admit accepted documentation standards")
        root = ROOT / "artifacts" / "docs-publication-controls"
        root.mkdir(parents=True, exist_ok=True)
        for pin in ["main", "a" * 39, "a" * 41, "A" * 40, "../untrusted"]:
            with self.subTest(pin=pin), tempfile.TemporaryDirectory(dir=root) as directory:
                target = Path(directory)
                pins = target / ".github/standards"
                pins.mkdir(parents=True)
                (pins / "bijux-docs.sha").write_text("a" * 40 + "\n")
                (pins / "bijux-ui.sha").write_text(pin + "\n")
                result = subprocess.run(["bash", "-c", command], cwd=target, env={**os.environ, "GITHUB_ENV": str(target / "env")}, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((target / "artifacts/accepted-standard").exists())
                self.assertFalse((target / "env").exists())

    def test_ui_pin_rejects_symlink_before_checkout(self):
        command = next(step["run"] for step in self.workflow()["jobs"]["build"]["steps"] if step.get("name") == "Admit accepted documentation standards")
        root = ROOT / "artifacts" / "docs-publication-controls"
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            target = Path(directory)
            pins = target / ".github/standards"
            pins.mkdir(parents=True)
            (pins / "bijux-docs.sha").write_text("a" * 40 + "\n")
            (target / "pin").write_text("b" * 40 + "\n")
            (pins / "bijux-ui.sha").symlink_to(target / "pin")
            result = subprocess.run(["bash", "-c", command], cwd=target, env={**os.environ, "GITHUB_ENV": str(target / "env")}, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((target / "artifacts/accepted-standard").exists())

    def test_ui_checkout_is_explicit_and_does_not_replace_standard_authority(self):
        command = next(step["run"] for step in self.workflow()["jobs"]["build"]["steps"] if step.get("name") == "Admit accepted documentation standards")
        self.assertIn("https://github.com/bijux/bijux-ui.git", command)
        self.assertIn("BIJUX_UI_ROOT=%s", command)
        self.assertIn("BIJUX_UI_REF=%s", command)
        self.assertIn("BIJUX_STD_ROOT=%s", command)
        self.assertIn("BIJUX_STD_REF=%s", command)
        self.assertIn('if [[ -n "${ui_ref:-}" ]]', command)

    def test_ui_and_standard_sources_are_checked_out_at_their_own_pins(self):
        command = next(step["run"] for step in self.workflow()["jobs"]["build"]["steps"] if step.get("name") == "Admit accepted documentation standards")
        root = ROOT / "artifacts" / "docs-publication-controls"
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            target = Path(directory)
            pins = target / ".github/standards"
            pins.mkdir(parents=True)
            (pins / "bijux-docs.sha").write_text("a" * 40 + "\n")
            (pins / "bijux-ui.sha").write_text("b" * 40 + "\n")
            tools = target / "bin"
            tools.mkdir()
            git = tools / "git"
            git.write_text("#!/bin/bash\n"
                           "printf '%s\\n' \"$*\" >> \"$TEST_GIT_LOG\"\n"
                           "if [[ $* == *'merge-base --is-ancestor'* && ${TEST_REJECT_UI:-0} == 1 ]]; then exit 1; fi\n"
                           "if [[ $* == *'rev-parse HEAD'* ]]; then\n"
                           "  if [[ $* == *accepted-ui* ]]; then printf '%040d\\n' 0 | tr 0 b; else printf '%040d\\n' 0 | tr 0 a; fi\n"
                           "fi\n")
            git.chmod(0o755)
            env = {**os.environ, "PATH": str(tools) + os.pathsep + os.environ["PATH"],
                   "GITHUB_ENV": str(target / "env"), "TEST_GIT_LOG": str(target / "git.log")}
            result = subprocess.run(["bash", "-c", command], cwd=target, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            exported = (target / "env").read_text()
            self.assertIn("BIJUX_STD_REF=" + "a" * 40, exported)
            self.assertIn("BIJUX_UI_REF=" + "b" * 40, exported)
            self.assertIn("BIJUX_DOCS_SYNC_SCRIPT=" + str(target / "artifacts/accepted-ui/v1/tooling/sync_docs.sh"), exported)
            self.assertIn("BIJUX_DOCS_CONTRACT_GUARD=" + str(target / "artifacts/accepted-ui/v1/shared/bijux-docs/tooling/quality/validate_bijux_docs_contract.py"), exported)
            log = (target / "git.log").read_text()
            self.assertIn("origin https://github.com/bijux/bijux-std.git", log)
            self.assertIn("origin https://github.com/bijux/bijux-ui.git", log)
            self.assertIn("fetch --quiet origin +refs/heads/main:refs/remotes/origin/main", log)
            self.assertIn("merge-base --is-ancestor " + "b" * 40 + " refs/remotes/origin/main", log)
            (target / "env").unlink()
            result = subprocess.run(["bash", "-c", command], cwd=target,
                                    env={**env, "TEST_REJECT_UI": "1"}, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("UI source must be in accepted main history", result.stderr)
            self.assertNotIn("BIJUX_UI_ROOT", (target / "env").read_text())

    def test_missing_or_malformed_pins_fail_before_any_source_preparation(self):
        command = next(step["run"] for step in self.workflow()["jobs"]["build"]["steps"] if step.get("name") == "Admit accepted documentation standards")
        root = ROOT / "artifacts" / "docs-publication-controls"
        root.mkdir(parents=True, exist_ok=True)
        for pin in [None, "main", "a" * 39, "a" * 41, "../untrusted", "A" * 40]:
            with self.subTest(pin=pin), tempfile.TemporaryDirectory(dir=root) as directory:
                target = Path(directory)
                (target / ".github/standards").mkdir(parents=True)
                if pin is not None:
                    (target / ".github/standards/bijux-std.sha").write_text(pin + "\n")
                result = subprocess.run(["bash", "-c", command], cwd=target, env={**os.environ, "GITHUB_ENV": str(target / "env")}, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((target / "artifacts/accepted-standard").exists())
                self.assertFalse((target / "env").exists())
