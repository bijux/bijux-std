"""Interrupted writes and settled no-ops through the public consumer interface."""
import json
import os
from pathlib import Path
import subprocess
import sys

from .fixtures import ConsumerFixture, ROOT
from consumer import source, transaction


class TransactionRecoveryTests(ConsumerFixture):
    def setUp(self):
        super().setUp()
        cache = source.cache_path(self.root, self.revision)
        cache.parent.mkdir(parents=True)
        self.source.rename(cache)
        self.source = cache
        (self.root / 'research.txt').write_text('independent consumer work\n')

    def command(self, *arguments, inject=''):
        environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        for key in list(environment):
            if key.startswith(('GH_', 'GITHUB_', 'GLAB_', 'GITLAB_', 'BIJUX_')):
                del environment[key]
        if inject:
            program = ('import os, sys\nfrom pathlib import Path\n'
                       f'sys.path.insert(0, {str(ROOT / "shared/bijux-checks")!r})\n'
                       'from consumer import cli, transaction\nroot = Path(sys.argv[2])\n'
                       + inject + '\nraise SystemExit(cli.main())\n')
            command = [sys.executable, '-B', '-c', program]
        else:
            command = [sys.executable, '-B', str(ROOT / 'shared/bijux-checks/bijux-std.py')]
        result = subprocess.run([*command, '--root', str(self.root), *arguments],
                                env=environment, capture_output=True, text=True)
        self.assertEqual(result.stderr, '')
        return result.returncode, json.loads(result.stdout) if result.stdout else None

    def snapshot(self):
        return {path.relative_to(self.root).as_posix(): (path.read_bytes(), path.stat().st_mode & 0o777)
                for path in self.root.rglob('*') if path.is_file()
                and not path.is_relative_to(self.root / 'artifacts')}

    def install(self):
        status, plan = self.command('plan')
        self.assertEqual(status, 0)
        self.assertEqual(self.command('update', '--plan-sha256', plan['plan_sha256'])[1]['status'], 'updated')
        return plan

    def interrupted(self, boundary):
        status, plan = self.command('plan')
        self.assertEqual(status, 0)
        before = self.snapshot()
        if boundary == 'before-retirement':
            inject = '''rename = Path.rename
def interrupted(path, destination):
    if path == root / transaction.JOURNAL and destination.name.startswith('committed-'):
        os._exit(117)
    return rename(path, destination)
Path.rename = interrupted'''
        else:
            inject = f'''install = transaction.install
count = 0
def interrupted(staged, destination):
    global count
    count += 1
    if {boundary == 'before-replacement'!r}:
        os._exit(117)
    install(staged, destination)
    if count == {len(plan['changes'])}:
        os._exit(117)
transaction.install = interrupted'''
        self.assertEqual(self.command('update', '--plan-sha256', plan['plan_sha256'], inject=inject), (117, None))
        active = self.root / transaction.JOURNAL
        self.assertTrue((active / 'journal.json').is_file())
        interrupted = self.snapshot()
        self.assertEqual(interrupted == before, boundary == 'before-replacement')
        for command in ('check', 'plan', 'update'):
            status, result = self.command(command)
            self.assertEqual(status, 2)
            self.assertIn('explicit recover', result['error'])
            self.assertEqual(self.snapshot(), interrupted)
        self.assertEqual(self.command('recover')[1]['status'], 'restored')
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(active.exists())
        self.assertEqual(self.command('recover')[1]['status'], 'unchanged')
        self.assertEqual(self.command('check')[0], 1)
        self.assertEqual(self.command('plan')[1], plan)
        self.assertEqual(self.command('update', '--plan-sha256', plan['plan_sha256'])[1]['status'], 'updated')
        self.assertEqual(self.command('check')[0], 0)
        self.assertEqual(self.command('update')[1]['status'], 'unchanged')

    def test_interruption_before_first_replacement_requires_explicit_recovery(self):
        self.interrupted('before-replacement')

    def test_interruption_after_final_replacement_requires_explicit_recovery(self):
        self.interrupted('after-replacement')

    def test_interruption_before_journal_retirement_requires_explicit_recovery(self):
        self.interrupted('before-retirement')

    def test_noop_refuses_journal_created_after_initial_plan(self):
        self.install()
        before = self.snapshot()
        inject = '''prepare = cli.prepare
def observed(root):
    result = prepare(root)
    (root / transaction.JOURNAL).mkdir()
    return result
cli.prepare = observed'''
        status, result = self.command('update', inject=inject)
        self.assertEqual(status, 2)
        self.assertIn('explicit recover', result['error'])
        self.assertEqual(self.snapshot(), before)
        self.assertTrue((self.root / transaction.JOURNAL).is_dir())
        self.assertEqual(self.command('recover')[0], 2)
        self.assertTrue((self.root / transaction.JOURNAL).is_dir())

    def test_explicit_recovery_preserves_work_changed_after_interruption(self):
        _, plan = self.command('plan')
        inject = '''install = transaction.install
def interrupted(staged, destination):
    install(staged, destination)
    os._exit(117)
transaction.install = interrupted'''
        self.assertEqual(self.command('update', '--plan-sha256', plan['plan_sha256'], inject=inject), (117, None))
        active = self.root / transaction.JOURNAL
        journal = (active / 'journal.json').read_bytes()
        changed = self.root / json.loads(journal)['changes'][0]['path']
        changed.write_text('independent work after interruption')
        status, result = self.command('recover')
        self.assertEqual(status, 2)
        self.assertIn('independently changed', result['error'])
        self.assertEqual(changed.read_text(), 'independent work after interruption')
        self.assertEqual((active / 'journal.json').read_bytes(), journal)

    def test_noop_reobserves_consumer_under_writer_lock(self):
        self.install()
        inject = '''prepare = cli.prepare
count = 0
def observed(root):
    global count
    result = prepare(root)
    count += 1
    if count == 1:
        (root / '.bijux/shared/bijux-makes-rs/contract.txt').write_text('new independent work')
    return result
cli.prepare = observed'''
        status, result = self.command('update', inject=inject)
        self.assertEqual(status, 2)
        self.assertIn('changed before application', result['error'])
        self.assertEqual((self.root / '.bijux/shared/bijux-makes-rs/contract.txt').read_text(), 'new independent work')

    def test_noop_and_recovery_refuse_concurrent_writer(self):
        self.install()
        before = self.snapshot()
        with transaction.exclusive(self.root):
            for command in ('update', 'recover'):
                status, result = self.command(command)
                self.assertEqual(status, 2)
                self.assertIn('another standards update or recovery', result['error'])
            self.assertEqual(self.command('check')[0], 0)
            self.assertEqual(self.command('plan')[1]['status'], 'matched')
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.command('update')[1]['status'], 'unchanged')

    def test_clean_noop_accepts_original_digest_and_readers_remain_read_only(self):
        paths = {path.relative_to(self.root) for path in self.root.rglob('*')}
        self.assertEqual(self.command('check')[0], 1)
        self.assertEqual(self.command('plan')[0], 0)
        self.assertEqual({path.relative_to(self.root) for path in self.root.rglob('*')}, paths)
        self.assertFalse((self.root / 'artifacts/bijux-std/transactions').exists())
        original = self.install()
        before = self.snapshot()
        artifacts = {path.relative_to(self.root): path.read_bytes()
                     for path in (self.root / 'artifacts').rglob('*') if path.is_file()}
        for command in ('check', 'plan'):
            self.assertEqual(self.command(command)[0], 0)
        self.assertEqual({path.relative_to(self.root): path.read_bytes()
                          for path in (self.root / 'artifacts').rglob('*') if path.is_file()}, artifacts)
        self.assertEqual(self.command('update', '--plan-sha256', original['plan_sha256'])[1]['status'], 'unchanged')
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.root / transaction.JOURNAL).exists())
