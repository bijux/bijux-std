"""Exercise the operational synchronizer with real, isolated consumer checkouts."""
from __future__ import annotations

import json
import os
from pathlib import Path
import runpy
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github/scripts/sync_github_standards.py"


class SynchronizationCheckoutSafetyTests(unittest.TestCase):
    def setUp(self):
        owner = ROOT / "artifacts/tests/synchronization-checkout-safety"
        owner.mkdir(parents=True, exist_ok=True)
        self.sandbox = tempfile.TemporaryDirectory(dir=owner)
        self.addCleanup(self.sandbox.cleanup)
        self.root = Path(self.sandbox.name)
        self.source = self.root / "source"
        for name in (".github", "shared"):
            shutil.copytree(ROOT / name, self.source / name)
        (self.source / ".gitignore").write_text("artifacts/\n")
        self.env = dict(os.environ, BIJUX_STD_REPO=str(self.source), PYTHONDONTWRITEBYTECODE="1")
        self.env["TMPDIR"] = str(ROOT / "artifacts/synchronization/process")
        previous = os.environ.get("BIJUX_STD_REPO")
        os.environ["BIJUX_STD_REPO"] = str(self.source)
        try:
            self.sync = runpy.run_path(str(SCRIPT))
            for relative, body in self.sync["WORKFLOW_EXECUTION"].capture_sources(self.source).items():
                (self.source / relative).write_bytes(body)
        finally:
            if previous is None:
                os.environ.pop("BIJUX_STD_REPO", None)
            else:
                os.environ["BIJUX_STD_REPO"] = previous
        self.initialize(self.source, "bijux-std")
        self.targets = {}
        for name in ("bijux-atlas", "bijux-canon"):
            target = self.root / name
            (target / ".github/standards").mkdir(parents=True)
            for pin, sha in (("bijux-std.sha", "a" * 40), ("bijux-docs.sha", "b" * 40)):
                (target / ".github/standards" / pin).write_text(sha + "\n")
            (target / "README.md").write_text("consumer-owned content\n")
            (target / ".gitignore").write_text("artifacts/\n")
            self.initialize(target, name)
            self.targets[name] = target
            self.env[self.sync["repository_checkout_variable"](name)] = str(target)

    @staticmethod
    def git(root, *arguments):
        return subprocess.run(["git", "-C", str(root), *arguments], check=True, text=True,
                              capture_output=True).stdout.strip()

    def initialize(self, root, repository):
        self.git(root, "init", "-q", "-b", "main")
        self.git(root, "config", "user.name", "Bijux fixture")
        self.git(root, "config", "user.email", "bijux@example.invalid")
        self.git(root, "remote", "add", "origin", f"https://github.com/bijux/{repository}.git")
        self.git(root, "add", "--all")
        self.git(root, "commit", "-qm", "test(std): define synchronization fixture")

    @staticmethod
    def tree(root):
        result = {}
        for path in root.rglob("*"):
            relative = path.relative_to(root)
            if relative.parts[0] in {".git", "artifacts"}:
                continue
            mode = path.lstat().st_mode
            result[relative.as_posix()] = (stat.S_IFMT(mode), mode & 0o111,
                os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None)
        return result

    def state(self, root):
        return (self.tree(root), self.git(root, "rev-parse", "HEAD"),
                self.git(root, "symbolic-ref", "--short", "HEAD"),
                self.git(root, "diff", "--cached", "--binary"), self.git(root, "diff", "--binary"))

    def synchronize(self, *arguments, env=None):
        return subprocess.run([sys.executable, str(SCRIPT), *arguments], cwd=self.source,
                              env=env or self.env, capture_output=True, text=True)

    def refuse_without_writes(self, *arguments, env=None):
        before = {name: self.state(root) for name, root in self.targets.items()}
        source_before = self.state(self.source)
        result = self.synchronize(*arguments, env=env)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(source_before, self.state(self.source))
        self.assertEqual(before, {name: self.state(root) for name, root in self.targets.items()})
        return result

    def test_all_local_work_states_are_refused_without_any_target_write(self):
        atlas = self.targets["bijux-atlas"]
        for state in ("staged", "unstaged", "untracked"):
            with self.subTest(state=state):
                path = atlas / ("README.md" if state != "untracked" else ".github/consumer-owned.txt")
                path.write_text("preserve exact user work\n")
                if state == "staged":
                    self.git(atlas, "add", "--", str(path))
                result = self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon")
                self.assertIn("preserve staged, unstaged and untracked", result.stderr)
                if state == "untracked":
                    path.unlink()
                else:
                    self.git(atlas, "restore", "--staged", "--worktree", "--", "README.md")

    def test_partial_availability_and_duplicate_paths_refuse_entire_fleet(self):
        variable = self.sync["repository_checkout_variable"]("bijux-canon")
        for path in (self.root / "missing", self.targets["bijux-atlas"]):
            with self.subTest(path=path):
                self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon",
                                          env=dict(self.env, **{variable: str(path)}))
        alias = self.root / "checkout-alias"
        alias.symlink_to(self.targets["bijux-atlas"], target_is_directory=True)
        self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon",
                                  env=dict(self.env, **{variable: str(alias)}))

    def test_wrong_checkout_root_origin_and_branch_refuse_before_generation(self):
        target = self.targets["bijux-canon"]
        variable = self.sync["repository_checkout_variable"]("bijux-canon")
        self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon",
                                  env=dict(self.env, **{variable: str(target / ".github")}))
        self.git(target, "remote", "set-url", "origin", "https://github.com/other/bijux-canon.git")
        self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon")
        self.git(target, "remote", "set-url", "origin", "https://github.com/bijux/bijux-canon.git")
        self.git(target, "checkout", "-qb", "feature/consumer-domain")
        result = self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon")
        self.assertIn("target branch must be main", result.stderr)

    def test_divergent_existing_generated_branch_refuses_without_switching(self):
        target = self.targets["bijux-canon"]
        branch = "chore/github-standards-sync/bijux-canon"
        self.git(target, "checkout", "-qb", branch)
        (target / "README.md").write_text("unique branch work\n")
        self.git(target, "add", "--", "README.md")
        self.git(target, "commit", "-qm", "test(domain): preserve unique branch work")
        self.git(target, "checkout", "-q", "main")
        result = self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon", "--create-branch")
        self.assertIn("existing intended branch diverges", result.stderr)

    def test_incompatible_modes_refuse_before_any_generation(self):
        for arguments in (("--open-pr",), ("--track-merge-status",), ("--couple-docs-pin",)):
            with self.subTest(arguments=arguments):
                self.refuse_without_writes("--repo", "bijux-atlas", *arguments)

    def test_mixed_ownership_legacy_tree_is_preserved_and_refused(self):
        target = self.targets["bijux-canon"]
        path = target / "shared/bijux-gh/consumer-owned.txt"
        path.parent.mkdir(parents=True)
        path.write_text("durable consumer work\n")
        self.git(target, "add", "--", "shared")
        self.git(target, "commit", "-qm", "test(domain): retain mixed legacy tree")
        result = self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon")
        self.assertIn("mixed-ownership legacy tree", result.stderr)

    def test_ignored_managed_file_and_symlink_ancestor_refuse_entire_fleet(self):
        target = self.targets["bijux-canon"]
        (target / ".git/info/exclude").write_text(".github/CODEOWNERS\n.github/scripts\n")
        managed = target / ".github/CODEOWNERS"
        managed.write_text("ignored user work\n")
        self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon")
        managed.unlink()
        outside = self.root / "external-owned"
        outside.mkdir()
        (target / ".github/scripts").symlink_to(outside, target_is_directory=True)
        self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon")
        self.assertEqual(list(outside.iterdir()), [])

    def test_generated_commit_matches_complete_owned_diff_and_repeated_generation(self):
        target = self.targets["bijux-atlas"]
        source_before = self.state(self.source)
        result = self.synchronize("--repo", "bijux-atlas", "--create-branch", "--advance-std-sha")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state(self.source), source_before)
        self.assertEqual((target / "README.md").read_text(), "consumer-owned content\n")
        self.assertEqual((target / ".github/standards/bijux-docs.sha").read_text(), "b" * 40 + "\n")
        self.assertEqual((target / ".github/standards/bijux-std.sha").read_text(), self.git(self.source, "rev-parse", "HEAD") + "\n")
        expected, absent = self.sync["WORKFLOW_EXECUTION"].verification.expected_projection(self.source, target, "bijux-atlas")
        expected_paths = {p for p, body in expected.items() if body is not None}
        expected_paths |= {".github/bijux-std-shared.sha256", ".github/standards/bijux-std.sha"}
        actual = set(self.git(target, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines())
        self.assertEqual(actual, expected_paths)
        self.assertTrue(all(not (target / path).exists() for path in absent))
        self.assertEqual(self.git(target, "status", "--porcelain"), "")
        before = self.state(target)
        result = self.synchronize("--repo", "bijux-atlas", "--create-branch", "--advance-std-sha")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state(target), before)

    def test_complete_commit_boundary_refuses_unreviewed_changes_and_existing_index(self):
        target = self.targets["bijux-atlas"]
        generated = target / ".github/generated.txt"
        generated.write_text("generated content\n")
        (target / ".github/unrelated.txt").write_text("unreviewed user content\n")
        safety = self.sync["WORKFLOW_EXECUTION"].synchronization
        before = self.state(target)
        with self.assertRaisesRegex(ValueError, "escaped the reviewed owned path set"):
            safety.commit_paths(target, {".github/generated.txt"}, "chore(github): adopt reviewed governance")
        self.assertEqual(self.state(target), before)
        self.git(target, "add", "--", ".github/unrelated.txt")
        before = self.state(target)
        with self.assertRaisesRegex(ValueError, "pre-existing index"):
            safety.commit_paths(target, {".github/generated.txt"}, "chore(github): adopt reviewed governance")
        self.assertEqual(self.state(target), before)
