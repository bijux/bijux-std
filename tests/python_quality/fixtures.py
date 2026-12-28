import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / 'shared/bijux-makes-py/ci'
DOCUMENTED = '''+------------+-------+------+------+--------+
| Name       | Total | Miss | Cover | Cover% |
+------------+-------+------+------+--------+
| module.py  | 1     | 0    | 1     | 100%   |
+------------+-------+------+------+--------+
| TOTAL      | 1     | 0    | 1     | 100%   |
'''


class QualityFixture(unittest.TestCase):
    def setUp(self):
        owner = ROOT / 'artifacts/tests/python-quality'
        owner.mkdir(parents=True, exist_ok=True)
        directory = tempfile.TemporaryDirectory(dir=owner)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / 'artifacts/quality'
        self.marker = self.output / '_passed'
        self.modes = {}
        self.make = shutil.which('gmake') or shutil.which('make')
        self.tool = self.root / 'tool.py'
        self.tool.write_text('''import json,sys,time
from pathlib import Path
root=Path(__file__).resolve().parent
kind=sys.argv[1]
mode=json.loads((root/'modes.json').read_text()).get(kind,{})
if '--version' in sys.argv:
 print(kind+' controlled tool');raise SystemExit(0)
with (root/'invocations.jsonl').open('a') as stream:stream.write(json.dumps({'tool':kind,'mode':mode})+'\\n')
if mode.get('interrupt'):
 print(mode.get('stdout',''),end='',flush=True)
 print(mode.get('stderr',''),file=sys.stderr,end='',flush=True)
 (root/'ready').write_text(kind)
 time.sleep(20)
print(mode.get('stdout', %r if kind=='interrogate' else ''),end='')
print(mode.get('stderr',''),file=sys.stderr,end='')
raise SystemExit(mode.get('exit',0))
''' % DOCUMENTED)
        self.makefile = self.root / 'Makefile'
        self.makefile.write_text(
            f'SHELL := /bin/bash\nPROJECT_DIR := {self.root}\nPROJECT_SLUG := controlled-python-fixture\n'
            f'PROJECT_ARTIFACTS_DIR := {self.root}/artifacts\nQUALITY_MYPY_CONFIG := {self.root}/mypy.ini\n'
            f'PYTHON := {sys.executable}\nVENV_PYTHON := {sys.executable}\n'
            f'SELF_MAKE := {self.make} --no-print-directory -f {self.makefile}\n'
            + ''.join(f'{name.upper()} := {sys.executable} -B {self.tool} {name}\n'
                      for name in ('vulture', 'deptry', 'mypy', 'interrogate'))
            + f'include {TOOLS}/quality.mk\n.PHONY: failed-hook\nfailed-hook:\n\t@echo hook diagnostic; exit 19\n')
        (self.root / 'mypy.ini').write_text('[mypy]\n')

    def command(self, *variables, target='quality', interrupt=False):
        (self.root / 'modes.json').write_text(json.dumps(self.modes))
        ready = self.root / 'ready'
        ready.unlink(missing_ok=True)
        process = subprocess.Popen([self.make, '--no-print-directory', '-f', str(self.makefile), target, *variables],
                                   cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, start_new_session=True)
        if interrupt:
            deadline = time.monotonic() + 5
            while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(.01)
            try:
                self.assertTrue(ready.exists(), 'native interruption boundary was not reached')
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=10)
        return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
