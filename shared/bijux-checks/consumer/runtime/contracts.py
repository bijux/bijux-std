"""Closed image identities and source-owned producer bindings, before execution."""
from __future__ import annotations

import re

from .. import ConsumerError

PLATFORMS = ('linux/amd64', 'linux/arm64')
PROFILES = {
    'standards': {'image': 'ghcr.io/bijux/bijux-std', 'repository': 'bijux/bijux-std',
                  'repository_id': 1212849789,
                  'commands': ('version', 'discover', 'check', 'plan', 'update', 'recover')},
    'governance-read-only': {'image': 'ghcr.io/bijux/bijux-iac', 'repository': 'bijux/bijux-iac',
                             'repository_id': 1223469411,
                             'commands': ('version', 'validate', 'compare')},
}
PRODUCER = '.github/workflows/release-foundation-image.yml'
OWNER_ID = 222414480


def require(condition, message):
    if not condition:
        raise ConsumerError(message)


def digest(value):
    require(isinstance(value, str) and re.fullmatch(r'sha256:[a-f0-9]{64}', value),
            'image and evidence digests require full lowercase sha256 identity')
    return value


def revision(value):
    require(isinstance(value, str) and re.fullmatch(r'[a-f0-9]{40}', value),
            'runtime source and producer revisions require full lowercase commit SHAs')
    return value


def reference(value) -> dict:
    require(isinstance(value, dict) and set(value) == {
        'schema_version', 'profile', 'image', 'platform', 'source_revision', 'interface'},
        'runtime reference requires exactly schema_version, profile, image, platform, source_revision and interface')
    require(type(value['schema_version']) is int and value['schema_version'] == 1
            and type(value['interface']) is int and value['interface'] == 1,
            'unsupported runtime reference or executable interface schema')
    profile = value['profile']
    require(isinstance(profile, str) and profile in PROFILES, 'unsupported runtime profile')
    require(isinstance(value['platform'], str) and value['platform'] in PLATFORMS,
            'unsupported runtime platform; select an explicitly qualified Linux platform')
    prefix = PROFILES[profile]['image'] + '@'
    require(isinstance(value['image'], str) and value['image'].startswith(prefix),
            'runtime image repository differs from its fixed profile')
    digest(value['image'][len(prefix):])
    revision(value['source_revision'])
    return value


def release(value) -> dict:
    require(isinstance(value, dict) and set(value) == {
        'reference', 'version', 'state', 'source_repository', 'source_repository_id', 'producer',
        'manifest_digest', 'configuration_digest', 'evidence'},
        'runtime release metadata has omitted or unexpected fields')
    ref = reference(value['reference'])
    require(isinstance(value['version'], str)
            and re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value['version']),
            'runtime version requires an exact stable semantic version')
    require(value['state'] in ('released', 'local-candidate'), 'runtime release state is unsupported')
    expected = PROFILES[ref['profile']]
    require(value['source_repository'] == expected['repository'], 'runtime provenance source repository differs')
    require(type(value['source_repository_id']) is int
            and value['source_repository_id'] == expected['repository_id'], 'runtime numeric source repository differs')
    producer = value['producer']
    common = {'kind', 'repository', 'repository_id', 'owner_id', 'source_revision'}
    fields = ({'workflow', 'revision', 'run_id', 'attempt', 'app_id'} if value['state'] == 'released'
              else {'context_sha256', 'builder'})
    require(isinstance(producer, dict) and set(producer) == common | fields,
        'runtime producer metadata has omitted or unexpected fields')
    require(producer['repository'] == expected['repository']
            and type(producer['repository_id']) is int and producer['repository_id'] == expected['repository_id']
            and type(producer['owner_id']) is int and producer['owner_id'] == OWNER_ID,
            'runtime producer immutable repository or owner differs from its owning profile')
    require(producer['source_revision'] == ref['source_revision'], 'runtime attested source revision differs')
    if value['state'] == 'released':
        require(producer['kind'] == 'github-actions' and producer['workflow'] == PRODUCER
                and type(producer['app_id']) is int and producer['app_id'] == 15368,
                'runtime release producer workflow or App differs')
        revision(producer['revision'])
        require(all(type(producer[key]) is int and producer[key] > 0 for key in ('run_id', 'attempt')),
                'runtime producer needs actual positive run and attempt identities')
    else:
        require(producer['kind'] == 'local-source-build', 'local source qualification is not a hosted producer')
        digest(producer['context_sha256'])
        require(isinstance(producer['builder'], str) and 0 < len(producer['builder']) <= 200
                and all(32 <= ord(char) < 127 for char in producer['builder']), 'local image builder identity is unavailable')
    digest(value['manifest_digest']); digest(value['configuration_digest'])
    evidence = value['evidence']
    require(isinstance(evidence, dict) and set(evidence) == {'provenance', 'sbom', 'qualification'},
            'runtime release requires complete provenance, SBOM and qualification bindings')
    for body in evidence.values():
        digest(body)
    return value


def catalogue(value) -> dict:
    require(isinstance(value, dict) and set(value) == {'schema_version', 'releases'}
            and type(value['schema_version']) is int and value['schema_version'] == 1,
            'unsupported runtime release catalogue')
    rows = value['releases']
    require(isinstance(rows, list) and len(rows) <= 256, 'runtime release catalogue is oversized or invalid')
    keys = set()
    for row in rows:
        ref = release(row)['reference']
        key = (ref['profile'], ref['image'], ref['platform'])
        require(key not in keys, 'duplicate runtime image and platform release binding')
        keys.add(key)
    return value
