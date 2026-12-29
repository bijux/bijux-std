"""Verify paired documentation authority through real Git and unchanged local checks."""
from __future__ import annotations

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ROOT / "shared/bijux-checks"
GUARD = CHECKS / "scripts/verify-documentation-components.sh"
NAMES = ("bijux-ci", "bijux-docs", "bijux-makes", "bijux-checks", "bijux-gh", "bijux-makes-py", "bijux-makes-rs", "bijux-makes-node")


class DocumentationCompositionContractTests(unittest.TestCase):
    def compose(self, retained, canonical):
        artifacts = ROOT / "artifacts/tests/documentation-components"
        artifacts.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="composition-contract-", dir=artifacts) as directory:
            root = Path(directory)
            for name, body in (("retained", retained), ("canonical", canonical)):
                (root / name).write_bytes(body)
            source = GUARD.read_text().split('python3 - "${old_guard}"', 1)[1].split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
            result = subprocess.run([sys.executable, "-", str(root / "retained"), str(root / "canonical"), str(root / "composed")], input=source, text=True, capture_output=True)
            return result, (root / "composed").read_bytes() if (root / "composed").exists() else None

    def test_unknown_retained_version_refuses_without_output(self):
        canonical = (ROOT / "shared/bijux-docs/tooling/scripts/verify_bijux_docs_source_of_truth.sh").read_bytes()
        result, output = self.compose(canonical + b"# unknown contract\n", canonical)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unsupported retained", result.stderr)
        self.assertIsNone(output)

    def test_ambiguous_canonical_boundary_refuses_without_output(self):
        canonical = (ROOT / "shared/bijux-docs/tooling/scripts/verify_bijux_docs_source_of_truth.sh").read_bytes()
        ambiguous = canonical + b'std_root="${BIJUX_STD_ROOT}"\n'
        result, output = self.compose(ambiguous, ambiguous)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("boundaries are ambiguous", result.stderr)
        self.assertIsNone(output)


class DocumentationComponentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        artifacts = ROOT / "artifacts/tests/documentation-components"
        artifacts.mkdir(parents=True, exist_ok=True)
        cls.sandbox = tempfile.TemporaryDirectory(prefix="accepted-sources-", dir=artifacts)
        cls.base = Path(cls.sandbox.name)
        cls.source = cls.base / "source"
        cls.source.mkdir()
        cls.git(cls.source, "init", "-q")
        cls.git(cls.source, "config", "user.email", "bijux@example.invalid")
        cls.git(cls.source, "config", "user.name", "Bijux tests")
        for path in (".github", "shared"):
            shutil.copytree(ROOT / path, cls.source / path, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        cls.manifest(cls.source / "shared")
        cls.git(cls.source, "add", ".github", "shared")
        cls.git(cls.source, "commit", "-qm", "test(std): define accepted documentation source")
        cls.docs_sha = cls.git(cls.source, "rev-parse", "HEAD").stdout.strip()
        cls.seed = cls.base / "seed"
        cls.seed.mkdir()
        shutil.copytree(cls.source / ".github", cls.seed / ".github")
        (cls.seed / ".bijux/shared").mkdir(parents=True)
        for name in NAMES:
            shutil.copytree(cls.source / "shared" / name, cls.seed / ".bijux/shared" / name)
        (cls.source / "shared/bijux-gh/README.md").write_text("# Reviewed common component fixture\n")
        cls.manifest(cls.source / "shared")
        cls.git(cls.source, "add", "shared")
        cls.git(cls.source, "commit", "-qm", "test(std): define independently accepted common source")
        cls.std_sha = cls.git(cls.source, "rev-parse", "HEAD").stdout.strip()
        for name in NAMES:
            if name != "bijux-docs":
                shutil.rmtree(cls.seed / ".bijux/shared" / name)
                shutil.copytree(cls.source / "shared" / name, cls.seed / ".bijux/shared" / name)
        cls.manifest(cls.seed / ".bijux/shared")
        cls.git(cls.seed, "init", "-q")
        cls.git(cls.seed, "config", "user.email", "bijux@example.invalid")
        cls.git(cls.seed, "config", "user.name", "Bijux tests")
        for name, sha in (("bijux-std", cls.std_sha), ("bijux-docs", cls.docs_sha)):
            (cls.seed / f".github/standards/{name}.sha").write_text(sha + "\n")
        (cls.seed / "docs").mkdir()
        (cls.seed / "docs/index.md").write_text("# Bijux documentation fixture\n")
        (cls.seed / "mkdocs.yml").write_text("INHERIT: mkdocs.shared.yml\nsite_name: Bijux\nsite_url: https://bijux.io/bijux-core/\nextra:\n  bijux:\n    active_repo: bijux-core\n")
        (cls.seed / "mkdocs.shared.yml").write_text("theme:\n  name: material\nextra:\n  bijux:\n    active_repo: bijux-core\n")
        cls.commit(cls.seed)
        transport = cls.base / "transport"
        transport.mkdir()
        real_git = shutil.which("git")
        redirect = shlex.quote(f'url.{cls.source}.insteadOf=https://github.com/bijux/bijux-std.git')
        (transport / "git").write_text(
            '#!/bin/bash\nset -eu\nfetch=0\nshow=0\ndocs_object=0\n'
            'for arg in "$@"; do\n'
            '  case "$arg" in fetch) fetch=1;; show) show=1;; esac\n'
            '  case "$arg" in *:*) case "$arg" in *shared/bijux-docs*) docs_object=1;; esac;; esac\n'
            'done\n'
            'marker="${COMPONENT_MUTATION_MARKER:-}"\n'
            'if [ -n "$marker" ] && [ ! -e "$marker" ] && [ "$show" = 1 ] && [ "$docs_object" = 1 ]; then\n'
            '  printf %s "observed retained projection source read" > "$marker"\n'
            '  : "${COMPONENT_CONSUMER?}"\n'
            '  case "$COMPONENT_MUTATION_MODE" in\n'
            '    pin) printf "%040d\\n" 0 > "$COMPONENT_CONSUMER/.github/standards/bijux-std.sha";;\n'
            '    source) printf "\\nchanged during local controls\\n" >> "$COMPONENT_DOCS_SOURCE/shared/bijux-docs/README.md";;\n'
            '  esac\n'
            'fi\n'
            f'if [ "$fetch" = 1 ] && [ -n "${{COMPONENT_UI_SOURCE:-}}" ]; then exec {shlex.quote(real_git)} -c {redirect} -c "url.${{COMPONENT_UI_SOURCE}}.insteadOf=https://github.com/bijux/bijux-ui.git" "$@"; fi\n'
            f'if [ "$fetch" = 1 ]; then exec {shlex.quote(real_git)} -c {redirect} "$@"; fi\n'
            f'exec {shlex.quote(real_git)} "$@"\n'
        )
        (transport / "git").chmod(0o755)
        cls.env = dict(os.environ, PATH=str(transport) + os.pathsep + os.environ["PATH"], PYTHONDONTWRITEBYTECODE="1")
        for name in tuple(cls.env):
            if name.startswith("BIJUX_STD_"):
                del cls.env[name]
        cls.docs_source = cls.base / "accepted-docs"
        cls.git(cls.docs_source.parent, "clone", "-q", str(cls.source), str(cls.docs_source))
        cls.git(cls.docs_source, "remote", "set-url", "origin", "https://github.com/bijux/bijux-std.git")
        cls.git(cls.docs_source, "checkout", "-q", "--detach", cls.docs_sha)
        env = dict(cls.env, BIJUX_STD_ROOT=str(cls.docs_source), BIJUX_STD_REF=cls.docs_sha)
        scripts = cls.seed / ".bijux/shared/bijux-docs/tooling/scripts"
        for name in ("project_bijux_docs.py", "sync_mkdocs_hub.py"):
            result = subprocess.run(["bash", "-c", 'set -e; source "$1/docs_source_authority.sh"; verify_docs_authority "$2" "$3"; "$4" "$1/$5" "$2" "$3"', "fixture", str(scripts), str(cls.seed), str(scripts.parents[1]), sys.executable, name], env=env, capture_output=True, text=True)
            if result.returncode:
                raise AssertionError(result.stdout + result.stderr)
        cls.commit(cls.seed)

    @classmethod
    def tearDownClass(cls):
        cls.sandbox.cleanup()

    @staticmethod
    def git(root, *args):
        return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True)

    @classmethod
    def commit(cls, root):
        cls.git(root, "add", ".github", ".bijux", "docs", "mkdocs.yml", "mkdocs.shared.yml")
        cls.git(root, "commit", "-qm", "test(docs): retain accepted component fixture")

    @staticmethod
    def manifest(shared):
        rows = []
        config = shared / "bijux-checks/bijux-std-checks.yml"
        directories = subprocess.check_output(
            [str(CHECKS / "scripts/resolve-shared-directories.sh"), "--all", str(config)], text=True
        ).splitlines()
        for relative in directories:
            name = relative.removeprefix("shared/")
            if (shared / name).is_dir():
                digest = subprocess.check_output([str(CHECKS / "scripts/directory-tree-sha256.sh"), str(shared / name)], text=True).strip()
                rows.append(f"{digest} shared/{name}\n")
        (shared / "shared-dir-sha256.txt").write_text("".join(rows))

    def setUp(self):
        self.consumer = self.base / self._testMethodName
        shutil.copytree(self.seed, self.consumer)

    def run_guard(self, **values):
        result = subprocess.run(["bash", str(GUARD)], cwd=self.consumer, env=dict(self.env, **values), capture_output=True, text=True)
        return result

    def run_source_guard(self, **values):
        script = self.consumer / '.bijux/shared/bijux-docs/tooling/scripts/verify_bijux_docs_source_of_truth.sh'
        env = dict(self.env, BIJUX_STD_ROOT=str(self.docs_source), BIJUX_STD_REF=self.docs_sha)
        env.update(values)
        return subprocess.run(['bash', str(script)], cwd=self.consumer, env=env, capture_output=True, text=True)

    def test_declared_ui_requires_the_exact_checkout_and_reference(self):
        pin = self.consumer / '.github/standards/bijux-ui.sha'
        pin.write_text('a' * 40 + '\n')
        self.git(self.consumer, 'add', str(pin.relative_to(self.consumer)))
        result = self.run_guard(BIJUX_UI_ROOT=str(self.base / 'absent'), BIJUX_UI_REF='b' * 40)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('exact declared checkout and reference', result.stderr)

    def test_ui_projection_can_verify_without_vendoring_std_docs(self):
        ui = self.base / (self._testMethodName + '-ui')
        (ui / 'v1/tooling').mkdir(parents=True)
        (ui / 'v1/shared/bijux-docs/tooling/quality').mkdir(parents=True)
        (ui / 'v1/tooling/sync_docs.sh').write_text('#!/bin/bash\n[[ "$1" == --check ]]\n')
        (ui / 'v1/shared/bijux-docs/tooling/quality/validate_source_layout.py').write_text('pass\n')
        (ui / 'v1/shared/bijux-docs/tooling/scripts').mkdir(parents=True)
        (ui / 'v1/shared/bijux-docs/tooling/scripts/verify_bijux_docs_site.sh').write_text(
            '#!/bin/bash\n[[ "$DOCS_SITE_DIR" == artifacts/docs/site ]] && touch artifacts/site-checked\n')
        self.git(ui, 'init', '-q', '-b', 'main')
        self.git(ui, 'config', 'user.email', 'bijux@example.invalid')
        self.git(ui, 'config', 'user.name', 'Bijux tests')
        self.git(ui, 'remote', 'add', 'origin', 'https://github.com/bijux/bijux-ui.git')
        self.git(ui, 'add', 'v1')
        self.git(ui, 'commit', '-qm', 'test(ui): define source check contract')
        sha = self.git(ui, 'rev-parse', 'HEAD').stdout.strip()
        (self.consumer / '.github/standards/bijux-ui.sha').write_text(sha + '\n')
        shutil.rmtree(self.consumer / '.bijux/shared/bijux-docs')
        self.manifest(self.consumer / '.bijux/shared')
        self.git(self.consumer, 'add', '.github/standards/bijux-ui.sha', '.bijux/shared')
        result = self.run_guard(BIJUX_UI_ROOT=str(ui), BIJUX_UI_REF=sha,
                                BIJUX_STD_ROOT=str(self.docs_source), BIJUX_STD_REF=self.docs_sha,
                                DOCS_SITE_DIR='artifacts/docs/site', COMPONENT_UI_SOURCE=str(ui))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.consumer / '.bijux/shared/bijux-docs').exists())
        self.assertTrue((self.consumer / 'artifacts/site-checked').is_file())
        self.assertIn('projection and standard components passed', result.stdout)

        self.git(ui, 'checkout', '-qb', 'unpublished')
        script = ui / 'v1/tooling/sync_docs.sh'
        script.write_text(script.read_text() + 'touch artifacts/unpublished-ran\n')
        self.git(ui, 'add', 'v1/tooling/sync_docs.sh')
        self.git(ui, 'commit', '-qm', 'test(ui): define unaccepted source')
        unaccepted = self.git(ui, 'rev-parse', 'HEAD').stdout.strip()
        (self.consumer / '.github/standards/bijux-ui.sha').write_text(unaccepted + '\n')
        self.git(self.consumer, 'add', '.github/standards/bijux-ui.sha')
        refused = self.run_guard(BIJUX_UI_ROOT=str(ui), BIJUX_UI_REF=unaccepted,
                                 BIJUX_STD_ROOT=str(self.docs_source), BIJUX_STD_REF=self.docs_sha,
                                 COMPONENT_UI_SOURCE=str(ui))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('UI source must be in accepted main history', refused.stderr)
        self.assertFalse((self.consumer / 'artifacts/unpublished-ran').exists())

    def test_transport_preserves_git_arguments_and_failure_status(self):
        repo = self.base / 'repository with spaces'
        repo.mkdir()
        self.git(repo, 'init', '-q')
        wrapper = self.base / 'transport/git'
        actual = subprocess.run([str(wrapper), '-C', str(repo), 'rev-parse', '--show-toplevel'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(actual.returncode, 0, actual.stderr)
        self.assertEqual(actual.stdout.strip(), str(repo))
        missing = subprocess.run([str(wrapper), '-C', str(repo), 'rev-parse', '--verify', '--quiet',
                                  'refs/heads/absent'], env=self.env, capture_output=True)
        self.assertEqual(missing.returncode, 1, missing.stderr)

    def test_source_entry_accepts_split_sources_without_changing_provenance(self):
        projection = self.consumer / '.bijux/docs-projection.json'
        before = projection.read_bytes()
        result = self.run_source_guard(BIJUX_STD_CAPABILITIES='docs',
                                       BIJUX_STD_CONFIG=str(self.consumer / 'absent-config.yml'),
                                       BIJUX_STD_STRICT_REMOTE='0', BIJUX_STD_REQUIRE_REMOTE_MATCH='0')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('passed against both exact accepted component sources', result.stdout)
        for name in NAMES:
            self.assertIn(f'.bijux/shared/{name} matches expected manifest', result.stdout)
        self.assertEqual(projection.read_bytes(), before)

    def install_gitlab_component(self):
        shutil.copytree(self.source / "shared/bijux-gitlab", self.consumer / ".bijux/shared/bijux-gitlab")
        self.manifest(self.consumer / ".bijux/shared")
        self.commit(self.consumer)

    def test_installed_gitlab_component_is_verified_through_both_entries(self):
        self.install_gitlab_component()
        for run in (self.run_guard, self.run_source_guard):
            with self.subTest(entry=run.__name__):
                result = run()
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('.bijux/shared/bijux-gitlab matches expected manifest', result.stdout)

    def test_rehashed_gitlab_component_cannot_bypass_either_source_entry(self):
        self.install_gitlab_component()
        (self.consumer / '.bijux/shared/bijux-gitlab/CONTRACT.md').write_text('unaccepted native CI source\n')
        self.manifest(self.consumer / '.bijux/shared')
        self.commit(self.consumer)
        for run in (self.run_guard, self.run_source_guard):
            with self.subTest(entry=run.__name__):
                result = run()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn('local manifest drift', result.stdout + result.stderr)

    def test_node_component_is_verified_through_both_entries(self):
        (self.consumer / '.bijux/shared/bijux-makes-node/workspace.mk').write_text('unaccepted Node tooling\n')
        self.manifest(self.consumer / '.bijux/shared')
        self.commit(self.consumer)
        for run in (self.run_guard, self.run_source_guard):
            with self.subTest(entry=run.__name__):
                result = run(BIJUX_STD_CAPABILITIES='docs', BIJUX_STD_REQUIRE_REMOTE_MATCH='0')
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn('local manifest drift', result.stdout + result.stderr)

    def test_source_entry_preserves_single_source_with_or_without_documentation_pin(self):
        relative = 'shared/bijux-gh/README.md'
        (self.consumer / '.bijux' / relative).write_bytes((self.docs_source / relative).read_bytes())
        (self.consumer / '.github/standards/bijux-std.sha').write_text(self.docs_sha + '\n')
        self.manifest(self.consumer / '.bijux/shared')
        self.commit(self.consumer)
        for separate_pin in (True, False):
            with self.subTest(documentation_pin=separate_pin):
                if not separate_pin:
                    (self.consumer / '.github/standards/bijux-docs.sha').unlink()
                result = self.run_source_guard()
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_source_entry_preserves_explicit_local_verification(self):
        scripts = self.consumer / '.bijux/shared/bijux-docs/tooling/scripts'
        env = dict(self.env, BIJUX_STD_LOCAL_VERIFY='1', BIJUX_DOCS_SOURCE_MODE='local-verification')
        subprocess.run([sys.executable, str(scripts / 'project_bijux_docs.py'), str(self.consumer),
                        str(scripts.parents[1])], env=env, check=True, capture_output=True, text=True)
        (self.consumer / '.github/standards/bijux-std.sha').unlink()
        result = self.run_source_guard(BIJUX_STD_LOCAL_VERIFY='1')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('local candidate source-of-truth checks passed', result.stdout)
        self.assertIn('accepted rollout was not verified', result.stdout)

    def test_source_entry_propagates_site_failure(self):
        result = self.run_source_guard(DOCS_SITE_DIR=str(self.consumer / 'artifacts/missing-site'),
                                       SITE_URL='https://bijux.io/bijux-core/')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('public bundle: selected directory is missing', result.stdout + result.stderr)

    def refuse(self, needle, **values):
        result = self.run_guard(**values)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(needle, result.stdout + result.stderr)
        self.assertNotIn("passed against both exact accepted component sources", result.stdout)

    def test_actual_accepted_split_preserves_projection_provenance(self):
        marker = self.consumer / ".bijux/docs-projection.json"
        before = marker.read_bytes()
        result = self.run_guard()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(before, marker.read_bytes())
        self.assertIn("passed against both exact accepted component sources", result.stdout)

    def test_prior_documentation_guard_is_admitted_from_its_own_source(self):
        relative = "shared/bijux-docs/tooling/scripts/verify_bijux_docs_source_of_truth.sh"
        self.git(self.source, "checkout", "-q", "--detach", self.docs_sha)
        try:
            guard = self.source / relative
            body = guard.read_bytes()
            start = body.index(b"# A declared documentation component")
            end = body.index(b"fi\n\n", start) + len(b"fi\n\n")
            guard.write_bytes(body[:start] + body[end:])
            self.manifest(self.source / "shared")
            self.git(self.source, "add", "shared")
            self.git(self.source, "commit", "-qm", "test(docs): retain accepted prior guard")
            legacy_sha = self.git(self.source, "rev-parse", "HEAD").stdout.strip()
            self.git(self.source, "branch", "accepted-prior-guard", legacy_sha)
        finally:
            self.git(self.source, "checkout", "-q", "--detach", self.std_sha)

        legacy_source = self.base / "accepted-prior-documentation"
        self.git(self.base, "clone", "-q", str(self.source), str(legacy_source))
        self.git(legacy_source, "remote", "set-url", "origin", "https://github.com/bijux/bijux-std.git")
        self.git(legacy_source, "checkout", "-q", "--detach", legacy_sha)
        shared = self.consumer / ".bijux/shared"
        shutil.rmtree(shared / "bijux-docs")
        shutil.copytree(legacy_source / "shared/bijux-docs", shared / "bijux-docs")
        (self.consumer / ".github/standards/bijux-docs.sha").write_text(legacy_sha + "\n")
        self.manifest(shared)
        self.commit(self.consumer)
        scripts = shared / "bijux-docs/tooling/scripts"
        env = dict(self.env, BIJUX_STD_ROOT=str(legacy_source), BIJUX_STD_REF=legacy_sha)
        for name in ("project_bijux_docs.py", "sync_mkdocs_hub.py"):
            result = subprocess.run(
                ["bash", "-c", 'set -e; source "$1/docs_source_authority.sh"; verify_docs_authority "$2" "$3"; "$4" "$1/$5" "$2" "$3"',
                 "fixture", str(scripts), str(self.consumer), str(scripts.parents[1]), sys.executable, name],
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.commit(self.consumer)
        projection = self.consumer / ".bijux/docs-projection.json"
        before = projection.read_bytes()

        result = self.run_guard()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("passed against both exact accepted component sources", result.stdout)
        self.assertEqual(projection.read_bytes(), before)

    def test_python_only_installed_profile_is_complete(self):
        shutil.rmtree(self.consumer / ".bijux/shared/bijux-makes-rs")
        self.manifest(self.consumer / ".bijux/shared")
        self.commit(self.consumer)
        result = self.run_guard()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_rust_only_installed_profile_is_complete(self):
        shutil.rmtree(self.consumer / ".bijux/shared/bijux-makes-py")
        self.manifest(self.consumer / ".bijux/shared")
        self.commit(self.consumer)
        result = self.run_guard()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_laundered_common_hash_refuses(self):
        (self.consumer / ".bijux/shared/bijux-gh/README.md").write_text("forged common source\n")
        self.manifest(self.consumer / ".bijux/shared")
        self.commit(self.consumer)
        self.refuse("local manifest drift")

    def test_laundered_documentation_hash_refuses(self):
        (self.consumer / ".bijux/shared/bijux-docs/README.md").write_text("forged docs source\n")
        self.manifest(self.consumer / ".bijux/shared")
        self.commit(self.consumer)
        self.refuse("local manifest drift")

    def test_missing_manifest_row_refuses(self):
        manifest = self.consumer / ".bijux/shared/shared-dir-sha256.txt"
        manifest.write_text("\n".join(manifest.read_text().splitlines()[1:]) + "\n")
        self.refuse("complete installed capability closure")

    def test_duplicate_manifest_row_refuses(self):
        manifest = self.consumer / ".bijux/shared/shared-dir-sha256.txt"
        manifest.write_text(manifest.read_text() + manifest.read_text().splitlines()[0] + "\n")
        self.refuse("duplicate rows")

    def test_manifest_symlink_refuses(self):
        manifest = self.consumer / ".bijux/shared/shared-dir-sha256.txt"
        manifest.rename(manifest.with_suffix(".copy"))
        manifest.symlink_to(manifest.with_suffix(".copy").name)
        self.refuse("regular unaliased file")

    def test_installed_hardlink_refuses(self):
        readme = self.consumer / ".bijux/shared/bijux-gh/README.md"
        os.link(readme, self.consumer / "linked-readme")
        self.refuse("aliases or special files")

    def test_local_source_bypass_refuses(self):
        self.refuse("forbid local-source bypass", BIJUX_STD_ALLOW_LOCAL_SOURCE="1")

    def test_conflicting_documentation_ref_refuses(self):
        self.refuse("differs from the declared docs pin", BIJUX_STD_REF=self.std_sha)

    def test_site_failure_propagates(self):
        self.refuse("public bundle: selected directory is missing", DOCS_SITE_DIR=str(self.consumer / "artifacts/missing-site"),
                    SITE_URL="https://bijux.io/bijux-core/")

    def test_pin_mutation_during_local_controls_refuses(self):
        marker = self.consumer / "artifacts/mutation-observed"
        marker.parent.mkdir(exist_ok=True)
        self.refuse("pins changed", COMPONENT_MUTATION_MARKER=str(marker), COMPONENT_MUTATION_MODE="pin", COMPONENT_CONSUMER=str(self.consumer))
        self.assertTrue(marker.exists())

    def test_source_mutation_during_local_controls_refuses(self):
        source = self.consumer / "artifacts/documentation-components/documentation" / self.docs_sha
        (self.consumer / "artifacts").mkdir(exist_ok=True)
        marker = self.consumer / "artifacts/mutation-observed"
        self.refuse("modified or untracked inputs", COMPONENT_MUTATION_MARKER=str(marker), COMPONENT_MUTATION_MODE="source",
                    COMPONENT_CONSUMER=str(self.consumer), COMPONENT_DOCS_SOURCE=str(source))
        self.assertTrue(marker.exists())


if __name__ == "__main__":
    unittest.main()
