"""Exercise Std's documentation Make contract with a replaceable renderer."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / "shared"


class DocumentationMakeBoundaryTests(unittest.TestCase):
    def setUp(self):
        artifacts = ROOT / "artifacts/tests/documentation-make-boundaries"
        artifacts.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=artifacts)
        self.addCleanup(self.directory.cleanup)
        self.repo = Path(self.directory.name)
        (self.repo / "mkdocs.yml").write_text("site_name: Fixture\n")
        self.record = self.repo / ".bijux/docs-projection.json"
        self.record.parent.mkdir()
        self.record.write_text("{}\n")
        self.calls = self.repo / "calls.jsonl"
        self.compiler = self.repo / "compiler.py"
        self.compiler.write_text(
            "from pathlib import Path\nimport sys\n"
            "assert sys.argv[1:] == ['--check']\n"
            "if Path('invalid-renderer').exists(): raise SystemExit('renderer invalid')\n"
        )
        self.launcher = self.repo / "python-runner"
        self.launcher.write_text(
            f"#!{sys.executable}\n"
            "import json, os, subprocess, sys\nfrom pathlib import Path\n"
            "with Path('calls.jsonl').open('a') as out: out.write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "with Path('call-env.jsonl').open('a') as out: out.write(json.dumps({k: os.environ.get(k) for k in ('DOCS_PROVIDER', 'XDG_CACHE_HOME', 'PYTHONDONTWRITEBYTECODE')}) + '\\n')\n"
            "if sys.argv[1:3] == ['-m', 'mkdocs']: sys.exit(0)\n"
            f"sys.exit(subprocess.call([{sys.executable!r}, *sys.argv[1:]]))\n"
        )
        self.launcher.chmod(0o755)
        for target in ("site", "check-site"):
            prior = self.repo / "artifacts/docs" / target
            prior.mkdir(parents=True)
            (prior / "retained.txt").write_text("previous output")

    def makefile(self, components="docs", fields="", rules=""):
        (self.repo / "Makefile").write_text(
            f"BIJUX_MAKE_COMPONENTS := {components}\n"
            f"BIJUX_MAKES_SHARED_ROOT := {SHARED}\n"
            f"DOCS_PYTHON_RUN := env DOCS_PROVIDER=fixture-provider {self.launcher}\n"
            f"DOCS_MATERIAL_COMPILER := {self.compiler}\n"
            f"{fields}\ninclude {SHARED}/bijux-makes/bijux.mk\n{rules}\n"
        )

    def run_make(self, target="docs", *args):
        self.calls.unlink(missing_ok=True)
        (self.repo / "call-env.jsonl").unlink(missing_ok=True)
        result = subprocess.run(["make", "--no-print-directory", "-j4", target, *args],
                                cwd=self.repo, text=True, capture_output=True, timeout=30)
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()] if self.calls.exists() else []
        return result, calls

    def assert_preserved(self, result, calls):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(call[:2] == ["-m", "mkdocs"] for call in calls))
        for target in ("site", "check-site"):
            self.assertEqual((self.repo / "artifacts/docs" / target / "retained.txt").read_text(), "previous output")

    def test_managed_admission_precedes_render_for_neutral_and_rust(self):
        for components in ("docs", "docs rust"):
            for target in ("docs", "docs-check", "docs-serve"):
                with self.subTest(components=components, target=target):
                    self.makefile(components, "DOCS_PREPARE_TARGETS := prepare", "prepare:\n\t@:")
                    result, calls = self.run_make(target)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(calls[:2], [[str(self.compiler), "--check"]] * 2)
                    self.assertEqual(calls[2][:2], ["-m", "mkdocs"])
                    environments = [json.loads(row) for row in (self.repo / "call-env.jsonl").read_text().splitlines()]
                    self.assertEqual([row["DOCS_PROVIDER"] for row in environments], ["fixture-provider"] * 3)
                    self.assertEqual(environments[0]["XDG_CACHE_HOME"], environments[2]["XDG_CACHE_HOME"])
                    self.assertEqual([row["PYTHONDONTWRITEBYTECODE"] for row in environments[:2]], ["1", "1"])

    def test_missing_compiler_prevents_preparation_and_cleanup(self):
        self.compiler.unlink()
        for components in ("docs", "docs rust"):
            for target in ("docs", "docs-check", "docs-serve"):
                with self.subTest(components=components, target=target):
                    self.makefile(components, "DOCS_PREPARE_TARGETS := prepare", "prepare:\n\t@touch prepared")
                    result, calls = self.run_make(target)
                    self.assert_preserved(result, calls)
                    self.assertIn("missing accepted Material runtime compiler", result.stderr)
                    self.assertFalse((self.repo / "prepared").exists())

    def test_invalid_or_mutated_renderer_preserves_previous_output(self):
        for fields, rules in (
            ("", ""),
            ("DOCS_PREPARE_TARGETS := mutate", "mutate:\n\t@touch invalid-renderer"),
            ("DOCS_SOURCE_CHECK_TARGETS := mutate", "mutate:\n\t@touch invalid-renderer"),
        ):
            with self.subTest(fields=fields):
                (self.repo / "invalid-renderer").unlink(missing_ok=True)
                if not fields:
                    (self.repo / "invalid-renderer").touch()
                self.makefile(fields=fields, rules=rules)
                result, calls = self.run_make("docs-check")
                self.assert_preserved(result, calls)
                self.assertIn("renderer invalid", result.stderr)

    def test_source_check_failure_preserves_previous_output(self):
        self.makefile(fields="DOCS_SOURCE_CHECK_TARGETS := reject", rules="reject:\n\t@echo rejected >&2; exit 1")
        result, calls = self.run_make("docs-check")
        self.assert_preserved(result, calls)
        self.assertIn("rejected", result.stderr)

    def test_native_cannot_bypass_managed_or_newly_created_projection(self):
        self.makefile(fields="DOCS_RENDERER_PROFILE := native")
        result, calls = self.run_make()
        self.assert_preserved(result, calls)
        self.assertIn("cannot bypass managed Bijux shell ownership", result.stderr)
        self.record.unlink()
        self.record.symlink_to(self.repo / "missing-record")
        self.makefile(fields="DOCS_RENDERER_PROFILE := native")
        result, calls = self.run_make("docs", "DOCS_PROJECTION_RECORD=absent", "DOCS_CONFIG_PROJECTION_RECORD=absent")
        self.assert_preserved(result, calls)
        self.assertIn("cannot bypass managed Bijux shell ownership", result.stderr)
        self.record.unlink()
        self.makefile(fields="DOCS_RENDERER_PROFILE := native\nDOCS_RUN := true\nDOCS_PREPARE_TARGETS := introduce",
                      rules="introduce:\n\t@printf '{}' > .bijux/docs-projection.json")
        result, calls = self.run_make()
        self.assert_preserved(result, calls)
        self.assertIn("cannot bypass managed Bijux shell ownership", result.stderr)

    def test_external_managed_config_selects_material_and_rejects_native(self):
        external = self.repo / "external"
        (external / ".bijux").mkdir(parents=True)
        (external / ".bijux/docs-projection.json").write_text("{}")
        (external / "mkdocs.yml").write_text("site_name: External\n")
        self.record.unlink()
        self.makefile(fields=f"DOCS_CONFIG := {external / 'mkdocs.yml'}")
        result, calls = self.run_make()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(calls[0], [str(self.compiler), "--check"])
        self.makefile(fields=f"DOCS_CONFIG := {external / 'mkdocs.yml'}\nDOCS_RENDERER_PROFILE := native")
        result, calls = self.run_make()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot bypass managed Bijux shell ownership", result.stderr)
        self.assertEqual(calls, [])

    def test_native_profile_preserves_custom_flags_without_material(self):
        self.record.unlink()
        self.compiler.unlink()
        native = self.repo / "native-renderer"
        native.write_text(f"#!{sys.executable}\nimport json,sys\nfrom pathlib import Path\n"
                          "Path('native-args.json').write_text(json.dumps(sys.argv[1:]))\n")
        native.chmod(0o755)
        self.makefile(fields=f"DOCS_RENDERER_PROFILE := native\nDOCS_RUN := {native}\nDOCS_BUILD_FLAGS := --strict --verbose")
        result, calls = self.run_make()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(calls, [])
        self.assertEqual(json.loads((self.repo / "native-args.json").read_text())[:3], ["build", "--strict", "--verbose"])

    def test_unconfigured_caller_cannot_implicitly_select_native(self):
        self.record.unlink()
        self.makefile()
        result, calls = self.run_make()
        self.assert_preserved(result, calls)
        self.assertIn("must explicitly select", result.stderr)

    def test_unknown_profile_and_replaced_managed_launcher_fail(self):
        for fields, diagnostic in (("DOCS_RENDERER_PROFILE := unknown", "must explicitly select"),
                                   ("DOCS_RUN := true", "must equal DOCS_PYTHON_RUN")):
            with self.subTest(fields=fields):
                self.makefile(fields=fields)
                result, calls = self.run_make()
                self.assert_preserved(result, calls)
                self.assertIn(diagnostic, result.stderr)


if __name__ == "__main__":
    unittest.main()
