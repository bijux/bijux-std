"""Qualify pinned consumer capture through the existing manifest generator."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("bijux_manifest_input_controls", ROOT / ".github/scripts/build_repo_manifest.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ManifestGenerationInputTests(unittest.TestCase):
    def setUp(self):
        owner = ROOT / "artifacts/tests/manifest-generation-inputs"
        owner.mkdir(parents=True, exist_ok=True)
        self.sandbox = tempfile.TemporaryDirectory(dir=owner)
        self.addCleanup(self.sandbox.cleanup)
        self.root = Path(self.sandbox.name)
        self.source = self.root / "source"
        self.consumer = self.root / "consumer"
        self.inventory = MODULE.load_workflow_inventory()
        self.manifest = self.source / ".github/standards/repo-config.manifest.json"
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text(json.dumps({"workflow_inventory": self.inventory,
            "repositories": [{"name": "bijux-atlas", "release_env": [{"key": "BIJUX_RELEASE_ENABLED", "type": "bool", "value": False}]}]}))
        (self.manifest.parent / "node-workspaces.json").write_text(json.dumps({"version": 1, "repositories": []}))
        pins = self.consumer / ".github/standards"
        pins.mkdir(parents=True)
        (pins / "bijux-std.sha").write_text("a" * 40 + "\n")
        (pins / "bijux-docs.sha").write_text("b" * 40 + "\n")
        (pins / "dependency-notification-source.json").write_text(json.dumps({"execution_policy_sha": "c" * 40}) + "\n")
        self.release = self.consumer / ".github/release.env"
        self.release.write_text("BIJUX_RELEASE_ENABLED=false\n")
        for arguments in (("init", "-q", "-b", "main"), ("config", "user.name", "Bijux fixture"),
                          ("config", "user.email", "bijux@example.invalid"),
                          ("remote", "add", "origin", "https://github.com/bijux/bijux-atlas.git")):
            self.git(*arguments)
        self.commit_inputs()

    def git(self, *arguments):
        return subprocess.run(["git", "-C", str(self.consumer), *arguments], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit_inputs(self):
        self.git("add", "--all")
        self.git("commit", "-qm", "test(std): bind captured consumer inputs")

    def generate(self):
        with (mock.patch.object(MODULE, "STD_REPO", self.source),
              mock.patch.object(MODULE, "MANAGED_REPOSITORIES", ["bijux-atlas"]),
              mock.patch.object(MODULE, "load_workflow_inventory", return_value=self.inventory),
              mock.patch.object(MODULE, "resolve_repository_checkout", return_value=self.consumer)):
            MODULE.main()

    def consumer_tree(self):
        return {path.relative_to(self.consumer).as_posix(): (path.stat().st_mode & 0o111, path.read_bytes())
                for path in self.consumer.rglob("*") if path.is_file() and ".git" not in path.parts}

    def test_repeated_generation_binds_exact_heads_modes_and_separate_pin_provenance(self):
        before = self.consumer_tree()
        self.generate()
        first = self.manifest.read_bytes()
        self.generate()
        self.assertEqual(self.manifest.read_bytes(), first)
        self.assertEqual(self.consumer_tree(), before)
        entry = json.loads(first)["repositories"][0]
        provenance = entry["capture_provenance"]
        self.assertEqual(provenance["repository_head"], self.git("rev-parse", "HEAD"))
        self.assertEqual(provenance["component_pins"]["runtime"], "a" * 40)
        self.assertEqual(provenance["component_pins"]["documentation"], "b" * 40)
        self.assertEqual(provenance["component_pins"]["exceptional_policy"]["execution_policy_sha"], "c" * 40)
        self.assertEqual(provenance["role"], "captured-consumer-state-not-current-authority")
        self.assertIn(".github/release.env", provenance["inputs"])
        self.assertIn(".github/workflows/ci.yml", provenance["absent_inputs"])

    def test_ambiguous_typed_release_configuration_refuses_before_manifest_output(self):
        for content in ('BIJUX_RELEASE_ENABLED="false"\n',
                        'BIJUX_RELEASE_ENABLED=false\nBIJUX_RELEASE_ENABLED=true\n',
                        "BIJUX_PYPI_PACKAGE_MATRIX_JSON='[{\"name\":\"a\",\"name\":\"b\"}]'\n",
                        "BIJUX_PYPI_PACKAGE_MATRIX_JSON='[malformed]'\n",
                        'BIJUX_PYPI_PACKAGE_MATRIX_JSON=[{"name":"a"}]\n',
                        "BIJUX_RELEASE_ENABLED=maybe\n", "unparsed release statement\n"):
            with self.subTest(content=content):
                self.release.write_text(content)
                self.commit_inputs()
                before = self.manifest.read_bytes(), self.consumer_tree()
                with self.assertRaises(ValueError):
                    self.generate()
                self.assertEqual((self.manifest.read_bytes(), self.consumer_tree()), before)

    def test_missing_declared_input_refuses_without_erasing_its_manifest_authority(self):
        self.release.unlink()
        self.commit_inputs()
        before = self.manifest.read_bytes(), self.consumer_tree()
        with self.assertRaisesRegex(FileNotFoundError, "declared generation input is missing"):
            self.generate()
        self.assertEqual((self.manifest.read_bytes(), self.consumer_tree()), before)

    def test_typed_release_switch_does_not_coerce_strings_or_duplicate_records(self):
        for records in ([{"key": "BIJUX_RELEASE_ENABLED", "type": "bool", "value": "false"}],
                        [{"key": "BIJUX_RELEASE_ENABLED", "type": "bool", "value": False}] * 2):
            with self.subTest(records=records), self.assertRaises(ValueError):
                MODULE.release_env_value(records, "BIJUX_RELEASE_ENABLED")

    def test_changed_pinned_checkout_during_generation_refuses_manifest_output(self):
        before = self.manifest.read_bytes()
        parse = MODULE.parse_release_env
        def concurrent_consumer_commit(path):
            result = parse(path)
            (self.consumer / "README.md").write_text("preserve a concurrent consumer commit\n")
            self.commit_inputs()
            return result
        with mock.patch.object(MODULE, "parse_release_env", side_effect=concurrent_consumer_commit):
            with self.assertRaisesRegex(ValueError, "generation input identities changed"):
                self.generate()
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertEqual((self.consumer / "README.md").read_text(), "preserve a concurrent consumer commit\n")
