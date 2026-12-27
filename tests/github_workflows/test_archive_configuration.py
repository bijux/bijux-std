"""Typed release selections retain explicit false and established destinations."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("archive_configuration", ROOT / "shared/bijux-gh/scripts/archive_release/configuration.py")
CONFIG = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONFIG)


class ArchiveConfigurationTests(unittest.TestCase):
    def environment(self):
        return {"GITHUB_REPOSITORY": "bijux/bijux-core", "GITHUB_EVENT_NAME": "workflow_call",
                "INPUT_ENABLED_RAW": "true", "INPUT_RELEASE_TAG": "v1.2.3",
                "INPUT_BUILD_MATRIX_JSON": '[{"package_slug":"family","package_dir":".","artifacts_dir":"artifacts/dist"}]',
                "INPUT_PACKAGE_MATRIX_JSON": '[{"package_slug":"package"}]'}

    def test_default_media_destination_and_alias_contract(self):
        result = CONFIG.resolve(self.environment())
        self.assertEqual(result["enabled"], "true")
        package = json.loads(result["package_matrix_json"])[0]
        self.assertEqual(package, {"package_slug": "package", "artifact_name": "package-release",
                                 "package_ref": "ghcr.io/bijux/bijux-core/package", "push_latest": True,
                                 "artifact_type": "application/vnd.bijux.release-bundle.v1+tar",
                                 "archive_media_type": "application/gzip"})

    def test_explicit_package_false_wins_over_global_true(self):
        environment = self.environment()
        environment["INPUT_PUSH_LATEST_RAW"] = "true"
        environment["INPUT_PACKAGE_MATRIX_JSON"] = '[{"package_slug":"package","push_latest":false}]'
        result = CONFIG.resolve(environment)
        self.assertFalse(json.loads(result["package_matrix_json"])[0]["push_latest"])
        environment["INPUT_PUSH_LATEST_RAW"] = "false"
        environment["INPUT_PACKAGE_MATRIX_JSON"] = '[{"package_slug":"package","push_latest":true}]'
        self.assertTrue(json.loads(CONFIG.resolve(environment)["package_matrix_json"])[0]["push_latest"])

    def test_explicit_false_and_configuration_source_precedence(self):
        environment = self.environment()
        environment.update(INPUT_PUSH_LATEST_RAW="false", BIJUX_GHCR_RELEASE_PUSH_LATEST="true",
                           REPOSITORY_PUSH_LATEST="true")
        self.assertEqual(CONFIG.resolve(environment)["push_latest"], "false")
        environment["INPUT_PUSH_LATEST_RAW"] = "null"
        environment["BIJUX_GHCR_RELEASE_PUSH_LATEST"] = "false"
        self.assertEqual(CONFIG.resolve(environment)["push_latest"], "false")
        environment["BIJUX_GHCR_RELEASE_PUSH_LATEST"] = ""
        self.assertEqual(CONFIG.resolve(environment)["push_latest"], "true")
        environment["INPUT_ENABLED_RAW"] = "false"
        self.assertEqual(CONFIG.resolve(environment)["enabled"], "false")

    def test_all_existing_generated_release_matrices_are_typed(self):
        manifest = json.loads((ROOT / ".github/standards/repo-config.manifest.json").read_text())
        for repository in manifest["repositories"]:
            for entry in repository.get("release_env", []):
                if entry["key"] in {"BIJUX_RELEASE_BUILD_MATRIX_JSON", "BIJUX_GHCR_RELEASE_PACKAGE_MATRIX_JSON"}:
                    with self.subTest(repository=repository["name"], key=entry["key"]):
                        CONFIG.matrix(json.dumps(entry["value"]), build=entry["key"] == "BIJUX_RELEASE_BUILD_MATRIX_JSON")

    def test_allowlist_does_not_remove_build_families_or_override_package_routes(self):
        environment = self.environment()
        environment["BIJUX_GHCR_RELEASE_ALLOWED_PACKAGES"] = "package"
        environment["INPUT_PACKAGE_MATRIX_JSON"] = json.dumps([
            {"package_slug": "package", "artifact_name": "family-release", "package_ref": "ghcr.io/bijux/archives/custom",
             "archive_media_type": "application/x-gzip", "artifact_type": "application/vnd.custom+tar"},
            {"package_slug": "other"}])
        result = CONFIG.resolve(environment)
        self.assertEqual(len(json.loads(result["build_matrix_json"])), 1)
        packages = json.loads(result["package_matrix_json"])
        self.assertEqual(len(packages), 1)
        self.assertEqual(packages[0]["artifact_name"], "family-release")
        self.assertEqual(packages[0]["package_ref"], "ghcr.io/bijux/archives/custom")
        self.assertEqual(packages[0]["archive_media_type"], "application/x-gzip")

    def test_malformed_types_unknown_keys_duplicates_and_unsafe_values_fail(self):
        for value in ["{}", "null", "[null]", '[{"package_slug":1}]',
                      '[{"package_slug":"package","push_latest":"false"}]',
                      '[{"package_slug":"package","push_latest":0}]',
                      '[{"package_slug":"package","unknown":true}]',
                      '[{"package_slug":"package","package_ref":"ghcr.io/bijux/x;echo"}]',
                      '[{"package_slug":"package","push_latest":true,"push_latest":false}]',
                      '[{"package_slug":"package"},{"package_slug":"package"}]']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                CONFIG.resolve({**self.environment(), "INPUT_PACKAGE_MATRIX_JSON": value})
        for value in ["yes", "1", "TRUE", "null", "garbage"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                CONFIG.resolve({**self.environment(), "INPUT_ENABLED_RAW": "", "BIJUX_GHCR_RELEASE_ENABLED": value})
        for key, value in [("INPUT_ORAS_VERSION", "1.3.0"), ("INPUT_RELEASE_TAG", "v1'"),
                           ("INPUT_ARCHIVE_MEDIA_TYPE", "application/gzip\nevil=true")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                CONFIG.resolve({**self.environment(), key: value})

    def test_manual_empty_or_disabled_matrix_never_succeeds_as_a_release(self):
        for key, value in [("INPUT_ENABLED_RAW", "false"), ("INPUT_BUILD_MATRIX_JSON", "[]"),
                           ("INPUT_PACKAGE_MATRIX_JSON", "[]")]:
            environment = copy.deepcopy(self.environment())
            environment.update(GITHUB_EVENT_NAME="workflow_dispatch")
            environment[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "no-op"):
                CONFIG.resolve(environment)
