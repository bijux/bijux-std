from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from .policy_fixtures import MODULE, RENDERER, ROOT


class GhcrBuildFamilyTests(unittest.TestCase):
    def resolve(self, *, allowed: str | None = None, build_matrix: str = "") -> dict[str, str]:
        manifest = json.loads((ROOT / ".github/standards/repo-config.manifest.json").read_text())
        files = RENDERER.prepare_repo_files("bijux-core", manifest)
        workflow = MODULE.parse_workflow((ROOT / "shared/bijux-gh/workflows/release-ghcr.yml").read_bytes(), "release-ghcr")
        step = next(step for step in workflow["jobs"]["resolve"]["steps"] if "archive_release/configuration.py" in step.get("run", ""))
        command = re.sub(r"\$\{\{.*?\}\}", "", step["run"])
        root = ROOT / "artifacts" / "ghcr-controls"
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            target = Path(directory)
            (target / ".github").mkdir()
            shutil.copytree(ROOT / "shared/bijux-gh/scripts/archive_release",
                            target / ".bijux/shared/bijux-gh/scripts/archive_release",
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            release_env = files[".github/release.env"].decode()
            if allowed is not None:
                release_env += f"\nBIJUX_GHCR_RELEASE_ALLOWED_PACKAGES='{allowed}'\n"
            (target / ".github/release.env").write_text(release_env)
            output = target / "output"
            env = {**os.environ, **{key: "" for key in step["env"]},
                   "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REPOSITORY": "bijux/bijux-core",
                   "GITHUB_OUTPUT": str(output), "INPUT_RELEASE_TAG": "v1.0.0",
                   "INPUT_BUILD_MATRIX_JSON": build_matrix, "DISPATCH_ENABLED_RAW": "", "DISPATCH_PUSH_LATEST_RAW": ""}
            result = subprocess.run(["bash", "-c", command], cwd=target, env=env, capture_output=True, text=True)
            if result.returncode:
                raise subprocess.CalledProcessError(result.returncode, "GHCR configuration", result.stdout, result.stderr)
            values = {}
            lines = iter(output.read_text().splitlines())
            for line in lines:
                if line.endswith("<<EOF"):
                    values[line.removesuffix("<<EOF")] = next(lines)
                    self.assertEqual(next(lines), "EOF")
                else:
                    key, value = line.split("=", 1)
                    values[key] = value
            return values

    def test_public_crates_share_their_family_bundle_without_losing_the_build(self):
        result = self.resolve()
        self.assertEqual(result["enabled"], "true")
        builds = json.loads(result["build_matrix_json"])
        self.assertEqual([row["package_slug"] for row in builds], ["bijux-cli", "bijux-dag"])
        packages = json.loads(result["package_matrix_json"])
        self.assertEqual([row["package_slug"] for row in packages], result["allowed_packages"].split())
        self.assertEqual(len(packages), 6)
        self.assertTrue(all(row["artifact_name"] == "bijux-dag-release" for row in packages if row["package_slug"].startswith("bijux-dag-")))

    def test_selecting_one_package_preserves_shared_build_families(self):
        result = self.resolve(allowed="bijux-dag-core")
        self.assertEqual(len(json.loads(result["build_matrix_json"])), 2)
        selected = json.loads(result["package_matrix_json"])
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["package_slug"], "bijux-dag-core")
        self.assertEqual(selected[0]["artifact_name"], "bijux-dag-release")
        self.assertEqual(selected[0]["package_ref"], "ghcr.io/bijux/bijux-core/bijux-dag-core")
        self.assertEqual(selected[0]["artifact_type"], "application/vnd.bijux.release-bundle.v1+tar")
        self.assertEqual(selected[0]["archive_media_type"], "application/gzip")
        self.assertIs(selected[0]["push_latest"], True)

    def test_malformed_build_matrix_is_still_rejected(self):
        for matrix in ["{}", '[{"missing":"package_slug"}]', "broken"]:
            with self.subTest(matrix=matrix), self.assertRaises(subprocess.CalledProcessError):
                self.resolve(build_matrix=matrix)

    def test_actual_publish_step_preserves_destination_media_and_explicit_false_alias(self):
        workflow = MODULE.parse_workflow((ROOT / "shared/bijux-gh/workflows/release-ghcr.yml").read_bytes(), "release-ghcr")
        step = next(step for step in workflow["jobs"]["publish"]["steps"] if "payload.py" in step.get("run", ""))
        self.assertEqual(step["env"]["PUSH_LATEST"], "${{ toJSON(matrix.push_latest) }}")
        root = ROOT / "artifacts/ghcr-controls"
        root.mkdir(parents=True, exist_ok=True)
        for latest, tag, expect_alias in [(False, "v1.2.3", False), (True, "v1.2.3", True), (True, "v1.2.3-rc.1", False)]:
            with self.subTest(latest=latest, tag=tag), tempfile.TemporaryDirectory(dir=root) as directory:
                target = Path(directory)
                shutil.copytree(ROOT / "shared/bijux-gh/scripts/archive_release",
                                target / ".bijux/shared/bijux-gh/scripts/archive_release",
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                stage = target / ".github/tmp/package-release"
                stage.mkdir(parents=True)
                (stage / "opaque.whl").write_bytes(b"release package bytes")
                log = target / "oras-calls.jsonl"
                executable = target / "record-oras"
                executable.write_text("#!/usr/bin/env python3\nimport json,os,sys\nwith open(os.environ['ORAS_CALL_LOG'],'a') as stream: stream.write(json.dumps(sys.argv[1:])+'\\n')\n")
                executable.chmod(0o755)
                environment = {"PATH": os.environ["PATH"], "HOME": directory, "ORAS": str(executable),
                               "ORAS_CALL_LOG": str(log), "PACKAGE_SLUG": "package", "RELEASE_TAG": tag,
                               "PACKAGE_REF": "ghcr.io/bijux/archives/custom", "ARTIFACT_TYPE": "application/vnd.bijux.release-bundle.v1+tar",
                               "ARCHIVE_MEDIA_TYPE": "application/gzip", "PUSH_LATEST": json.dumps(latest),
                               "GITHUB_REPOSITORY": "bijux/bijux-core", "GITHUB_SHA": "a" * 40}
                result = subprocess.run(["bash", "-c", step["run"]], cwd=target, env=environment, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = [json.loads(line) for line in log.read_text().splitlines()]
                self.assertEqual(calls[0][:4], ["push", "ghcr.io/bijux/archives/custom:" + tag,
                                               "--artifact-type", "application/vnd.bijux.release-bundle.v1+tar"])
                self.assertEqual(calls[0][-1], f".github/tmp/package-ghcr/package-{tag}.tar.gz:application/gzip")
                self.assertEqual(len(calls), 2 if expect_alias else 1)
                if expect_alias:
                    self.assertEqual(calls[1], ["tag", "ghcr.io/bijux/archives/custom:" + tag, "latest"])
                receipt = json.loads((target / "artifacts/archive-release/package/normalization.json").read_text())
                self.assertEqual(receipt["normalization"], "bijux-staged-archive-v1")
