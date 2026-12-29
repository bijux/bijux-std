"""Run the real isolated entrypoint through complete native consumer cycles."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
CLI=ROOT/'shared/bijux-readme/readme.py'
with patch.object(sys, 'path', [str(ROOT/'shared/bijux-readme'), *sys.path]):
    from bijux_readme.cli import Availability

class CLIControls(unittest.TestCase):
    def setUp(self):
        (ROOT/'artifacts/readme-contract').mkdir(parents=True,exist_ok=True)
        folder=tempfile.TemporaryDirectory(prefix='consumer with spaces ',dir=ROOT/'artifacts/readme-contract');self.addCleanup(folder.cleanup)
        self.root=Path(folder.name);self.readme=self.root/'README.md';self.readme.write_text('# Reader\n\nPreserved prose.\n')
        self.original=self.readme.read_bytes()

    def call(self,*args,expected=0):
        result=subprocess.run([sys.executable,'-I','-B',str(CLI),'--root',str(self.root),*args],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,expected,result.stdout+result.stderr)
        return json.loads(result.stdout)

    def configure(self,kind):
        (self.root/'bijux-readme.json').write_text(json.dumps({'schema':1,'kind':kind,'repository':'https://github.com/example/reader',
            'purpose':'Read scientific records.','capabilities':['Inspect evidence.']}))
        if kind=='rust':(self.root/'Cargo.toml').write_text('[package]\nname="reader"\nrepository="https://github.com/example/reader"\n')
        if kind=='python':(self.root/'pyproject.toml').write_text('[project]\nname="reader"\n[project.urls]\nRepository="https://github.com/example/reader"\n')

    def test_three_stacks_plan_apply_repeat_check_and_explicit_rollback(self):
        for kind in ('rust','python','docs'):
            with self.subTest(kind=kind):
                self.readme.write_bytes(self.original);self.configure(kind)
                value=self.call('plan');self.assertEqual(self.readme.read_bytes(),self.original)
                self.call('check',expected=1)
                applied=self.call('update','--plan-sha256',value['plan_sha256']);self.assertEqual(applied['status'],'applied')
                current=self.call('plan');self.call('check')
                self.assertEqual(self.call('update','--plan-sha256',current['plan_sha256'])['status'],'unchanged')
                self.call('rollback','--receipt',applied['receipt']);self.assertEqual(self.readme.read_bytes(),self.original)

    def test_missing_conflicting_and_stale_declarations_refuse_without_writes(self):
        self.call('plan',expected=2);self.configure('docs');value=self.call('plan')
        self.call('update','--plan-sha256','a'*64,expected=2);self.assertEqual(self.readme.read_bytes(),self.original)
        self.readme.write_text('Changed author content')
        self.call('update','--plan-sha256',value['plan_sha256'],expected=2)
        self.assertEqual(self.readme.read_text(),'Changed author content')

    def test_unknown_stack_and_duplicate_declaration_keys_refuse(self):
        (self.root/'bijux-readme.json').write_text('{"schema":1,"schema":1,"kind":"docs"}')
        self.call('plan',expected=2)
        self.configure('unknown');self.call('plan',expected=2)

    def test_explicit_legacy_migration_rolls_back_original_bytes(self):
        self.configure('docs')
        declaration = self.root/'bijux-readme.json'; value = json.loads(declaration.read_text())
        value['legacy_marker'] = 'reader-badges'; declaration.write_text(json.dumps(value))
        original = b'# Reader\n\n<!-- reader-badges:generated:start -->\nOld badge\n<!-- reader-badges:generated:end -->\n\nAuthored prose.\n'
        self.readme.write_bytes(original)
        plan = self.call('plan'); applied = self.call('update','--plan-sha256',plan['plan_sha256'])
        self.assertIn('Authored prose.',self.readme.read_text()); self.call('check')
        self.call('rollback','--receipt',applied['receipt']); self.assertEqual(self.readme.read_bytes(),original)

    def test_observer_accepts_representative_package_counts_without_repeated_requests(self):
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *_): pass
        class Opener:
            calls = 0
            def open(self, *_args, **_kwargs): self.calls += 1; return Response()
        observer = Availability(); observer.opener = Opener()
        for index in range(13): self.assertEqual(observer(f'https://example.com/package/{index}'), 'verified')
        self.assertEqual(observer('https://example.com/package/0'), 'verified')
        self.assertEqual(observer.opener.calls, 13)
