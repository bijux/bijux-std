"""Explicit local README writes with retained original bytes and guarded rollback."""
import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import stat
import uuid

from .metadata import MAX_BYTES, require

MAXIMUM = 2 * 1024 * 1024


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()


def physical(path):
    path = Path(path).absolute()
    require(all(not parent.is_symlink() for parent in (path, *path.parents)), 'README custody cannot use aliases')
    return path


def capture(path):
    path = physical(path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size <= MAXIMUM,
                'README custody requires a bounded ordinary file')
        body = stream.read(MAXIMUM + 1); after = os.fstat(stream.fileno())
    fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
    require(len(body) == before.st_size and all(getattr(before, key) == getattr(after, key)
        == getattr(path.stat(), key) for key in fields), 'README custody changed during reading')
    return body, before


def sync(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(descriptor)
    finally: os.close(descriptor)


def retain(path, value):
    path = physical(path)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'wb') as stream:
        stream.write(canonical(value)); stream.flush(); os.fsync(stream.fileno())
    sync(path.parent)


@contextmanager
def locked(root):
    try: import fcntl
    except ImportError: raise ValueError('README updates require the supported Linux or macOS host') from None
    root = physical(root); directory = physical(root/'artifacts/readme')
    directory.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(physical(directory/'writer.lock'), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(descriptor)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'README writer lock is not ordinary')
        try: fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise ValueError('Another README update owns this consumer') from None
        yield directory
    finally: os.close(descriptor)


def replace(path, before, after, mode):
    require(capture(path)[0] == before, 'Authored README changed before its write')
    staged = physical(path.parent / ('.bijux-readme-' + uuid.uuid4().hex))
    try:
        descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(after); stream.flush(); os.fsync(stream.fileno())
        require(capture(path)[0] == before, 'Authored README changed while staging its write')
        os.replace(staged, path); sync(path.parent)
    finally:
        if staged.exists(): staged.unlink()


def apply(root, expected_plan, reobserve):
    root = physical(root)
    with locked(root) as directory:
        plan, before, after = reobserve()
        require(len(before) <= MAX_BYTES and len(after) <= MAX_BYTES, 'README update exceeds the size limit')
        require(plan.get('plan_sha256') == expected_plan and plan.get('root') == str(root)
                and plan.get('path') == 'README.md', 'Update requires its exact current reviewed plan digest')
        require(plan.get('before_sha256') == hashlib.sha256(before).hexdigest()
                and plan.get('after_sha256') == hashlib.sha256(after).hexdigest(),
                'Presentation plan does not bind its actual byte proposal')
        current, info = capture(root/'README.md')
        require(current == before, 'README changed after planning')
        require(not stat.S_IMODE(info.st_mode) & 0o7000, 'Privileged README modes are unsupported')
        if before == after:
            return {'status': 'unchanged', 'remote_writes': False}
        folder = directory/uuid.uuid4().hex; folder.mkdir(mode=0o700); sync(directory)
        identity = root.stat()
        intent = {'schema': 1, 'root': str(root), 'root_identity': [identity.st_dev, identity.st_ino],
            'path': 'README.md', 'plan_sha256': expected_plan, 'mode': stat.S_IMODE(info.st_mode),
            'before_sha256': hashlib.sha256(before).hexdigest(), 'after_sha256': hashlib.sha256(after).hexdigest(),
            'original': base64.b64encode(before).decode(), 'remote_writes': False}
        retain(folder/'intent.json', intent)
        require(reobserve()[0] == plan, 'Presentation inputs changed after durable intent')
        replace(root/'README.md', before, after, intent['mode'])
        retain(folder/'applied.json', {'status': 'applied', 'after_sha256': intent['after_sha256']})
        return {'status': 'applied', 'receipt': str(folder/'intent.json'), 'remote_writes': False}


def rollback(root, receipt):
    root = physical(root); receipt = physical(receipt)
    with locked(root) as directory:
        require(receipt.parent.parent == directory and receipt.name == 'intent.json'
                and len(receipt.parent.name) == 32 and all(c in '0123456789abcdef' for c in receipt.parent.name),
                'Rollback requires the owning retained local intent')
        value = json.loads(capture(receipt)[0]); identity = root.stat()
        require(isinstance(value, dict) and value.get('schema') == 1 and value.get('root') == str(root)
                and value.get('root_identity') == [identity.st_dev, identity.st_ino] and value.get('path') == 'README.md'
                and type(value.get('mode')) is int and 0 <= value['mode'] <= 0o777,
                'Retained README intent belongs to another consumer')
        original = base64.b64decode(value['original'], validate=True)
        require(len(original) <= MAX_BYTES and hashlib.sha256(original).hexdigest() == value.get('before_sha256'),
                'Retained original README bytes differ')
        current, _ = capture(root/'README.md'); digest = hashlib.sha256(current).hexdigest()
        require(digest in {value['before_sha256'], value['after_sha256']}, 'Preserve independently changed README before rollback')
        if digest != value['before_sha256']:
            replace(root/'README.md', current, original, value['mode'])
        marker = receipt.parent/'restored.json'
        if not marker.exists(): retain(marker, {'status': 'restored-current-bytes', 'before_sha256': value['before_sha256']})
        return {'status': 'restored-current-bytes', 'remote_writes': False,
                'scope': 'local recovery data; not provenance or a provider outcome'}
