"""Render a bounded owned README block while preserving authored surroundings."""
import hashlib
import html
import json
from pathlib import Path
import re
from urllib.parse import quote, urlsplit

from .metadata import MAX_BYTES, link, require

START = '<!-- bijux-readme:generated:start -->'
END = '<!-- bijux-readme:generated:end -->'
STATES = {'planned', 'unavailable', 'unverified', 'verified'}


def text(value, maximum=240):
    require(isinstance(value, str) and 0 < len(value) <= maximum
            and not any(ord(char) < 32 for char in value), 'Presentation text must be bounded single-line text')
    value = html.escape(value, quote=False)
    for token in ('\\', '[', ']', '*', '_', '`', '|'):
        value = value.replace(token, '\\' + token)
    return value


def badge(label, url, state):
    require(state in STATES, 'Unknown destination availability')
    color = {'verified': '287a36', 'planned': '6e7781', 'unavailable': '9e3030', 'unverified': '895500'}[state]
    label = text(label, 128)
    shield = quote(label.replace('-', '--') + '-' + state + '-' + color, safe='')
    image = '![' + label + ': ' + state + '](https://img.shields.io/badge/' + shield + ')'
    return '[' + image + '](' + quote(link(url), safe=":/?@!$&'*+,;=%-._~") + ')' if url is not None and state != 'unavailable' else image


def block(config, packages, *, observe=None):
    require(isinstance(config, dict) and config.get('schema') == 1 and type(config['schema']) is int
            and set(config) <= {'schema', 'kind', 'purpose', 'capabilities', 'repository',
                               'verification', 'documentation', 'workspace_key', 'legacy_marker'}, 'Unsupported README declaration')
    repository = link(config.get('repository')); require(repository is not None, 'Repository destination is required')
    capabilities = config.get('capabilities'); require(isinstance(capabilities, list) and 1 <= len(capabilities) <= 8,
                                                     'Declare a concise repository capability summary')
    verification = config.get('verification', [])
    require(isinstance(verification, list) and len(verification) <= 8, 'Verification links exceed the presentation bound')
    seen = set(); observations = {}; groups = {'Verification': [], 'Distribution': [], 'Documentation': []}
    def add(group, label, url, planned=False):
        url = link(url); require(url is not None and url not in seen, 'Duplicate or missing presentation destination')
        seen.add(url)
        state = 'planned' if planned else 'unverified'
        if observe is not None and not planned:
            state = observe(url)
            require(state in STATES, 'Availability reader returned an unknown state')
        observations[url] = state; groups[group].append(badge(label, url, state))
    for row in verification:
        require(isinstance(row, dict) and set(row) <= {'label', 'url', 'planned'} and type(row.get('planned', False)) is bool,
                'Verification link declaration is malformed')
        require(row.get('url', '').startswith(repository.rstrip('/') + '/'), 'Verification destination belongs to another repository')
        add('Verification', row.get('label'), row.get('url'), row.get('planned', False))
    names = set(); documentation = {}
    for package in packages:
        require(package['name'] not in names, 'Duplicate package presentation'); names.add(package['name'])
        require(package.get('repository') is None or package['repository'].removesuffix('.git').rstrip('/')
                == repository.removesuffix('.git').rstrip('/'), 'Package repository destination differs from the consumer')
        if package['distribution']:
            name = quote(package['name'], safe='')
            url = 'https://crates.io/crates/' + name if package['distribution'] == 'crates.io' else 'https://pypi.org/project/' + name + '/'
            add('Distribution', package['name'], url)
        if package.get('documentation'):
            documentation.setdefault(package['documentation'], []).append(package['name'])
    if config.get('documentation'):
        documentation.setdefault(config['documentation'], []).append(None)
    for destination, owners in documentation.items():
        label = ('Repository and package docs' if None in owners and len(owners) > 1 else
                 'Repository docs' if owners == [None] else owners[0] + ' docs' if len(owners) == 1 else 'Package docs')
        add('Documentation', label, destination)
    lines = [START, '', text(config.get('purpose')), '', *['- ' + text(value, 180) for value in capabilities], '']
    for group, links in groups.items():
        if links:
            lines += ['**' + group + '**', '', ' '.join(links), '']
    lines += [END]
    return '\n'.join(lines), observations


def plan(root, config, packages, *, observe=None):
    root = Path(root).absolute(); path = root / 'README.md'
    require(root.resolve() == root and not path.is_symlink() and path.is_file()
            and path.stat().st_nlink == 1 and path.stat().st_size <= MAX_BYTES, 'README must be a bounded ordinary owned file')
    raw = path.read_bytes(); original = raw.decode(); generated, observations = block(config, packages, observe=observe)
    require(original.count(START) == original.count(END) and original.count(START) <= 1,
            'README ownership markers are missing or duplicated')
    legacy = config.get('legacy_marker')
    require(legacy is None or isinstance(legacy, str) and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', legacy),
            'Legacy README marker must be an explicit bounded identifier')
    legacy_start = f'<!-- {legacy}:generated:start -->' if legacy else None
    legacy_end = f'<!-- {legacy}:generated:end -->' if legacy else None
    if legacy and (legacy_start in original or legacy_end in original):
        require(START not in original and original.count(legacy_start) == original.count(legacy_end) == 1,
                'Selected legacy README block must be unique and not already migrated')
        left, right = original.index(legacy_start), original.index(legacy_end)
        require(left < right, 'Legacy README ownership markers are reversed')
        updated = original[:left] + generated + original[right + len(legacy_end):]
    elif START in original:
        left, right = original.index(START), original.index(END)
        require(left < right, 'README ownership markers are reversed')
        updated = original[:left] + generated + original[right + len(END):]
    else:
        require(legacy is None, 'Selected legacy README block is missing')
        require(':generated:start' not in original, 'Existing generated README ownership must be migrated explicitly')
        heading, separator, rest = original.partition('\n')
        require(heading.startswith('# ') and separator, 'README must retain its authored repository heading')
        updated = heading + '\n\n' + generated + '\n' + rest
    after = updated.encode(); require(len(after) <= MAX_BYTES, 'README proposal exceeds the size limit')
    identity = {'schema': 1, 'root': str(root), 'path': 'README.md',
        'before_sha256': hashlib.sha256(raw).hexdigest(), 'after_sha256': hashlib.sha256(after).hexdigest(),
        'packages': packages, 'observations': observations, 'remote_writes': False}
    identity['plan_sha256'] = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return identity, raw, after
