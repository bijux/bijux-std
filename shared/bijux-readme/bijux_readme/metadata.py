"""Read package presentation facts from native manifests, without registry claims."""
from __future__ import annotations

import os
import re
from pathlib import Path
import stat
import tomllib
from urllib.parse import urlsplit

MAX_BYTES = 1024 * 1024
MAX_PACKAGES = 128


def require(value, message):
    if not value:
        raise ValueError(message)


def document(root, relative):
    root = Path(root).absolute(); path = Path(relative)
    require(root.resolve() == root and not path.is_absolute() and path.parts
            and '..' not in path.parts and path.as_posix() == str(relative),
            'Package manifests require canonical in-repository paths')
    source = root / path
    require(all(not parent.is_symlink() for parent in (source, *source.parents)),
            'Package manifests cannot traverse aliases')
    with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size <= MAX_BYTES,
                'Package manifests require bounded ordinary single-link files')
        body = stream.read(MAX_BYTES + 1); after = os.fstat(stream.fileno())
    fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
    require(len(body) == before.st_size and all(getattr(before, key) == getattr(after, key)
            == getattr(source.stat(), key) for key in fields), 'Package manifest changed during reading')
    return tomllib.loads(body.decode())


def link(value):
    if value is None:
        return None
    require(isinstance(value, str) and not any(ord(char) <= 32 for char in value),
            'Package destinations require unambiguous HTTPS URLs')
    parsed = urlsplit(value)
    require(parsed.scheme == 'https' and parsed.hostname and not parsed.username
            and not parsed.password and parsed.port is None and not parsed.fragment,
            'Package destinations require unambiguous HTTPS URLs')
    return value


def rows(root, manifests, kind, inherited=None):
    require(isinstance(manifests, (list, tuple)) and 0 < len(manifests) <= MAX_PACKAGES
            and len(set(manifests)) == len(manifests), 'Select distinct complete native package manifests')
    result = []; names = set()
    for manifest in manifests:
        value = document(root, manifest)
        package = value.get('package' if kind == 'rust' else 'project')
        require(isinstance(package, dict), 'Selected manifest has no native package declaration')
        name = package.get('name')
        require(isinstance(name, str) and name and len(name) <= 128
                and all(char.isascii() and (char.isalnum() or char in '-_.') for char in name)
                and re.sub(r'[-_.]+', '-', name.casefold()) not in names, 'Package names are missing, invalid or duplicated')
        names.add(re.sub(r'[-_.]+', '-', name.casefold()))
        def field(key):
            observed = package.get(key)
            if observed == {'workspace': True}:
                require(kind == 'rust' and isinstance(inherited, dict) and key in inherited,
                        'Inherited package fact is absent from the native workspace')
                observed = inherited[key]
            return observed
        urls = package.get('urls', {}) if kind == 'python' else {}
        require(isinstance(urls, dict), 'Python package URL metadata must be an object')
        documentation = field('documentation') if kind == 'rust' else urls.get('Documentation')
        repository = field('repository') if kind == 'rust' else urls.get('Repository', urls.get('Source'))
        classifiers = package.get('classifiers', [])
        require(isinstance(classifiers, list) and all(isinstance(item, str) for item in classifiers),
                'Native package classifiers must be an array of strings')
        publish = package.get('publish', True) if kind == 'rust' else 'Private :: Do Not Upload' not in classifiers
        require(type(publish) is bool or kind == 'rust' and isinstance(publish, list)
                and all(isinstance(item, str) and item for item in publish), 'Native publication selection is malformed')
        result.append({'name': name, 'kind': kind, 'manifest': manifest,
            'repository': link(repository), 'documentation': link(documentation),
            'distribution': None if publish is False or isinstance(publish, list) and 'crates-io' not in publish
                else ('crates.io' if kind == 'rust' else 'pypi'),
            'availability': 'unverified', 'container': None})
    return sorted(result, key=lambda row: row['name'])


def rust(root, manifests, *, workspace='Cargo.toml'):
    """The caller derives members from its existing authoritative Cargo catalogue."""
    source = document(root, workspace)
    inherited = source.get('workspace', {}).get('package', {})
    require(isinstance(inherited, dict), 'Cargo workspace package metadata is malformed')
    return rows(root, manifests, 'rust', inherited)


def python(root, manifests, *, public_manifests=()):
    """Existing Python catalogues supply manifests; no second package registry exists."""
    require(isinstance(public_manifests, (list, tuple)) and len(set(public_manifests)) == len(public_manifests)
            and set(public_manifests) <= set(manifests), 'Public Python selection must be a subset of native package manifests')
    result = rows(root, manifests, 'python')
    for package in result:
        if package['manifest'] not in public_manifests:
            package['distribution'] = None
    return result


def documentation(repository, site):
    """A documentation-only consumer has no inferred registry or container package."""
    return {'repository': link(repository), 'documentation': link(site), 'packages': [],
            'availability': 'unverified', 'container': None}
