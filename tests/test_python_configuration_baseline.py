from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR_PATH = REPOSITORY_ROOT / "shared/bijux-makes-py/repository/configuration_baseline.py"
BASELINE_PATH = REPOSITORY_ROOT / "shared/bijux-makes-py/config/python-baseline.toml"


def load_validator_module():
    module_name = "configuration_baseline"
    spec = importlib.util.spec_from_file_location(module_name, VALIDATOR_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to load {VALIDATOR_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


class PythonConfigurationBaselineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = load_validator_module()
        self.fixture = Path(tempfile.mkdtemp())
        (self.fixture / "packages/example").mkdir(parents=True)
        (self.fixture / "pyproject.toml").write_text(
            """\
[project]
name = "fixture"
version = "0.0.0"
requires-python = ">=3.11,<4"
dependencies = []
""",
            encoding="utf-8",
        )
        (self.fixture / "packages/example/pyproject.toml").write_text(
            """\
[project]
name = "example"
version = "0.0.0"
requires-python = ">=3.11,<4"

[project.optional-dependencies]
dev = ["ruff>=0.13,<1.0", "mypy>=1.18,<3.0", "pytest>=9,<10"]
""",
            encoding="utf-8",
        )
        (self.fixture / "configs").mkdir()
        (self.fixture / "configs/package.json").write_text(
            json.dumps(
                {
                    "name": "bijux-openapi-tooling",
                    "private": True,
                    "engines": {"node": ">=22.13.0"},
                    "devDependencies": {
                        "@openapitools/openapi-generator-cli": "2.45.0",
                        "@redocly/cli": "2.99.0",
                    },
                }
            ),
            encoding="utf-8",
        )
        (self.fixture / "tox.ini").write_text(
            """\
[tox]
minversion = 4.11
requires =
    tox>=4.11,<5
    tox-gh-actions>=3.1,<4
isolated_build = true
skip_missing_interpreters = true
toxworkdir = {tox_root}/artifacts/root/tox

[testenv]
package = skip
basepython = python3.11
skip_install = true
setenv =
    PIP_DISABLE_PIP_VERSION_CHECK = 1
    PYTHONDONTWRITEBYTECODE = 1
""",
            encoding="utf-8",
        )

    def validate(self) -> list[str]:
        return self.module.BaselineValidator(self.fixture, BASELINE_PATH).validate()

    def test_accepts_repository_owned_configuration_inside_shared_envelopes(self) -> None:
        self.assertEqual(self.validate(), [])

    def test_rejects_openapi_tool_versions_outside_baseline(self) -> None:
        path = self.fixture / "configs/package.json"
        package = json.loads(path.read_text(encoding="utf-8"))
        package["devDependencies"]["@redocly/cli"] = "0.0.0"
        path.write_text(json.dumps(package), encoding="utf-8")
        self.assertTrue(any("redocly" in error.lower() for error in self.validate()))

    def test_rejects_unbounded_python_and_tool_support(self) -> None:
        path = self.fixture / "packages/example/pyproject.toml"
        path.write_text(
            path.read_text(encoding="utf-8")
            .replace('requires-python = ">=3.11,<4"', 'requires-python = ">=3.11"')
            .replace('"ruff>=0.13,<1.0"', '"ruff>=0.13"'),
            encoding="utf-8",
        )

        errors = self.validate()

        self.assertTrue(any("requires-python" in error for error in errors))
        self.assertTrue(any("ruff" in error for error in errors))

    def test_rejects_repository_specific_openapi_identity(self) -> None:
        package_json = self.fixture / "configs/package.json"
        document = json.loads(package_json.read_text(encoding="utf-8"))
        document["name"] = "product-openapi-tooling"
        package_json.write_text(json.dumps(document), encoding="utf-8")

        self.assertTrue(any("name must be" in error for error in self.validate()))

    def test_rejects_tox_state_outside_artifacts(self) -> None:
        tox_path = self.fixture / "tox.ini"
        tox_path.write_text(
            tox_path.read_text(encoding="utf-8").replace(
                "{tox_root}/artifacts/root/tox",
                "{tox_root}/.tox",
            ),
            encoding="utf-8",
        )

        self.assertTrue(any("toxworkdir" in error for error in self.validate()))

    def test_ignores_generated_project_manifests(self) -> None:
        generated = self.fixture / "artifacts/generated"
        generated.mkdir(parents=True)
        generated.joinpath("pyproject.toml").write_text(
            """\
[project]
name = "generated"
version = "0.0.0"
requires-python = ">=3.8"
""",
            encoding="utf-8",
        )

        self.assertEqual(self.validate(), [])

    def test_bound_intersection_is_independent_of_clause_order(self) -> None:
        first = self.module.parse_envelope(
            ">=0.13,>=0.14,<1.0,<0.90", field="control"
        )
        second = self.module.parse_envelope(
            "<0.90,<1.0,>=0.14,>=0.13", field="control"
        )
        self.assertEqual(first, second)
        self.assertEqual(first.lower, self.module.Version.parse("0.14"))
        self.assertEqual(first.upper, self.module.Version.parse("0.90"))

    def test_empty_intersections_and_excluded_only_version_are_refused(self) -> None:
        for value in (">=4,<3", ">=3,<3", ">=1,<1.0.0.1,!=1", ">=1,<1.0.0.2,!=1,!=1.0.0.1"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "empty"):
                self.module.parse_envelope(value, field="control")

    def test_exclusions_are_represented_and_numeric_aliases_compare_equally(self) -> None:
        value = self.module.parse_envelope(
            ">=0.2,<1,!=0.3,!=0.4.0", field="control"
        )
        self.assertFalse(value.contains(self.module.Version.parse("0.3.0.0")))
        self.assertFalse(value.contains(self.module.Version.parse("0.4")))
        self.assertTrue(value.contains(self.module.Version.parse("0.5")))

    def test_unsupported_clauses_refuse_instead_of_disappearing(self) -> None:
        for clause in ("~=0.3", ">0.3", "<=0.8", "==0.3", "!=0.3.*", "<1; python_version > '3'",
                       ">=0.3rc1", ">=0.3.0.0.1", "", ">=0. 3", "@ https://example.org/ruff"):
            with self.subTest(clause=clause), self.assertRaisesRegex(ValueError, "unsupported"):
                self.module.parse_envelope(f">=0.2,<1,{clause}", field="control")

    def test_project_prose_and_tool_configuration_are_not_requirements(self) -> None:
        path = self.fixture / "pyproject.toml"
        path.write_text(path.read_text() + '\ndescription = "ruff is useful"\n'
                        '\n[tool.example]\nmessage = "pytest>=100,<200"\n')
        self.assertEqual(self.validate(), [])

    def test_top_level_dependency_groups_and_included_groups_are_checked(self) -> None:
        path = self.fixture / "pyproject.toml"
        path.write_text(path.read_text() + (
            '\n[dependency-groups]\n'
            'dev = [{include-group = "quality"}]\n'
            'quality = ["ruff>=0.13,<0.90,!=0.14"]\n'
        ))
        self.assertEqual(self.validate(), [])
        path.write_text(path.read_text().replace(">=0.13,<0.90,!=0.14", ">=0.1,<1"))
        self.assertTrue(any("outside" in error and "ruff" in error for error in self.validate()))

    def test_group_cycles_missing_references_and_malformed_entries_refuse(self) -> None:
        path = self.fixture / "pyproject.toml"
        original = path.read_text()
        cases = (
            ('dev = [{include-group = "dev"}]', "cycle"),
            ('dev = [{include-group = "other"}]\nother = [{include-group = "dev"}]', "cycle"),
            ('dev = [{include-group = "missing"}]', "unknown"),
            ('dev = [{other = "ruff>=0.13,<1"}]', "malformed"),
            ('dev = [42]', "malformed"),
            ('dev = [">=0.13"]', "malformed"),
            ('dev = "ruff>=0.13,<1"', "array"),
        )
        for declaration, diagnostic in cases:
            with self.subTest(declaration=declaration):
                path.write_text(original + f"\n[dependency-groups]\n{declaration}\n")
                self.assertTrue(any(diagnostic in error for error in self.validate()))

    def test_governed_markers_extras_and_malformed_named_declarations(self) -> None:
        path = self.fixture / "pyproject.toml"
        original = path.read_text()
        for requirement in ('ruff>=0.13,<1; python_version >= "3.11"', "ruff[cli]>=0.13,<1", "ruff???"):
            with self.subTest(requirement=requirement):
                path.write_text(original.replace("dependencies = []", f"dependencies = [{requirement!r}]"))
                errors = self.validate()
                if "[cli]" in requirement:
                    self.assertEqual(errors, [])
                else:
                    self.assertTrue(any("unsupported" in error for error in errors))

    def test_groups_without_project_metadata_are_still_checked(self) -> None:
        (self.fixture / "pyproject.toml").write_text(
            '[dependency-groups]\ndev = ["pytest>=100,<200"]\n'
        )
        self.assertTrue(any("pytest" in error for error in self.validate()))

    def test_malformed_governed_names_and_extras_are_not_ignored(self) -> None:
        path = self.fixture / "pyproject.toml"
        original = path.read_text()
        for name in ("ruff.", "ruff-", "ruff[,,,]", "ruff[cli.]", "ruff[]", "ruff[cli,]", "ruff[,cli]"):
            with self.subTest(name=name):
                path.write_text(original.replace("dependencies = []", f'dependencies = ["{name}>=0.13,<1"]'))
                self.assertTrue(any("ruff" in error for error in self.validate()))
        for name in ("ruff[cli]", "ruff[cli, speed]", "ruff[ci-tools,speed]"):
            with self.subTest(name=name):
                path.write_text(original.replace("dependencies = []", f'dependencies = ["{name}>=0.13,<1"]'))
                self.assertEqual(self.validate(), [])


if __name__ == "__main__":
    unittest.main()
