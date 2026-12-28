import os
import re
import shlex
import shutil
import subprocess
import sys

from .fixtures import ConsumerFixture, ROOT


class BootstrapTests(ConsumerFixture):
    def block(self):
        document = (ROOT / 'shared/bijux-checks/consumer/README.md').read_text()
        blocks = re.findall(r"<<'PY_BOOTSTRAP'\n(.*?)\nPY_BOOTSTRAP", document, re.S)
        self.assertEqual(len(blocks), 1)
        return blocks[0]

    def test_actual_documented_bootstrap_cannot_redirect_git_into_another_repository(self):
        other = self.base / 'other-consumer'; other.mkdir()
        subprocess.run(['git', 'init', '--quiet', str(other)], check=True)
        before = (other / '.git/config').read_bytes()
        tools = self.base / 'tools'; tools.mkdir()
        real_git = shutil.which('git')
        wrapper = tools / 'git'
        wrapper.write_text('#!/bin/sh\ncase "$*" in *fetch*) exit 86;; esac\nexec ' + shlex.quote(real_git) + ' "$@"\n')
        wrapper.chmod(0o755)
        environment = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ['PATH'],
                           GIT_DIR=str(other / '.git'), GIT_WORK_TREE=str(other),
                           GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='core.worktree', GIT_CONFIG_VALUE_0=str(other))
        result = subprocess.run([sys.executable, '-B', '-', self.revision], input=self.block(), cwd=self.root,
                                env=environment, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Exact public bootstrap failed', result.stderr)
        self.assertEqual((other / '.git/config').read_bytes(), before)
        self.assertFalse((other / '.git/FETCH_HEAD').exists())
        self.assertFalse((self.root / 'artifacts/bijux-std/sources' / self.revision).exists())

    def test_actual_documented_bootstrap_refuses_aliases_before_mutation(self):
        outside = self.base / 'outside'; outside.mkdir()
        (self.root / 'artifacts').symlink_to(outside, target_is_directory=True)
        result = subprocess.run([sys.executable, '-B', '-', self.revision], input=self.block(), cwd=self.root,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('aliased', result.stderr)
        self.assertEqual(list(outside.iterdir()), [])

    def test_whole_documented_shell_recipe_stops_before_unverified_cli_execution(self):
        document = (ROOT / 'shared/bijux-checks/consumer/README.md').read_text()
        fragment = re.findall(r'```sh\n(.*?)\n```', document, re.S)[0]
        for revision in (self.revision, 'main'):
            with self.subTest(revision=revision):
                cache = self.root / 'artifacts/bijux-std/sources' / revision
                fake = cache / 'shared/bijux-checks/bijux-std.py'; fake.parent.mkdir(parents=True)
                marker = self.base / ('unverified-' + revision)
                fake.write_text('from pathlib import Path\nPath(' + repr(str(marker)) + ').write_text("executed")\n')
                recipe = fragment.replace('FULL_REVIEWED_LOWERCASE_STD_COMMIT_SHA', revision)
                result = subprocess.run(['/bin/sh', '-c', recipe], cwd=self.root, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(marker.exists())
