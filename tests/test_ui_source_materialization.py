"""The shared UI materializer admits pinned main history and preserves existing sources."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "shared/bijux-checks/scripts/materialize-ui-source.sh"


class UISourceMaterializationTests(unittest.TestCase):
    def setUp(self):
        artifacts = ROOT / "artifacts/tests/ui-source-materialization"
        artifacts.mkdir(parents=True, exist_ok=True)
        self.sandbox = tempfile.TemporaryDirectory(dir=artifacts)
        self.addCleanup(self.sandbox.cleanup)
        self.base = Path(self.sandbox.name).resolve()
        self.upstream = self.base / "upstream"
        self.upstream.mkdir()
        self.git(self.upstream, "init", "-q", "-b", "main")
        self.git(self.upstream, "config", "user.name", "Test")
        self.git(self.upstream, "config", "user.email", "test@example.invalid")
        (self.upstream / "README").write_text("accepted UI source\n")
        self.git(self.upstream, "add", "README")
        self.git(self.upstream, "commit", "-qm", "accepted source")
        self.sha = self.git(self.upstream, "rev-parse", "HEAD").stdout.strip()
        self.repo = self.base / "consumer"
        self.repo.mkdir()
        self.git(self.repo, "init", "-q")
        (self.repo / ".github/standards").mkdir(parents=True)
        (self.repo / ".github/standards/bijux-ui.sha").write_text(self.sha + "\n")
        self.git(self.repo, "add", ".github/standards/bijux-ui.sha")
        self.target = self.repo / "artifacts/accepted-ui" / self.sha
        transport = self.base / "bin"
        transport.mkdir()
        wrapper = transport / "git"
        wrapper.write_text('#!/bin/bash\nfor arg in "$@"; do if [[ "$arg" == fetch ]]; then exec "' + shutil.which("git") + '" -c "url.' + str(self.upstream) + '.insteadOf=https://github.com/bijux/bijux-ui.git" "$@"; fi; done\nexec "' + shutil.which("git") + '" "$@"\n')
        wrapper.chmod(0o755)
        self.env = dict(os.environ, PATH=str(transport) + os.pathsep + os.environ["PATH"], BIJUX_UI_ROOT=str(self.target), BIJUX_UI_REF=self.sha)

    @staticmethod
    def git(path, *args):
        return subprocess.run(["git", "-C", str(path), *args], check=True, text=True, capture_output=True)

    def run_script(self):
        return subprocess.run(["bash", str(SCRIPT)], cwd=self.repo, env=self.env, text=True, capture_output=True)

    def test_materializes_and_reuses_exact_accepted_checkout(self):
        # The fixture transport rewrites fetch but leaves the configured origin official.
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git(self.target, "rev-parse", "HEAD").stdout.strip(), self.sha)
        self.assertEqual(self.run_script().returncode, 0)

    def test_reuse_preserves_exact_fetch_evidence_when_main_advances(self):
        self.assertEqual(self.run_script().returncode, 0)
        self.git(self.target, "fetch", "--quiet", str(self.upstream), self.sha)
        fetch_head = (self.target / ".git/FETCH_HEAD").read_bytes()
        (self.upstream / "later.txt").write_text("new accepted UI revision\n")
        self.git(self.upstream, "add", "later.txt")
        self.git(self.upstream, "commit", "-qm", "later accepted source")
        later = self.git(self.upstream, "rev-parse", "HEAD").stdout.strip()
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git(self.target, "rev-parse", "refs/remotes/origin/main").stdout.strip(), later)
        self.assertEqual((self.target / ".git/FETCH_HEAD").read_bytes(), fetch_head)
        self.assertEqual(self.git(self.target, "rev-parse", "FETCH_HEAD^{commit}").stdout.strip(), self.sha)

    def test_rejects_pin_mismatch_before_writes(self):
        self.env["BIJUX_UI_REF"] = "0" * 40
        self.assertNotEqual(self.run_script().returncode, 0)
        self.assertFalse(self.target.exists())

    def test_rejects_modified_existing_checkout_without_overwriting(self):
        self.assertEqual(self.run_script().returncode, 0)
        (self.target / "README").write_text("preserve local work\n")
        self.assertNotEqual(self.run_script().returncode, 0)
        self.assertEqual((self.target / "README").read_text(), "preserve local work\n")

    def test_rejects_unaccepted_pin_and_removes_owned_incomplete_checkout(self):
        absent = "0" * 40
        (self.repo / ".github/standards/bijux-ui.sha").write_text(absent + "\n")
        self.env.update(BIJUX_UI_REF=absent, BIJUX_UI_ROOT=str(self.target.parent / absent))
        self.assertNotEqual(self.run_script().returncode, 0)
        self.assertFalse(Path(self.env["BIJUX_UI_ROOT"]).exists())
