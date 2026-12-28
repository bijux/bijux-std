"""Materialize a locked image context from one explicit committed Std revision."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
SOURCE_URL = 'https://github.com/bijux/bijux-std.git'
BASE = 'python:3.14-alpine@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193'
FILES = ('Dockerfile', 'entrypoint.py', 'runtime.lock.json', 'verify_runtime.py')
MAX_PACK = 16 * 1024 * 1024
MAX_APK = 16 * 1024 * 1024


def require(value, message):
    if not value:
        raise ValueError(message)


def physical(path):
    path = Path(path).absolute()
    require('..' not in path.parts, 'Context paths must be canonical')
    for member in (path, *path.parents):
        require(not member.is_symlink(), 'Context paths cannot follow symbolic links')
    return path


def git(root, *arguments, body=None):
    environment = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    environment.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                       GIT_TERMINAL_PROMPT='0', GIT_NO_REPLACE_OBJECTS='1', GIT_OPTIONAL_LOCKS='0')
    result = subprocess.run(['git', '-c', 'core.hooksPath=' + os.devnull, '-c', 'core.fsmonitor=false',
                             '-c', 'protocol.ext.allow=never', '-c', 'protocol.file.allow=never',
                             '-C', str(root), *arguments], input=body, capture_output=True,
                            env=environment, timeout=180)
    require(result.returncode == 0, 'Committed Git source operation failed: ' + arguments[0])
    return result.stdout


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'Duplicate runtime lock key')
        result[key] = value
    return result


def runtime_lock(body):
    require(len(body) <= 65536, 'Runtime lock exceeds its bound')
    value = json.loads(body, object_pairs_hook=unique)
    require(isinstance(value, dict) and set(value) == {'schema_version', 'base', 'platforms'}
            and type(value['schema_version']) is int and value['schema_version'] == 1
            and value['base'] == {'image': BASE, 'python': '3.14.11', 'alpine': '3.25.1'}
            and isinstance(value['platforms'], dict) and set(value['platforms']) == {'arm64', 'amd64'}, 'Unsupported locked runtime contract')
    for platform, apk_arch in [('arm64', 'aarch64'), ('amd64', 'x86_64')]:
        row = value['platforms'][platform]
        require(isinstance(row, dict) and set(row) == {'apk_architecture', 'packages'}
                and row['apk_architecture'] == apk_arch and isinstance(row['packages'], list)
                and 1 <= len(row['packages']) <= 64, 'Runtime architecture population is incomplete')
        names = set()
        for item in row['packages']:
            require(isinstance(item, dict) and set(item) == {'name', 'version', 'architecture', 'filename', 'size', 'sha256', 'url', 'license'}
                    and isinstance(item['name'], str) and re.fullmatch(r'[a-z0-9][a-z0-9+_.-]*', item['name'])
                    and item['name'] not in names and isinstance(item['version'], str)
                    and re.fullmatch(r'[0-9][a-zA-Z0-9+_.-]*', item['version'])
                    and isinstance(item['architecture'], str) and item['architecture'] in {apk_arch, 'noarch'}
                    and item['filename'] == item['name'] + '-' + item['version'] + '.apk'
                    and type(item['size']) is int and 0 < item['size'] <= MAX_APK
                    and isinstance(item['sha256'], str) and re.fullmatch(r'[a-f0-9]{64}', item['sha256'])
                    and item['url'] == 'https://cdn.alpinelinux.org/v3.25/main/' + apk_arch + '/' + item['filename']
                    and isinstance(item['license'], str) and item['license'], 'Invalid or conflicting locked APK identity')
            names.add(item['name'])
        pinned = {item['name']: item['version'] for item in row['packages']}
        require(all(pinned.get(name) == version for name, version in {
            'git': '2.56.1-r0', 'apk-tools': '3.0.15-r0', 'libapk': '3.0.15-r0',
            'busybox': '1.38.0-r13', 'busybox-binsh': '1.38.0-r13',
            'ssl_client': '1.38.0-r13', 'sqlite-libs': '3.54.1-r1'}.items()), 'Runtime lock omits a required pinned executable or repair')
    return value


def source_files(root, revision):
    require(isinstance(revision, str) and re.fullmatch(r'[a-f0-9]{40}', revision), 'A full immutable Git revision is required')
    root = physical(root)
    require(git(root, 'rev-parse', '--show-toplevel').decode().strip() == str(root), 'Source must be the actual repository root')
    require(git(root, 'config', '--null', '--get-all', 'remote.origin.url') in {
        (SOURCE_URL + '\0').encode(), (SOURCE_URL.removesuffix('.git') + '\0').encode(),
        b'git@github.com:bijux/bijux-std.git\0'}, 'Source repository must have one canonical Std origin')
    require(git(root, 'rev-parse', '--verify', '--end-of-options', revision + '^{commit}').decode().strip() == revision,
            'Requested revision is not the exact commit object')
    selected = {}; objects = {revision, git(root, 'rev-parse', revision + '^{tree}').decode().strip()}
    for item in filter(None, git(root, 'ls-tree', '-rtz', '--full-tree', revision).split(b'\0')):
        header, path = item.split(b'\t', 1); mode, kind, oid = header.decode().split()
        if kind == 'tree':
            objects.add(oid)
        name = path.decode('utf-8')
        if name in {'LICENSE', 'NOTICE'} or name.startswith('shared/'):
            if kind == 'tree':
                continue
            require(kind == 'blob' and mode in {'100644', '100755'}
                    and '\\' not in name and all(part not in {'', '.', '..'} for part in name.split('/'))
                    and not any(ord(char) < 32 for char in name), 'Embedded source accepts only ordinary canonical files')
            selected[name] = (oid, mode); objects.add(oid)
    require({'LICENSE', 'NOTICE', 'shared/bijux-checks/consumer/source.py'} <= set(selected), 'Committed shared source or licenses are missing')
    recipes = {}
    for name in FILES:
        path = 'images/standards/' + name
        row = git(root, 'ls-tree', revision, '--', path).split()
        require(len(row) >= 3 and row[0] == b'100644' and row[1] == b'blob', 'Committed image recipe is missing or aliased: ' + name)
        require(int(git(root, 'cat-file', '-s', row[2].decode())) <= 128 * 1024, 'Committed image recipe exceeds its bound')
        recipes[name] = git(root, 'cat-file', 'blob', row[2].decode())
    return selected, objects, recipes


def verify_source(path, revision):
    # Reuse the host's reviewed verifier; the selected source is data, not a new bootstrap.
    name = '_bijux_image_consumer'
    package = ROOT / 'shared/bijux-checks/consumer'
    spec = importlib.util.spec_from_file_location(name, package / '__init__.py', submodule_search_locations=[str(package)])
    module = importlib.util.module_from_spec(spec); sys.modules[name] = module
    previous = sys.dont_write_bytecode; sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
        from importlib import import_module
        import_module(name + '.source').verify_identity(path, revision)
    finally:
        sys.dont_write_bytecode = previous
        for key in list(sys.modules):
            if key == name or key.startswith(name + '.'):
                del sys.modules[key]


def export_source(root, revision, destination, selected, objects):
    require(len(objects) <= 20000, 'Embedded Git object population exceeds its bound')
    sizes = git(root, 'cat-file', '--batch-check=%(objecttype) %(objectsize)',
                body=('\n'.join(sorted(objects)) + '\n').encode()).decode().splitlines()
    require(len(sizes) == len(objects), 'Embedded Git object census is incomplete')
    total = 0
    for row in sizes:
        kind, size = row.split(); size = int(size)
        require(kind in {'commit', 'tree', 'blob'} and 0 <= size <= 16 * 1024 * 1024,
                'Embedded Git object exceeds its per-member bound')
        total += size
    require(total <= 64 * 1024 * 1024, 'Embedded source exceeds its expanded byte bound')
    pack = git(root, 'pack-objects', '--stdout', '--compression=9', '--threads=1', '--no-reuse-object',
               '--no-reuse-delta', body=('\n'.join(sorted(objects)) + '\n').encode())
    require(0 < len(pack) <= MAX_PACK, 'Embedded Git pack exceeds its explicit 16 MiB export bound')
    destination.mkdir()
    git(destination, 'init', '--quiet')
    git(destination, 'config', 'core.logAllRefUpdates', 'false')
    git(destination, 'remote', 'add', 'origin', SOURCE_URL)
    git(destination, 'sparse-checkout', 'init', '--no-cone')
    git(destination, 'sparse-checkout', 'set', '--no-cone', '--stdin', body=b'/shared/\n/LICENSE\n/NOTICE\n')
    git(destination, 'index-pack', '--stdin', body=pack)
    (destination / '.git/shallow').write_text(revision + '\n')
    git(destination, 'update-ref', '--no-deref', 'HEAD', revision)
    git(destination, 'read-tree', '--reset', '-u', revision)
    # Standard init templates are not part of the consumer source or executable contract.
    shutil.rmtree(destination / '.git/hooks', ignore_errors=True)
    verify_source(destination, revision)
    observed = {p.relative_to(destination).as_posix() for p in destination.rglob('*')
                if p.is_file() and '.git' not in p.relative_to(destination).parts}
    require(observed == set(selected), 'Sparse checkout has omitted or unexpected source members')
    for name, (oid, mode) in selected.items():
        path = destination / name; body = path.read_bytes()
        require(not path.is_symlink() and path.stat().st_nlink == 1
                and hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest() == oid
                and bool(path.stat().st_mode & 0o111) == (mode == '100755'), 'Sparse source differs from its committed blob or mode')
    return pack


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def apk_bytes(cache, architecture, row, *, fetch=False):
    path = physical(cache / architecture / row['filename'])
    if not path.exists():
        require(fetch, 'Locked runtime archive is unavailable; explicitly materialize it with --fetch-runtime')
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.build_opener(NoRedirect()).open(row['url'], timeout=30) as response:
            require(response.status == 200 and response.geturl() == row['url'], 'APK download origin differs')
            body = response.read(row['size'] + 1)
        require(len(body) == row['size'] and hashlib.sha256(body).hexdigest() == row['sha256'], 'Downloaded APK differs from its immutable lock')
        stage = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.apk-', delete=False) as stream:
                stage = Path(stream.name); stream.write(body); stream.flush(); os.fsync(stream.fileno())
            os.link(stage, path)
        finally:
            if stage is not None:
                stage.unlink()
    attributes = path.lstat()
    require(stat.S_ISREG(attributes.st_mode) and attributes.st_nlink == 1
            and attributes.st_size == row['size'], 'Cached runtime archive is aliased or has the wrong size')
    body = path.read_bytes()
    require(hashlib.sha256(body).hexdigest() == row['sha256'], 'Cached runtime archive is poisoned; preserve it and restore reviewed bytes explicitly')
    return body


def build(root, revision, output, cache, *, fetch=False):
    root, output, cache = physical(root), physical(output), physical(cache)
    require(output.is_relative_to(root / 'artifacts') and not output.exists(), 'Context requires a fresh directory under repository artifacts')
    if fetch:
        require(cache.is_relative_to(root / 'artifacts'), 'Runtime materialization may write only repository artifacts')
    selected, objects, recipes = source_files(root, revision)
    lock = runtime_lock(recipes['runtime.lock.json'])
    archives = {(arch, item['filename']): apk_bytes(cache, arch, item, fetch=fetch)
                for arch, row in lock['platforms'].items() for item in row['packages']}
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=output.parent, prefix='.image-context-'))
    try:
        pack = export_source(root, revision, stage / 'source', selected, objects)
        (stage / 'source.pack').write_bytes(pack)
        for name, body in recipes.items():
            if name == 'Dockerfile':
                require(body.count(b'@BIJUX_STD_REVISION@') == 1 and BASE.encode() in body, 'Docker recipe source binding is incomplete')
                body = body.replace(b'@BIJUX_STD_REVISION@', revision.encode())
            (stage / name).write_bytes(body)
        for (arch, name), body in archives.items():
            path = stage / 'apks' / arch / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(body)
        manifest = {'schema_version': 1, 'source_revision': revision,
                    'source_repository': SOURCE_URL, 'pack_sha256': hashlib.sha256(pack).hexdigest(),
                    'pack_bytes': len(pack), 'runtime_lock_sha256': hashlib.sha256(recipes['runtime.lock.json']).hexdigest(),
                    'files': {p.relative_to(stage).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in sorted(stage.rglob('*')) if p.is_file()}}
        (stage / 'context.json').write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')
        stage.rename(output)
        return manifest
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--apk-cache', type=Path, default=ROOT / 'artifacts/runnable-standards/runtime/apks')
    parser.add_argument('--fetch-runtime', action='store_true')
    args = parser.parse_args(argv)
    try:
        value = build(ROOT, args.revision, args.output, args.apk_cache, fetch=args.fetch_runtime)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(2, str(error) + '\n')
    print(json.dumps(value, sort_keys=True))


if __name__ == '__main__':
    main()
