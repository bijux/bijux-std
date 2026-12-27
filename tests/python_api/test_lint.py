from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


CONTRACT = Path(__file__).resolve().parents[2] / "shared/bijux-makes-py/api-freeze.mk"


class ApiLintTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.schemas = self.root / "apis"
        self.logs = self.root / "artifacts/api/lint"
        self.trace = self.root / "trace"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("prance", "openapi-spec-validator"):
            executable = self.bin / name
            executable.write_text(
                "#!/bin/sh\n"
                'name="${0##*/}"\n'
                'schema=""\n'
                'for argument do schema="$argument"; done\n'
                'echo "$name:$schema" >> "$API_TRACE"\n'
                'echo "$name output"\n'
                'echo "$name diagnostic" >&2\n'
                'case "$name" in\n'
                '  prance) code="$PRANCE_CODE" ;;\n'
                '  *) code="$OPENAPI_CODE" ;;\n'
                'esac\n'
                'case "$schema" in *later*) code="$LATER_CODE" ;; esac\n'
                'exit "$code"\n'
            )
            executable.chmod(0o755)
        (self.root / "Makefile").write_text(
            "SHELL := /bin/sh\n"
            f"API_DIR := {self.schemas}\n"
            f"API_LINT_DIR := {self.logs}\n"
            f"PRANCE := {self.bin}/prance\n"
            f"OPENAPI_SPEC_VALIDATOR := {self.bin}/openapi-spec-validator\n"
            f"include {CONTRACT}\n"
        )
        self.environment = {
            **os.environ, "API_TRACE": str(self.trace),
            "PRANCE_CODE": "0", "OPENAPI_CODE": "0", "LATER_CODE": "0",
        }

    def add_schema(self, name: str = "example", content: str = "fixture\n") -> Path:
        path = self.schemas / name / "v1/schema.yaml"
        path.parent.mkdir(parents=True)
        path.write_text(content)
        return path

    def run_make(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["make", "--no-print-directory", "api-lint", *arguments],
            cwd=self.root, env=self.environment, text=True, capture_output=True,
        )

    def test_each_validator_failure_rejects_and_retains_both_diagnostics(self) -> None:
        self.add_schema()
        for first, second in ((19, 0), (0, 23), (19, 23)):
            with self.subTest(first=first, second=second):
                self.environment.update(PRANCE_CODE=str(first), OPENAPI_CODE=str(second))
                result = self.run_make()
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("API lint complete", result.stdout)
                logs = list(self.logs.glob("*.log"))
                self.assertEqual(len(logs), 1)
                for validator in ("prance", "openapi-spec-validator"):
                    self.assertIn(f"{validator} diagnostic", result.stdout)
                    self.assertIn(f"{validator} diagnostic", logs[0].read_text())

    def test_successful_multiple_schemas_run_both_validators_and_log_each(self) -> None:
        first, second = self.add_schema(), self.add_schema("another")
        result = self.run_make()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("API lint complete", result.stdout)
        self.assertEqual(len(list(self.logs.glob("*.log"))), 2)
        self.assertCountEqual(self.trace.read_text().splitlines(), [
            f"{validator}:{schema}" for schema in (first, second)
            for validator in ("prance", "openapi-spec-validator")
        ])

    def test_later_schema_failure_rejects_after_successful_schema(self) -> None:
        first, second = self.add_schema(), self.add_schema("later")
        self.environment["LATER_CODE"] = "29"
        result = self.run_make(f"ALL_API_SCHEMAS={first} {second}")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("API lint complete", result.stdout)
        self.assertEqual(len(self.trace.read_text().splitlines()), 4)
        self.assertEqual(len(list(self.logs.glob("*.log"))), 2)

    def test_missing_schemas_refuse_before_validators(self) -> None:
        result = self.run_make()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No OpenAPI schemas", result.stdout)
        self.assertFalse(self.trace.exists())

    def test_log_creation_failure_refuses_before_validators(self) -> None:
        schema = self.add_schema()
        self.logs.mkdir(parents=True)
        (self.logs / (str(schema).replace("/", "_") + ".log")).mkdir()
        result = self.run_make()
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("API lint complete", result.stdout)
        self.assertFalse(self.trace.exists())

    def test_failed_log_reader_cannot_report_completion(self) -> None:
        self.add_schema()
        reader = self.bin / "cat"
        reader.write_text("#!/bin/sh\nexit 31\n")
        reader.chmod(0o755)
        self.environment["PATH"] = f"{self.bin}:{os.environ['PATH']}"
        result = self.run_make()
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("API lint complete", result.stdout)

    def test_real_validators_accept_valid_and_reject_invalid_schema(self) -> None:
        prance = shutil.which("prance")
        validator = shutil.which("openapi-spec-validator")
        if not prance or not validator:
            self.skipTest("real prance and openapi-spec-validator are unavailable")
        schema = self.add_schema(content=(
            "openapi: 3.0.3\ninfo:\n  title: Example\n  version: 1.0.0\npaths: {}\n"
        ))
        arguments = (f"PRANCE={prance}", f"OPENAPI_SPEC_VALIDATOR={validator}")
        accepted = self.run_make(*arguments)
        self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
        schema.write_text("openapi: 3.0.3\ninfo: {}\npaths: {}\n")
        refused = self.run_make(*arguments)
        self.assertNotEqual(refused.returncode, 0)
        self.assertNotIn("API lint complete", refused.stdout)


if __name__ == "__main__":
    unittest.main()
