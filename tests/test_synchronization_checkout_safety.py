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
from unittest import mock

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

    def index_state(self, root):
        index = Path(self.git(root, "rev-parse", "--git-path", "index"))
        if not index.is_absolute():
            index = root / index
        return (index.read_bytes(), self.git(root, "ls-files", "-v", "-z"),
                self.git(root, "ls-files", "-f", "-z"))

    def refuse_hidden_index_edit(self, flag):
        target = self.targets["bijux-atlas"]
        initial = self.synchronize("--repo", "bijux-atlas")
        self.assertEqual(initial.returncode, 0, initial.stderr)
        managed = target / ".github/CODEOWNERS"
        self.git(target, "update-index", flag, ".github/CODEOWNERS")
        managed.write_bytes(b"preserve hidden consumer authority\n")
        self.assertEqual(self.git(target, "status", "--porcelain"), "")
        before = {name: self.state(root) for name, root in self.targets.items()}
        indexes = {name: self.index_state(root) for name, root in self.targets.items()}
        source_before, source_index = self.state(self.source), self.index_state(self.source)
        result = self.synchronize("--repo", "bijux-atlas", "--repo", "bijux-canon")
        self.assertEqual(managed.read_bytes(), b"preserve hidden consumer authority\n", result.stderr)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("index flags", result.stderr)
        self.assertEqual(before, {name: self.state(root) for name, root in self.targets.items()})
        self.assertEqual(indexes, {name: self.index_state(root) for name, root in self.targets.items()})
        self.assertEqual((source_before, source_index), (self.state(self.source), self.index_state(self.source)))

    def test_assume_unchanged_managed_edits_refuse_before_any_fleet_mutation(self):
        self.refuse_hidden_index_edit("--assume-unchanged")

    def test_skip_worktree_managed_edits_refuse_before_any_fleet_mutation(self):
        self.refuse_hidden_index_edit("--skip-worktree")

    def test_sparse_and_stat_hiding_configuration_refuse_without_changing_the_index(self):
        cases = (("core.ignorestat", "true"), ("core.sparseCheckout", "true"),
                 ("core.sparseCheckoutCone", "true"), ("index.sparse", "true"),
                 ("core.splitIndex", "true"), ("core.untrackedCache", "true"),
                 ("core.trustctime", "false"), ("core.checkStat", "minimal"))
        for name, value in cases:
            with self.subTest(configuration=name):
                target = self.root / name
                shutil.copytree(self.targets["bijux-atlas"], target, ignore=shutil.ignore_patterns(".git"))
                self.initialize(target, "bijux-atlas")
                self.git(target, "config", name, value)
                before, index = self.state(target), self.index_state(target)
                config = (target / ".git/config").read_bytes()
                variable = self.sync["repository_checkout_variable"]("bijux-atlas")
                result = self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon",
                                                  env=dict(self.env, **{variable: str(target)}))
                self.assertIn(name, result.stderr)
                self.assertEqual((self.state(target), self.index_state(target)), (before, index))
                self.assertEqual((target / ".git/config").read_bytes(), config)

    def test_configured_fsmonitor_is_refused_before_invoking_its_hook(self):
        target = self.targets["bijux-atlas"]
        sentinel = self.root / "monitor-invoked"
        hook = self.root / "filesystem-monitor.py"
        hook.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nPath({str(sentinel)!r}).write_text('unexpected monitor invocation')\n")
        hook.chmod(0o755)
        self.git(target, "config", "core.fsmonitor", str(hook))
        tree = self.tree(target)
        index = (target / ".git/index").read_bytes()
        config = (target / ".git/config").read_bytes()
        result = self.synchronize("--repo", "bijux-atlas", "--repo", "bijux-canon")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("core.fsmonitor", result.stderr)
        self.assertFalse(sentinel.exists())
        self.assertEqual((self.tree(target), (target / ".git/index").read_bytes(),
                          (target / ".git/config").read_bytes()), (tree, index, config))

    def test_existing_split_index_is_refused_without_converting_its_storage(self):
        target = self.targets["bijux-atlas"]
        self.git(target, "update-index", "--split-index")
        before, index = self.state(target), self.index_state(target)
        shared = self.git(target, "rev-parse", "--shared-index-path")
        shared_path = Path(shared) if Path(shared).is_absolute() else target / shared
        shared_bytes = shared_path.read_bytes()
        result = self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon")
        self.assertIn("shared split index", result.stderr)
        self.assertEqual((self.state(target), self.index_state(target)), (before, index))
        self.assertEqual(self.git(target, "rev-parse", "--shared-index-path"), shared)
        self.assertEqual(shared_path.read_bytes(), shared_bytes)

    def test_clean_filter_cannot_replace_committed_generated_bytes(self):
        target = self.targets["bijux-atlas"]
        attributes = target / ".gitattributes"
        attributes.write_text(".github/CODEOWNERS filter=bijux-proof\n")
        self.git(target, "add", "--", ".gitattributes")
        self.git(target, "commit", "-qm", "test(std): declare controlled Git attributes")
        self.git(target, "config", "filter.bijux-proof.clean", "printf 'unreviewed filter bytes\\n'")
        self.git(target, "config", "filter.bijux-proof.required", "true")
        before = {name: self.state(root) for name, root in self.targets.items()}
        indexes = {name: self.index_state(root) for name, root in self.targets.items()}
        source_before, source_index = self.state(self.source), self.index_state(self.source)
        result = self.synchronize("--repo", "bijux-atlas", "--repo", "bijux-canon")
        committed = subprocess.run(["git", "-C", str(target), "show", "HEAD:.github/CODEOWNERS"], capture_output=True)
        self.assertNotEqual(result.returncode, 0, f"committed generated bytes: {committed.stdout!r}")
        self.assertIn("transforming Git attribute", result.stderr)
        self.assertNotEqual(committed.returncode, 0)
        self.assertEqual(before, {name: self.state(root) for name, root in self.targets.items()})
        self.assertEqual(indexes, {name: self.index_state(root) for name, root in self.targets.items()})
        self.assertEqual((source_before, source_index), (self.state(self.source), self.index_state(self.source)))

    def test_transforming_attribute_sources_and_line_configuration_refuse_before_writes(self):
        cases = (("tracked", "working-tree-encoding=UTF-16LE"), ("info", "ident"),
                 ("global", "text=auto"), ("tracked", "eol=crlf"),
                 ("core.autocrlf", "true"), ("core.autocrlf", "input"), ("core.eol", "crlf"))
        for number, (location, value) in enumerate(cases):
            with self.subTest(location=location, value=value):
                target = self.root / f"attributes-{number}"
                shutil.copytree(self.targets["bijux-atlas"], target, ignore=shutil.ignore_patterns(".git"))
                self.initialize(target, "bijux-atlas")
                if location.startswith("core."):
                    self.git(target, "config", location, value)
                else:
                    path = target / (".gitattributes" if location == "tracked" else ".git/info/attributes")
                    if location == "global":
                        path = self.root / f"attributes-{number}.txt"
                        self.git(target, "config", "core.attributesFile", str(path))
                    path.write_text(".github/CODEOWNERS " + value + "\n")
                    if location == "tracked":
                        self.git(target, "add", "--", ".gitattributes")
                        self.git(target, "commit", "-qm", "test(std): declare controlled Git attributes")
                before, index = self.state(target), self.index_state(target)
                config = (target / ".git/config").read_bytes()
                variable = self.sync["repository_checkout_variable"]("bijux-atlas")
                result = self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon",
                                                  env=dict(self.env, **{variable: str(target)}))
                self.assertIn("transforming Git", result.stderr)
                self.assertEqual((self.state(target), self.index_state(target)), (before, index))
                self.assertEqual((target / ".git/config").read_bytes(), config)

    def test_nontransforming_attributes_keep_committed_generated_bytes_exact(self):
        target = self.targets["bijux-atlas"]
        (target / ".gitattributes").write_text("* -filter -text -ident -working-tree-encoding -eol\n")
        self.git(target, "add", "--", ".gitattributes")
        self.git(target, "commit", "-qm", "test(std): disable byte transformations explicitly")
        self.git(target, "config", "core.eol", "lf")
        result = self.synchronize("--repo", "bijux-atlas")
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = (self.source / ".github/CODEOWNERS").read_bytes()
        self.assertEqual(subprocess.check_output(["git", "-C", str(target), "show", "HEAD:.github/CODEOWNERS"]), expected)

    def test_lf_auto_attributes_keep_generated_and_binary_bytes_exact(self):
        target = self.targets["bijux-atlas"]
        (target / ".gitattributes").write_text("* text=auto eol=lf\n*.png binary\n")
        (target / "asset.png").write_bytes(b"binary\0\r\nbytes\n")
        self.git(target, "add", "--", ".gitattributes", "asset.png")
        self.git(target, "commit", "-qm", "test(std): declare LF checkout policy")
        result = self.synchronize("--repo", "bijux-atlas")
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = (self.source / ".github/CODEOWNERS").read_bytes()
        self.assertEqual(subprocess.check_output(["git", "-C", str(target), "show", "HEAD:.github/CODEOWNERS"]), expected)
        self.assertEqual((target / "asset.png").read_bytes(), b"binary\0\r\nbytes\n")

    def test_lf_auto_refuses_normalized_hidden_consumer_edits(self):
        target = self.targets["bijux-atlas"]
        (target / ".gitattributes").write_text("* text=auto eol=lf\n")
        self.git(target, "add", "--", ".gitattributes")
        self.git(target, "commit", "-qm", "test(std): declare LF checkout policy")
        readme = target / "README.md"
        readme.write_bytes(readme.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.git(target, "diff", "--name-only"), "")
        before = self.tree(target)
        result = self.synchronize("--repo", "bijux-atlas")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("raw tracked bytes", result.stderr)
        self.assertEqual(before, self.tree(target))

    def test_lf_auto_refuses_normalized_hidden_managed_edits(self):
        target = self.targets["bijux-atlas"]
        initial = self.synchronize("--repo", "bijux-atlas")
        self.assertEqual(initial.returncode, 0, initial.stderr)
        (target / ".gitattributes").write_text("* text=auto eol=lf\n")
        self.git(target, "add", "--", ".gitattributes")
        self.git(target, "commit", "-qm", "test(std): declare LF checkout policy")
        managed = target / ".github/CODEOWNERS"
        managed.write_bytes(managed.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.git(target, "diff", "--name-only"), "")
        before, index = self.tree(target), self.index_state(target)
        result = self.synchronize("--repo", "bijux-atlas")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("raw tracked bytes", result.stderr)
        self.assertEqual((before, index), (self.tree(target), self.index_state(target)))

    def test_lf_auto_admits_binary_candidate_without_normalization(self):
        target = self.targets["bijux-atlas"]
        (target / ".gitattributes").write_text("* text=auto eol=lf\n*.bin binary\n")
        self.git(target, "add", "--", ".gitattributes")
        self.git(target, "commit", "-qm", "test(std): declare LF checkout policy")
        before, index = self.tree(target), self.index_state(target)
        self.sync["WORKFLOW_EXECUTION"].synchronization.admit_reviewed_bytes(
            target, {".github/generated.bin": (b"binary\0\r\n", False)}
        )
        self.assertEqual((before, index), (self.tree(target), self.index_state(target)))

    def test_lf_auto_refuses_attribute_change_before_staging_without_filter(self):
        target = self.targets["bijux-atlas"]
        (target / ".gitattributes").write_text("* text=auto eol=lf\n")
        self.git(target, "add", "--", ".gitattributes")
        self.git(target, "commit", "-qm", "test(std): declare LF checkout policy")
        relative = ".github/generated.yml"
        reviewed = {relative: (b"reviewed bytes\n", False)}
        safety = self.sync["WORKFLOW_EXECUTION"].synchronization
        safety.admit_reviewed_bytes(target, reviewed)
        sentinel = self.root / "filter-invoked"
        self.git(target, "config", "filter.proof.clean", f"touch '{sentinel}'")
        (target / ".git/info/attributes").write_text(relative + " filter=proof\n")
        (target / relative).write_bytes(reviewed[relative][0])
        index, head = self.index_state(target), self.git(target, "rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "transforming Git attribute"):
            safety.commit_paths(target, {relative}, "chore(github): adopt reviewed governance", reviewed=reviewed)
        self.assertFalse(sentinel.exists())
        self.assertEqual((index, head), (self.index_state(target), self.git(target, "rev-parse", "HEAD")))
        self.assertEqual((target / relative).read_bytes(), reviewed[relative][0])

    def test_lf_auto_refuses_hidden_edit_after_preflight_before_staging(self):
        target = self.targets["bijux-atlas"]
        (target / ".gitattributes").write_text("* text=auto eol=lf\n")
        self.git(target, "add", "--", ".gitattributes")
        self.git(target, "commit", "-qm", "test(std): declare LF checkout policy")
        relative = ".github/generated.yml"
        reviewed = {relative: (b"reviewed bytes\n", False)}
        safety = self.sync["WORKFLOW_EXECUTION"].synchronization
        safety.admit_checkout(target, "bijux-atlas", branch="main")
        safety.admit_reviewed_bytes(target, reviewed)
        (target / relative).write_bytes(reviewed[relative][0])
        readme = target / "README.md"
        readme.write_bytes(readme.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.git(target, "diff", "--name-only"), "")
        index, head = self.index_state(target), self.git(target, "rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "raw tracked bytes"):
            safety.commit_paths(target, {relative}, "chore(github): adopt reviewed governance", reviewed=reviewed)
        self.assertEqual((index, head), (self.index_state(target), self.git(target, "rev-parse", "HEAD")))
        self.assertEqual((target / relative).read_bytes(), reviewed[relative][0])

    @unittest.skipUnless(hasattr(os, "mkfifo") and hasattr(os, "O_NONBLOCK"), "requires POSIX FIFO support")
    def test_lf_auto_refuses_fifo_replacement_without_blocking(self):
        target = self.targets["bijux-atlas"]
        path = target / "README.md"
        safety = self.sync["WORKFLOW_EXECUTION"].synchronization
        original_open = os.open
        original_fstat = os.fstat
        original_info = path.lstat()
        index, head = self.index_state(target), self.git(target, "rev-parse", "HEAD")
        reused_identity = False

        def replace_before_open(name, flags, *args, **kwargs):
            if Path(name) == path:
                self.assertTrue(flags & os.O_NONBLOCK)
                path.unlink()
                os.mkfifo(path)
            return original_open(name, flags, *args, **kwargs)

        def reuse_removed_file_identity(descriptor):
            nonlocal reused_identity
            observed = original_fstat(descriptor)
            if stat.S_ISFIFO(observed.st_mode):
                values = list(observed)
                values[1:3] = [original_info.st_ino, original_info.st_dev]
                observed = os.stat_result(values)
                reused_identity = True
            return observed

        with mock.patch.object(safety.os, "open", side_effect=replace_before_open), \
             mock.patch.object(safety.os, "fstat", side_effect=reuse_removed_file_identity):
            with self.assertRaisesRegex(ValueError, "raw tracked bytes changed"):
                safety.admit_raw_tracked_bytes(target)
        self.assertTrue(reused_identity)
        self.assertEqual((index, head), (self.index_state(target), self.git(target, "rev-parse", "HEAD")))

    def test_attribute_change_after_fleet_preflight_refuses_before_writer(self):
        target = self.targets["bijux-atlas"]
        (target / ".gitattributes").write_text("* text=auto eol=lf\n")
        self.git(target, "add", "--", ".gitattributes")
        self.git(target, "commit", "-qm", "test(std): declare LF checkout policy")
        safety = self.sync["WORKFLOW_EXECUTION"].synchronization
        admit = safety.admit_checkout
        calls = 0
        sentinel = self.root / "filter-invoked"
        self.git(target, "config", "filter.proof.clean", f"touch '{sentinel}'")
        before, index = self.tree(target), self.index_state(target)

        def change_after_preflight(root, repository, *, branch=None):
            nonlocal calls
            if repository == "bijux-atlas":
                calls += 1
                if calls == 2:
                    (target / ".git/info/attributes").write_text(".github/CODEOWNERS filter=proof\n")
            return admit(root, repository, branch=branch)

        with mock.patch.dict(os.environ, self.env), mock.patch.object(sys, "argv", [str(SCRIPT), "--repo", "bijux-atlas"]), \
             mock.patch.object(safety, "admit_checkout", side_effect=change_after_preflight):
            with self.assertRaisesRegex(ValueError, "transforming Git attribute"):
                self.sync["main"]()
        self.assertGreaterEqual(calls, 2)
        self.assertFalse(sentinel.exists())
        self.assertEqual((before, index), (self.tree(target), self.index_state(target)))

    def test_lf_auto_refuses_generated_crlf_before_any_target_write(self):
        target = self.targets["bijux-atlas"]
        (target / ".gitattributes").write_text("* text=auto eol=lf\n")
        self.git(target, "add", "--", ".gitattributes")
        self.git(target, "commit", "-qm", "test(std): declare LF checkout policy")
        source = self.source / ".github/CODEOWNERS"
        source.write_bytes(source.read_bytes().replace(b"\n", b"\r\n"))
        previous = os.environ.get("BIJUX_STD_REPO")
        os.environ["BIJUX_STD_REPO"] = str(self.source)
        try:
            for relative, body in self.sync["WORKFLOW_EXECUTION"].capture_sources(self.source).items():
                (self.source / relative).write_bytes(body)
        finally:
            if previous is None:
                os.environ.pop("BIJUX_STD_REPO", None)
            else:
                os.environ["BIJUX_STD_REPO"] = previous
        self.git(self.source, "add", "--", ".github")
        self.git(self.source, "commit", "-qm", "test(std): declare CRLF candidate")
        result = self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon")
        self.assertIn("generated bytes would be transformed", result.stderr)

    def test_staged_blob_checks_independently_reject_a_filter_after_attribute_admission(self):
        target = self.targets["bijux-atlas"]
        relative = ".github/generated.txt"
        (target / ".gitattributes").write_text(relative + " filter=bijux-proof\n")
        self.git(target, "add", "--", ".gitattributes")
        self.git(target, "commit", "-qm", "test(std): declare controlled Git attributes")
        self.git(target, "config", "filter.bijux-proof.clean", "printf 'unreviewed filter bytes\\n'")
        self.git(target, "config", "filter.bijux-proof.required", "true")
        expected = b"reviewed generated bytes\n"
        (target / relative).write_bytes(expected)
        head = self.git(target, "rev-parse", "HEAD")
        safety = self.sync["WORKFLOW_EXECUTION"].synchronization
        # Isolate the independent post-stage defense; Git performs the real filter.
        with mock.patch.object(safety, "admit_git_attributes"):
            with self.assertRaisesRegex(ValueError, "staged blob differs"):
                safety.commit_paths(target, {relative}, "chore(github): adopt reviewed governance",
                                    reviewed={relative: (expected, False)})
        self.assertEqual(self.git(target, "rev-parse", "HEAD"), head)
        self.assertEqual((target / relative).read_bytes(), expected)
        self.assertEqual(subprocess.check_output(["git", "-C", str(target), "show", ":" + relative]),
                         b"unreviewed filter bytes\n")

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

    def test_distinct_worktrees_cannot_alias_the_same_git_identity(self):
        atlas = self.targets["bijux-atlas"]
        linked = self.root / "linked-consumer"
        self.git(atlas, "config", "extensions.worktreeConfig", "true")
        self.git(atlas, "worktree", "add", "-qb", "feature/linked-consumer", str(linked), "HEAD")
        self.addCleanup(lambda: self.git(atlas, "worktree", "remove", str(linked)))
        self.git(atlas, "config", "--local", "--unset", "remote.origin.url")
        self.git(atlas, "config", "--worktree", "remote.origin.url", "https://github.com/bijux/bijux-atlas.git")
        self.git(linked, "config", "--worktree", "remote.origin.url", "https://github.com/bijux/bijux-canon.git")
        variable = self.sync["repository_checkout_variable"]("bijux-canon")
        before = self.state(linked)
        result = self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon",
                                          env=dict(self.env, **{variable: str(linked)}))
        self.assertIn("distinct physical checkout and Git identities", result.stderr)
        self.assertEqual(self.state(linked), before)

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
        modes = self.sync["WORKFLOW_EXECUTION"].verification.expected_file_modes(self.source, "bijux-atlas", expected)
        for relative, body in expected.items():
            if body is not None:
                committed = subprocess.check_output(["git", "-C", str(target), "show", "HEAD:" + relative])
                self.assertEqual(committed, body, relative)
                self.assertEqual(self.git(target, "ls-tree", "HEAD", "--", relative).split()[0],
                                 "100755" if modes[relative] else "100644", relative)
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

    def test_independent_exceptional_policy_authority_refuses_generic_fleet_writes(self):
        target = self.targets["bijux-canon"]
        path = target / ".github/standards/dependency-notification-source.json"
        path.write_text(json.dumps({"execution_policy_sha": "c" * 40}) + "\n")
        self.git(target, "add", "--", str(path))
        self.git(target, "commit", "-qm", "test(policy): retain independent execution authority")
        result = self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon", "--advance-std-sha")
        self.assertIn("independent exceptional policy authority", result.stderr)

    def test_checksum_membership_refuses_empty_omitted_duplicate_and_disabled_entries(self):
        target = self.targets["bijux-atlas"]
        result = self.synchronize("--repo", "bijux-atlas")
        self.assertEqual(result.returncode, 0, result.stderr)
        checksum = target / ".github/bijux-std-shared.sha256"
        original = checksum.read_text()
        rows = original.splitlines()
        for label, text in (("empty", ""), ("omitted", "\n".join(rows[1:]) + "\n"),
                            ("duplicate", original + rows[0] + "\n"),
                            ("disabled", original + "0" * 64 + "  .github/workflows/release-npm.yml\n")):
            with self.subTest(label=label):
                checksum.write_text(text)
                before = self.state(target)
                with self.assertRaises(ValueError):
                    self.sync["verify_shared_checksums"](target, "bijux-atlas")
                self.assertEqual(self.state(target), before)
        checksum.write_text(original)
        disabled = target / ".github/workflows/release-npm.yml"
        disabled.write_text("disabled workflow\n")
        before = self.state(target)
        with self.assertRaisesRegex(ValueError, "disabled managed destination"):
            self.sync["verify_shared_checksums"](target, "bijux-atlas")
        self.assertEqual(self.state(target), before)

    def test_checksum_structure_refuses_mode_and_link_changes_without_rebinding_content(self):
        target = self.targets["bijux-atlas"]
        result = self.synchronize("--repo", "bijux-atlas")
        self.assertEqual(result.returncode, 0, result.stderr)
        managed = target / ".github/scripts/check_workflow_projection.py"
        original_mode = managed.stat().st_mode
        managed.chmod(0o644 if original_mode & 0o111 else 0o755)
        before = self.state(target)
        with self.assertRaisesRegex(ValueError, "executable mode"):
            self.sync["verify_shared_checksums"](target, "bijux-atlas")
        self.assertEqual(self.state(target), before)
        managed.chmod(original_mode)
        body = managed.read_bytes()
        outside = self.root / "outside-same-bytes.py"
        outside.write_bytes(body)
        managed.unlink()
        managed.symlink_to(outside)
        before = self.state(target)
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.sync["verify_shared_checksums"](target, "bijux-atlas")
        self.assertEqual(self.state(target), before)

    def test_missing_canonical_input_refuses_entire_fleet_without_repair(self):
        (self.source / ".github/CODEOWNERS").unlink()
        self.git(self.source, "add", "--", ".github/CODEOWNERS")
        self.git(self.source, "commit", "-qm", "test(source): exercise missing canonical dependency")
        self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon")

    def test_disabled_git_mode_tracking_refuses_entire_fleet(self):
        target = self.targets["bijux-canon"]
        self.git(target, "config", "core.filemode", "false")
        result = self.refuse_without_writes("--repo", "bijux-atlas", "--repo", "bijux-canon")
        self.assertIn("must track executable modes", result.stderr)

    def test_programmatic_mutation_callers_share_checkout_branch_and_dirty_work_admission(self):
        target = self.targets["bijux-atlas"]
        module_globals = self.sync["copy_shared_files"].__globals__
        manifest = self.sync["load_manifest"]()
        callers = [lambda: self.sync["copy_shared_files"]("bijux-atlas"),
                   lambda: self.sync["sync_repo_files"]("bijux-atlas", manifest)]
        with mock.patch.dict(module_globals, {"resolve_repository_checkout": lambda name: target}):
            self.git(target, "checkout", "-qb", "feature/consumer-domain")
            for caller in callers:
                before = self.state(target)
                with self.assertRaisesRegex(ValueError, "target branch must be main"):
                    caller()
                self.assertEqual(self.state(target), before)
            self.git(target, "checkout", "-q", "main")
            (target / ".github/consumer-owned.txt").write_text("preserve untracked programmatic input\n")
            for caller in callers:
                before = self.state(target)
                with self.assertRaisesRegex(ValueError, "preserve staged, unstaged and untracked"):
                    caller()
                self.assertEqual(self.state(target), before)
