from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
from consumer import ConsumerError
from consumer.declaration import SOURCE_URL


class ConsumerFixture(unittest.TestCase):
    def setUp(self):
        owner = ROOT / 'artifacts/tests/consumer-standards'
        owner.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=owner)
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        self.root = self.base / 'arbitrary-research-tool'
        self.root.mkdir()
        self.source = self.base / 'source'
        self.source.mkdir()
        self.git('init', '--quiet')
        self.git('remote', 'add', 'origin', SOURCE_URL)
        config = ROOT / 'shared/bijux-checks/bijux-std-checks.yml'
        destination = self.source / 'shared/bijux-checks/bijux-std-checks.yml'
        destination.parent.mkdir(parents=True)
        destination.write_bytes(config.read_bytes())
        self.directories = ('bijux-ci', 'bijux-makes', 'bijux-checks', 'bijux-gh', 'bijux-makes-rs')
        for directory in self.directories:
            path = self.source / 'shared' / directory / 'contract.txt'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('immutable ' + directory + '\n')
        self.commit_source()

    def git(self, *arguments):
        return subprocess.check_output(['git', '-C', str(self.source), *arguments], stderr=subprocess.PIPE).decode().strip()

    def commit_source(self):
        entries = []
        for directory in self.directories:
            root = self.source / 'shared' / directory
            stream = ''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ./' + p.relative_to(root).as_posix() + '\n'
                             for p in sorted(root.rglob('*'), key=lambda item: item.relative_to(root).as_posix().encode('utf-8')) if p.is_file()).encode()
            entries.append(hashlib.sha256(stream).hexdigest() + ' shared/' + directory + '\n')
        (self.source / 'shared/shared-dir-sha256.txt').write_text(''.join(entries))
        self.git('add', 'shared')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '--quiet', '-m', 'fixture source contract')
        self.revision = self.git('rev-parse', 'HEAD')
        self.value = {'schema': 1, 'source': {'url': SOURCE_URL, 'revision': self.revision}, 'capabilities': ['rust']}
        self.write_declaration()

    def write_declaration(self, value=None):
        (self.root / 'bijux-std.json').write_text(json.dumps(self.value if value is None else value) + '\n')
