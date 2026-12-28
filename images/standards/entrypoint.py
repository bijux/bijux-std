"""Run the fixed embedded interface; update produces an isolated reviewed stage."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

INSTALL = Path('/opt/bijux-std')
MAX_PACK = 16 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()


def physical(path):
    path = Path(path).absolute()
    require('..' not in path.parts and path.resolve() == path, 'Stage paths must be physical and canonical')
    for member in (path, *path.parents):
        require(not member.is_symlink(), 'Stage paths cannot follow aliases')
    return path


def export_source():
    metadata = json.loads((INSTALL / 'context.json').read_bytes())
    revision = metadata['source_revision']
    require(isinstance(revision, str) and re.fullmatch(r'[a-f0-9]{40}', revision), 'Embedded revision is unavailable')
    path = INSTALL / 'source.pack'
    require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1
            and 0 < path.stat().st_size <= MAX_PACK, 'Embedded Git pack is unavailable or outside its bound')
    body = path.read_bytes(); digest = hashlib.sha256(body).hexdigest()
    require(digest == metadata.get('pack_sha256'), 'Embedded Git pack differs from its immutable context')
    return {'schema_version': 1, 'source_revision': revision, 'pack_sha256': digest,
            'pack_base64': base64.b64encode(body).decode('ascii')}


def relative_path(name):
    require(isinstance(name, str) and name and not name.startswith('/') and '\\' not in name
            and all(part not in {'', '.', '..'} for part in name.split('/'))
            and not any(ord(char) < 32 for char in name), 'Staged paths must be canonical relative file names')
    return name


def stage_update(root, output, digest, prepare):
    root, output = physical(root), physical(output)
    require(root.is_dir() and not output.is_relative_to(root) and not root.is_relative_to(output),
            'Stage output must be separate from the read-only input tree')
    require(not os.path.lexists(output), 'Stage output must be a fresh exclusive path')
    require(isinstance(digest, str) and re.fullmatch(r'[a-f0-9]{64}', digest), 'Update staging requires the reviewed plan SHA256')
    record, payload = prepare(root, embedded=INSTALL / 'source')
    require(isinstance(record, dict) and record.get('conflicts') == []
            and record.get('plan_sha256') == digest and isinstance(record.get('changes'), list),
            'Current plan conflicts or differs from the explicitly reviewed digest')
    files = {}; removals = []; seen = set()
    for row in record['changes']:
        require(isinstance(row, dict), 'Changed file descriptor is unavailable')
        name = relative_path(row.get('path'))
        require(name not in seen, 'Changed file population is duplicated'); seen.add(name)
        after = row.get('after')
        if after is None:
            require(row.get('operation') == 'remove' and name not in payload, 'Removal contradicts the selected payload')
            removals.append(name)
            continue
        require(row.get('operation') in {'create', 'replace'} and isinstance(after, dict)
                and set(after) == {'sha256', 'executable'} and type(after['executable']) is bool
                and name in payload, 'Changed file is not an owned after-image')
        body, executable = payload[name]
        require(isinstance(body, bytes) and type(executable) is bool and executable == after['executable']
                and hashlib.sha256(body).hexdigest() == after['sha256'], 'Changed payload bytes differ from the plan')
        files[name] = (body, executable)
    value = {'schema_version': 1, 'status': 'staged', 'plan': record,
             'staged_files': [{'path': name, 'sha256': hashlib.sha256(body).hexdigest(), 'executable': executable}
                              for name, (body, executable) in sorted(files.items())],
             'removed_paths': sorted(removals)}
    receipt = canonical(value)
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.standards-stage-', dir=output.parent))
    try:
        stage.chmod(0o755)
        (stage / 'after').mkdir()
        for name, (body, executable) in files.items():
            path = stage / 'after' / name; path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as stream:
                stream.write(body); stream.flush(); os.fchmod(stream.fileno(), 0o755 if executable else 0o644)
                os.fsync(stream.fileno())
        with (stage / 'stage.json').open('xb') as stream:
            stream.write(receipt); stream.flush(); os.fsync(stream.fileno())
        for directory in sorted([p for p in stage.rglob('*') if p.is_dir()] + [stage],
                                key=lambda path: len(path.parts), reverse=True):
            descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        require(not os.path.lexists(output), 'Stage destination appeared during preparation')
        stage.rename(output)
        descriptor = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        return value
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if any(value == '--embedded-source' or value.startswith('--embedded-source=') for value in argv):
        print(canonical({'schema': 1, 'status': 'blocked', 'error': 'Image source is fixed by the reviewed runtime'}).decode(), end='')
        return 2
    probe = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    probe.add_argument('--root', type=Path, default=Path.cwd())
    probe.add_argument('--output', type=Path)
    probe.add_argument('--engine')
    probe.add_argument('--candidate-catalogue', type=Path)
    probe.add_argument('command', nargs='?')
    known, _ = probe.parse_known_args(argv)
    if known.command == 'export-source':
        parser = argparse.ArgumentParser(description='Export the fixed immutable Git pack as bounded JSON')
        parser.add_argument('command', choices=['export-source']); parser.parse_args(argv)
        try:
            value = export_source()
        except (ValueError, OSError, KeyError) as error:
            print(canonical({'schema': 1, 'status': 'blocked', 'error': str(error)}).decode(), end='')
            return 2
        print(canonical(value).decode(), end=''); return 0
    if known.command in {'declare', 'materialize', 'recover'}:
        print(canonical({'schema': 1, 'status': 'blocked', 'error': 'Declaration, materialization and recovery belong to the reviewed host interface'}).decode(), end='')
        return 2
    sys.path.insert(0, str(INSTALL / 'source/shared/bijux-checks'))
    from consumer import cli
    if known.command == 'update':
        parser = argparse.ArgumentParser(description='Stage the exact reviewed update without changing its input')
        parser.add_argument('--root', type=Path, default=Path.cwd())
        parser.add_argument('--output', type=Path, required=True)
        commands = parser.add_subparsers(dest='command', required=True)
        update = commands.add_parser('update'); update.add_argument('--plan-sha256', required=True)
        arguments = parser.parse_args(argv)
        try:
            value = stage_update(arguments.root, arguments.output, arguments.plan_sha256, cli.prepare)
        except (ValueError, OSError, KeyError) as error:
            print(canonical({'schema': 1, 'status': 'blocked', 'error': str(error)}).decode(), end='')
            return 2
        print(canonical(value).decode(), end=''); return 0
    if known.output is not None:
        print(canonical({'schema': 1, 'status': 'blocked', 'error': 'Output is supported only for explicit update staging'}).decode(), end='')
        return 2
    return cli.main(argv, embedded_source=INSTALL / 'source')


if __name__ == '__main__':
    raise SystemExit(main())
