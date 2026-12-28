"""Executable workflow reference admission, independent of YAML spelling."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from .policy_fixtures import MODULE, ROOT

CHECKER = ROOT / ".github/scripts/check_pinned_actions.py"
SHA = "0123456789abcdef0123456789abcdef01234567"


class ActionReferenceAdmissionTests(unittest.TestCase):
    def check(self, content: str):
        with tempfile.TemporaryDirectory() as directory:
            workflow = Path(directory) / "workflow.yml"
            workflow.write_text(content)
            return subprocess.run([sys.executable, str(CHECKER), str(workflow)], text=True, capture_output=True)

    def test_mutable_references_cannot_hide_behind_yaml_spelling(self):
        sources = {
            "quoted": 'jobs: {verify: {steps: [{"uses": "actions/checkout@main"}]}}',
            "named": "jobs:\n  verify:\n    steps:\n      - name: checkout\n        uses: actions/checkout@v7\n",
            "reusable": "jobs: {verify: {uses: owner/repo/.github/workflows/verify.yml@main}}",
            "nested-action": "jobs: {verify: {steps: [{uses: owner/repo/actions/build@v1}]}}",
            "expression": "jobs: {verify: {steps: [{uses: '${{ inputs.action }}'}]}}",
        }
        for name, content in sources.items():
            with self.subTest(name=name):
                result = self.check(content)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("unpinned action reference", result.stderr)
                self.assertIn("jobs.verify", result.stderr)

    def test_full_sha_references_and_existing_local_container_exceptions_pass(self):
        content = f'''jobs:
  verify:
    steps:
      - name: checkout
        "uses": "actions/checkout@{SHA}"
      - uses: owner/repo/actions/build@{SHA}
      - uses: ./owned/action
      - uses: docker://alpine:3.22
  reusable:
    uses: owner/repo/.github/workflows/verify.yml@{SHA}
  local:
    uses: ./.github/workflows/verify.yml
'''
        result = self.check(content)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_malformed_or_ambiguous_yaml_fails_closed(self):
        sources = [
            "jobs: [", "jobs: {}\n---\njobs: {}", "jobs: {}\njobs: {}",
            "jobs: {verify: {steps: [{uses: actions/checkout@main, uses: './owned'}]}}",
            "jobs: {verify: {steps: [!!python/object/apply:os.system ['false']]}}",
            "jobs: {verify: {steps: &steps [{uses: './owned'}]}, alias: {steps: *steps}}",
        ]
        for content in sources:
            with self.subTest(content=content):
                result = self.check(content)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_reference_and_execution_shapes_require_correct_types(self):
        sources = [
            "jobs: {verify: {uses: null}}", "jobs: {verify: {uses: 123}}",
            "jobs: {verify: {steps: [{uses: [actions/checkout@main]}]}}",
            "jobs: {verify: {steps: [{uses: ''}]}}", "jobs: {verify: 123}",
            "jobs: {verify: {steps: {uses: './owned'}}}", "jobs: {verify: {steps: ['not-a-step']}}",
        ]
        for content in sources:
            with self.subTest(content=content):
                result = self.check(content)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_input_named_uses_is_not_an_action_reference(self):
        result = self.check("jobs: {verify: {steps: [{run: echo, env: {uses: ordinary-input}}]}}")
        self.assertEqual(result.returncode, 0, result.stderr)

    def profile_fixture(self, root, *, consumer=False):
        inventory = {"version": 1, "managed_workflows": [
            {"id": name, "source": f"shared/bijux-gh/workflows/{name}.yml",
             "consumer_runtime": f".github/workflows/{name}.yml"}
            for name in ("github-policy", "release-pypi")
        ]}
        repository = {"name": "bijux-atlas" if consumer else "bijux-std",
                      "workflow_allowlist": ["github-policy"]}
        if consumer:
            repository["workflow_wrappers"] = {"ci": {"jobs": {"verify": {"steps": []}}}}
            repository["repository_owned_workflows"] = [".github/workflows/product.yml"]
        manifest = root / ".github/standards/repo-config.manifest.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({"workflow_inventory": inventory, "repositories": [repository]}))
        required = [".github/workflows/bijux-std.yml", ".github/workflows/automerge-pr.yml",
                    ".github/workflows/github-policy.yml"]
        if consumer:
            required += [".github/workflows/ci.yml", ".github/workflows/product.yml"]
        else:
            required += [".github/standards/workflow-sources/bijux-std.yml",
                         "shared/bijux-gh/workflows/github-policy.yml",
                         "shared/bijux-gh/workflows/release-pypi.yml"]
        for relative in required:
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"jobs: {{verify: {{steps: [{{uses: actions/checkout@{SHA}}}]}}}}")
        checker = root / ".github/scripts/check_pinned_actions.py"
        checker.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(CHECKER, checker)
        shutil.copytree(CHECKER.parent / "workflow_execution", checker.parent / "workflow_execution",
                        ignore=shutil.ignore_patterns("__pycache__"))
        return checker, required

    def profile_check(self, root, *, consumer=False):
        checker, required = self.profile_fixture(root, consumer=consumer)
        arguments = [sys.executable, str(checker), "--manifest-managed", ".github/standards/repo-config.manifest.json",
                     "--profile", "consumer" if consumer else "source"]
        if consumer:
            arguments += ["--repository", "bijux-atlas"]
        return arguments, required

    def test_empty_directory_requires_explicit_workflow_free_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = subprocess.run([sys.executable, str(CHECKER), str(root)], text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("no workflow files", result.stderr)
            free = subprocess.run([sys.executable, str(CHECKER), "--profile", "workflow-free", str(root)],
                                  text=True, capture_output=True)
            self.assertEqual(free.returncode, 0, free.stderr)
            self.assertEqual(json.loads(free.stdout)["inspected_inputs"], [])
            (root / "unexpected.yml").write_text("jobs: {}")
            populated = subprocess.run([sys.executable, str(CHECKER), "--profile", "workflow-free", str(root)],
                                       text=True, capture_output=True)
            self.assertEqual(populated.returncode, 1, populated.stderr)

    def test_partial_source_profile_cannot_hide_a_missing_declared_input(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments, required = self.profile_check(root)
            for relative in required:
                with self.subTest(relative=relative):
                    path = root / relative
                    content = path.read_bytes()
                    path.unlink()
                    result = subprocess.run(arguments, cwd=root, text=True, capture_output=True)
                    path.write_bytes(content)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn(relative, result.stderr)
                    self.assertIn("missing path", result.stderr)

    def test_default_manifest_source_selection_refuses_missing_input_beside_valid_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.profile_fixture(root)
            (root / "shared/bijux-gh/workflows/release-pypi.yml").unlink()
            result = subprocess.run([sys.executable, str(CHECKER), "--manifest-managed", ".github/standards/repo-config.manifest.json",
                                     ".github/workflows"], cwd=root, text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("shared/bijux-gh/workflows/release-pypi.yml", result.stderr)

    def test_required_workflow_file_cannot_be_replaced_by_a_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments, _ = self.profile_check(root, consumer=True)
            path = root / ".github/workflows/ci.yml"
            path.unlink()
            path.mkdir()
            (path / "unrelated.yml").write_text("jobs: {}")
            result = subprocess.run(arguments, cwd=root, text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("required workflow must be a file", result.stderr)

    def test_empty_explicit_directory_is_not_hidden_by_another_valid_workflow(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "empty").mkdir()
            (root / "valid.yml").write_text("jobs: {}")
            result = subprocess.run([sys.executable, str(CHECKER), str(root / "empty"), str(root / "valid.yml")],
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("no workflow files", result.stderr)

    def test_source_only_profile_inspects_all_sources_and_reports_runtime_exclusions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments, required = self.profile_check(root)
            result = subprocess.run(arguments, cwd=root, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            record = json.loads(result.stdout)
            self.assertEqual(set(record["required_inputs"]), set(required))
            self.assertEqual(set(record["inspected_inputs"]), set(required))
            self.assertIn(".github/workflows/release-pypi.yml", record["excluded_inputs"])
            mutable = root / "shared/bijux-gh/workflows/release-pypi.yml"
            mutable.write_text("jobs: {verify: {uses: owner/repo/.github/workflows/verify.yml@main}}")
            result = subprocess.run(arguments, cwd=root, text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("unpinned action reference", result.stderr)

    def test_consumer_entrypoint_requires_selected_base_wrapper_and_product_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments, required = self.profile_check(root, consumer=True)
            result = subprocess.run(arguments, cwd=root, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            record = json.loads(result.stdout)
            self.assertEqual(set(record["inspected_inputs"]), set(required))
            self.assertIn("shared/bijux-gh/workflows/github-policy.yml", record["excluded_inputs"])
            self.assertIn(".github/workflows/release-pypi.yml", record["excluded_inputs"])
            for relative in required:
                with self.subTest(relative=relative):
                    path = root / relative
                    content = path.read_bytes()
                    path.unlink()
                    result = subprocess.run(arguments, cwd=root, text=True, capture_output=True)
                    path.write_bytes(content)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn(relative, result.stderr)

    def test_empty_managed_profiles_and_optional_mutable_workflows_refuse(self):
        for consumer in (False, True):
            with self.subTest(consumer=consumer), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                arguments, required = self.profile_check(root, consumer=consumer)
                optional = root / ".github/workflows/extra.yaml"
                optional.write_text("jobs: {verify: {uses: owner/repo/.github/workflows/verify.yml@main}}")
                result = subprocess.run(arguments, cwd=root, text=True, capture_output=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("unpinned action reference", result.stderr)
                self.assertIn(".github/workflows/extra.yaml", json.loads(result.stdout)["inspected_inputs"])
                optional.unlink()
                for relative in required:
                    (root / relative).unlink()
                result = subprocess.run(arguments, cwd=root, text=True, capture_output=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("no workflow files", result.stderr)

    def test_hosted_policy_entrypoint_selects_real_source_and_consumer_inputs(self):
        policy = MODULE.parse_workflow((ROOT / "shared/bijux-gh/workflows/github-policy.yml").read_bytes(), "policy")
        command = next(step["run"] for step in policy["jobs"]["policy"]["steps"]
                       if "check_pinned_actions.py" in step.get("run", ""))
        for consumer in (False, True):
            with self.subTest(consumer=consumer), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                self.profile_fixture(root, consumer=consumer)
                environment = dict(os.environ, GITHUB_REPOSITORY="bijux/bijux-atlas" if consumer else "bijux/bijux-std")
                result = subprocess.run(["bash", "-c", command], cwd=root, env=environment, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["profile"], "consumer" if consumer else "source")
                (root / ".github/workflows/github-policy.yml").unlink()
                result = subprocess.run(["bash", "-c", command], cwd=root, env=environment, text=True, capture_output=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(".github/workflows/github-policy.yml", result.stderr)

    def test_managed_profile_cannot_be_replaced_by_workflow_free_or_unknown_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments, _ = self.profile_check(root, consumer=True)
            for changed in [arguments[:-1] + ["absent-repository"],
                            [sys.executable, str(CHECKER), "--manifest-managed", ".github/standards/repo-config.manifest.json",
                             "--profile", "workflow-free"]]:
                result = subprocess.run(changed, cwd=root, text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_missing_manifest_and_malformed_inventory_fail_without_traceback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments, _ = self.profile_check(root)
            for content in [None, "{", '{"workflow_inventory": {"version": 1, "managed_workflows": []}}']:
                manifest = root / ".github/standards/repo-config.manifest.json"
                if content is None:
                    manifest.unlink()
                else:
                    manifest.write_text(content)
                result = subprocess.run(arguments, cwd=root, text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_container_and_local_inputs_are_reported_outside_remote_pin_guarantee(self):
        result = self.check("""jobs:
  verify:
    container: alpine:3.22
    services:
      database: {image: "postgres:17"}
    steps:
      - uses: ./owned/composite
      - uses: docker://alpine:3.22
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        exclusions = json.loads(result.stdout)["outside_pin_guarantee"]
        self.assertEqual({entry["kind"] for entry in exclusions},
                         {"job-container", "service-container", "local-reference", "container-reference"})
        self.assertEqual({entry["reference"] for entry in exclusions},
                         {"alpine:3.22", "postgres:17", "./owned/composite", "docker://alpine:3.22"})

    def test_absent_parser_cannot_admit_an_unchecked_workflow(self):
        with tempfile.TemporaryDirectory() as directory:
            workflow = Path(directory) / "workflow.yml"
            workflow.write_text(f"jobs: {{verify: {{steps: [{{uses: actions/checkout@{SHA}}}]}}}}")
            environment = dict(os.environ, PATH=directory)
            result = subprocess.run([sys.executable, str(CHECKER), str(workflow)], env=environment, text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("ruby is required", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_each_hosted_caller_explicitly_admits_the_parser_before_validation(self):
        policy = MODULE.parse_workflow((ROOT / "shared/bijux-gh/workflows/github-policy.yml").read_bytes(), "policy")
        standard = MODULE.parse_workflow((ROOT / ".github/standards/workflow-sources/bijux-std.yml").read_bytes(), "standard")
        native = MODULE.parse_workflow((ROOT / ".github/workflows/bijux-std.yml").read_bytes(), "native")
        for name, steps in [("policy", policy["jobs"]["policy"]["steps"]), ("standard", standard["jobs"]["checks"]["steps"]),
                            ("native", native["jobs"]["checks"]["steps"])]:
            with self.subTest(name=name):
                checker = next(index for index, step in enumerate(steps) if "check_pinned_actions.py" in step.get("run", ""))
                if name == "native":
                    provision = next(index for index, step in enumerate(steps)
                                     if step.get('name') == 'Bootstrap independently locked tool and system supply')
                    self.assertLess(provision, checker)
                    self.assertNotIn('if', steps[provision])
                    self.assertIn('-m bijux_ci.runtime.bootstrap', steps[provision]['run'])
                    self.assertIn("record['tools']['ruby']['environment']", steps[provision]['run'])
                    lock = json.loads((ROOT / 'shared/bijux-ci/bijux_ci/runtime/supply.lock.json').read_bytes())
                    self.assertEqual(lock['tools']['ruby']['version'], '3.3.12')
                    bootstrap = (ROOT / 'shared/bijux-ci/bijux_ci/runtime/bootstrap.py').read_text()
                    self.assertIn('Installed runtime executable differs from its locked archive', bootstrap)
                    self.assertIn('YAML.respond_to?(:parse_stream)', bootstrap)
                    continue
                provision = next(index for index, step in enumerate(steps) if step.get("uses", "").startswith("ruby/setup-ruby@"))
                admission = next(index for index, step in enumerate(steps) if "Ruby 3.3.12 required" in step.get("run", ""))
                self.assertLess(provision, admission)
                self.assertLess(admission, checker)
                self.assertEqual(steps[provision]["with"]["ruby-version"], "3.3.12")
                self.assertIn("YAML.respond_to?(:parse_stream)", steps[admission]["run"])
                if name == "policy":
                    self.assertNotIn("if", steps[provision])
                    self.assertNotIn("if", steps[admission])
                else:
                    self.assertEqual(steps[provision]["if"], "${{ matrix.check == 'standard' }}")
                    self.assertEqual(steps[admission]["if"], "${{ matrix.check == 'standard' }}")
