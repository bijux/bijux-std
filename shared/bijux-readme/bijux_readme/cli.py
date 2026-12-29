"""Discover, check, plan and explicitly change one owned repository README."""
import argparse
import json
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from . import discovery, metadata, ownership, presentation


def unique(pairs):
    value = {}
    for key, item in pairs:
        metadata.require(key not in value, 'Duplicate README declaration key: ' + key)
        value[key] = item
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs): return None


class Availability:
    """An explicit public HEAD census; absence and denied visibility both stay unavailable."""
    def __init__(self):
        self.started = time.monotonic(); self.results = {}; self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def __call__(self, url):
        metadata.link(url)
        if url in self.results: return self.results[url]['state']
        remaining = 30 - (time.monotonic() - self.started)
        metadata.require(len(self.results) < 2 * metadata.MAX_PACKAGES + 9 and remaining > 0,
                         'Public destination observation budget exhausted')
        status = None
        try:
            with self.opener.open(Request(url, method='HEAD', headers={'User-Agent':'bijux-readme/1'}), timeout=min(4, remaining)) as response:
                status = response.status
        except HTTPError as error:
            status = error.code; error.close()
        except (OSError, URLError):
            pass
        state = 'verified' if status == 200 else 'unverified' if status in {301,302,303,307,308} else 'unavailable'
        self.results[url] = {'state':state, 'http_status':status,
                             'scope':'public URL response; not package-version or release provenance'}
        return state


def prepare(root, declaration, observer=None):
    root = ownership.physical(root)
    path = Path(declaration)
    metadata.require(not path.is_absolute() and path.parts and '..' not in path.parts
            and path.as_posix() == declaration, 'README declaration requires a canonical relative path')
    config = json.loads(ownership.capture(root/path)[0], object_pairs_hook=unique)
    metadata.require(isinstance(config, dict) and config.get('kind') in {'rust','python','docs'}, 'Declare a supported README stack')
    manifests = discovery.discover(root, config['kind'], workspace_key=config.get('workspace_key'))
    if config['kind'] == 'rust': packages = metadata.rust(root, manifests)
    elif config['kind'] == 'python':
        packages = metadata.python(root, manifests, public_manifests=discovery.python_public(root, manifests, config.get('workspace_key')))
    else: packages = []
    return presentation.plan(root, config, packages, observe=observer)


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--declaration', default='bijux-readme.json')
    parser.add_argument('--observe', action='store_true', help='explicitly observe public URLs within a 30 second total bound')
    parser.add_argument('operation', choices=('plan','check','update','rollback'))
    parser.add_argument('--plan-sha256'); parser.add_argument('--receipt', type=Path)
    args = parser.parse_args(arguments)
    try:
        if args.operation == 'rollback':
            metadata.require(args.receipt is not None and not args.observe, 'Rollback requires its retained local receipt')
            result = ownership.rollback(args.root, args.receipt); code = 0
        else:
            observer = Availability() if args.observe else None
            def observe(): return prepare(args.root, args.declaration, observer)
            plan, before, after = observe()
            if args.operation == 'update':
                result = ownership.apply(args.root, args.plan_sha256, observe); code = 0
            else:
                result = {**plan, 'status':'matched' if before == after else 'drift', 'proposed_readme':after.decode()}
                code = 1 if args.operation == 'check' and before != after else 0
            if observer is not None: result['destination_observations'] = observer.results
    except (ValueError, OSError, UnicodeError, KeyError, TypeError) as error:
        result = {'status':'blocked', 'error':str(error), 'remote_writes':False}; code = 2
    print(ownership.canonical(result).decode(), end='')
    return code
