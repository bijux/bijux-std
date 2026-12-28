"""Run a reviewed immutable image with read-only inputs and no container authority."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import time

from .. import ConsumerError, declaration, source
from . import resolver

MAX_OUTPUT = 32 * 1024 * 1024
ENTRYPOINT = ['python', '-I', '/opt/bijux-std/entrypoint.py']


def invoke(engine: str, arguments: list[str], *, deadline=180) -> tuple[bytes, int]:
    executable = shutil.which(engine)
    if executable is None:
        raise ConsumerError('container engine is unavailable; no host source or mutable tag fallback was selected')
    environment = {key: value for key, value in os.environ.items()
                   if key in {'PATH', 'HOME', 'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_CONFIG', 'SSH_AUTH_SOCK'}}
    try:
        process = subprocess.Popen([executable, *arguments], env=environment,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as error:
        raise ConsumerError('container engine could not start') from error
    streams = selectors.DefaultSelector()
    for pipe in (process.stdout, process.stderr):
        streams.register(pipe, selectors.EVENT_READ)
    output = bytearray(); count = 0; started = time.monotonic()
    try:
        while streams.get_map():
            remaining = deadline - (time.monotonic() - started)
            if remaining <= 0:
                raise ConsumerError('container engine exceeded its operation deadline')
            for key, _ in streams.select(min(remaining, 1)):
                body = os.read(key.fileobj.fileno(), 65536)
                if not body:
                    streams.unregister(key.fileobj)
                    continue
                count += len(body)
                if count > MAX_OUTPUT:
                    raise ConsumerError('container engine output exceeded its bounded interface')
                if key.fileobj is process.stdout:
                    output.extend(body)
        return bytes(output), process.wait(timeout=max(0.001, deadline - (time.monotonic() - started)))
    except (ConsumerError, subprocess.TimeoutExpired):
        process.kill(); process.wait()
        raise ConsumerError('container engine deadline or output bound refused the operation')
    finally:
        streams.close()
        process.stdout.close(); process.stderr.close()


def decode(body: bytes):
    try:
        return json.loads(body, object_pairs_hook=declaration.unique_object,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON')))
    except (ValueError, UnicodeError) as error:
        raise ConsumerError('container engine returned an invalid JSON interface') from error


def resolve(value: dict, *, command: str, candidate=None, profile='standards') -> dict:
    if value['schema'] != 3:
        raise ConsumerError('image resolution requires an explicit schema 3 declaration')
    if profile not in value['runtimes']:
        raise ConsumerError('requested runtime profile is not declared')
    path = candidate or Path(__file__).with_name('releases.json')
    return resolver.resolve(value['runtimes'][profile], declaration.json_file(path), command=command,
                            source_revision=declaration.selection(value)['source']['revision'] if profile == 'standards' else None,
                            allow_candidate=candidate is not None)


def inspect(engine: str, resolved: dict) -> str:
    """The reviewed catalogue binds index/platform/config before any image executes."""
    reference = resolved['reference']
    identifier = resolved['configuration_digest']
    raw, status = invoke(engine, ['image', 'inspect', identifier])
    if status:
        raise ConsumerError('exact runtime is unavailable offline; explicitly materialize it first')
    rows = decode(raw)
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise ConsumerError('container image inspection has an unexpected population')
    row = rows[0]; config = row.get('Config', {})
    if not isinstance(config, dict) or not isinstance(config.get('Labels'), dict):
        raise ConsumerError('physical image has no supported executable configuration')
    labels = config['Labels']
    if (row.get('Id') != identifier or row.get('Os') != 'linux'
            or 'linux/' + str(row.get('Architecture')) != reference['platform']
            or config.get('User') not in ('65532', '65532:65532')
            or config.get('Entrypoint') != ENTRYPOINT
            or labels.get('org.opencontainers.image.revision') != reference['source_revision']
            or labels.get('org.opencontainers.image.version') != resolved['version']
            or labels.get('io.bijux.interface') != str(reference['interface'])):
        raise ConsumerError('physical image configuration, platform or executable identity differs from reviewed metadata')
    if resolved['scope'] == 'reviewed-release' and reference['image'] not in (row.get('RepoDigests') or []):
        raise ConsumerError('physical image is not bound to the reviewed repository/index digest')
    return identifier


def mount(path: Path) -> str:
    path = declaration.physical(path)
    if any(char in str(path) for char in ',\n\r\0'):
        raise ConsumerError('container bind paths cannot contain delimiter or control aliases')
    return 'type=bind,src=' + str(path) + ',dst=' + str(path) + ',readonly'


def input_mounts(root: Path) -> list[str]:
    paths = {root}
    # A linked worktree keeps its metadata elsewhere. Preserve the real paths and
    # mount both metadata directories read-only rather than inventing a .git tree.
    if (root / '.git').exists():
        for option in ('--absolute-git-dir', '--git-common-dir'):
            raw = source.git(root, 'rev-parse', option).decode().strip()
            path = Path(raw)
            if not path.is_absolute():
                path = root / path
            paths.add(declaration.physical(path))
    return [part for path in sorted(paths, key=str) for part in ('--mount', mount(path))]


def run(engine: str, root: Path, resolved: dict, command: str, *, export=False) -> tuple[dict, int]:
    identifier = inspect(engine, resolved)
    arguments = ['run', '--rm', '--pull=never', '--platform', resolved['reference']['platform'],
                 '--network=none', '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges',
                 '--pids-limit=64', '--memory=512m', '--cpus=2', '--user=65532:65532',
                 '--tmpfs', '/tmp:rw,noexec,nosuid,nodev,size=16m', *input_mounts(root), identifier]
    arguments += ['export-source'] if export else ['--root', str(root), command]
    body, status = invoke(engine, arguments)
    result = decode(body)
    if not isinstance(result, dict) or status not in (0, 1, 2):
        raise ConsumerError('runtime did not return a supported machine-readable result')
    return result, status


def materialize(engine: str, root: Path, resolved: dict, *, offline: bool) -> Path:
    if not offline:
        if resolved['scope'] == 'local-candidate':
            inspect(engine, resolved)
        else:
            _, status = invoke(engine, ['pull', '--platform', resolved['reference']['platform'], resolved['reference']['image']])
            if status:
                raise ConsumerError('exact immutable image materialization failed; no alternate source was selected')
    result, status = run(engine, root, resolved, 'materialize', export=True)
    if status or set(result) != {'schema_version', 'source_revision', 'pack_sha256', 'pack_base64'}:
        raise ConsumerError('runtime source export is incomplete')
    try:
        body = base64.b64decode(result['pack_base64'], validate=True)
    except (ValueError, TypeError) as error:
        raise ConsumerError('runtime source export is not canonical base64') from error
    if (type(result['schema_version']) is not int or result['schema_version'] != 1
            or result['source_revision'] != resolved['reference']['source_revision']
            or hashlib.sha256(body).hexdigest() != result['pack_sha256']):
        raise ConsumerError('runtime exported a different immutable source')
    return source.install_pack(root, result['source_revision'], body)
