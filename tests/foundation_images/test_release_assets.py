"""Exercise acknowledged release creation and immutable asset recovery."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import mapping, release_assets


class Provider:
    def __init__(self, request, *, existing=False):
        self.request = request; self.tag = mapping.release_tag(request['version'])
        self.ref = 'refs/tags/' + self.tag; self.has_tag = existing; self.assets = []
        self.release = {'id': 42, 'tag_name': self.tag, 'target_commitish': request['source_revision'],
                        'draft': False, 'prerelease': False} if existing else None
        self.writes = []; self.release_delay = 0; self.asset_delay = 0

    def read(self, path):
        if path.startswith('/git/matching-refs/'):
            return [{'ref': self.ref, 'object': {'type': 'commit', 'sha': self.request['source_revision']}}] if self.has_tag else []
        if path.startswith('/releases?'):
            return [self.release] if self.release else []
        if path == '/releases/42':
            if self.release_delay:
                self.release_delay -= 1; raise ValueError('not visible yet')
            return self.release
        if path.startswith('/releases/42/assets?'):
            if self.asset_delay:
                self.asset_delay -= 1; return []
            return list(self.assets)
        raise AssertionError(path)

    def write(self, action, value):
        self.writes.append((action, value))
        if action == 'create-tag':
            self.has_tag = True
            return {'ref': self.ref, 'object': {'type': 'commit', 'sha': value['sha']}}
        if action == 'create-release':
            self.release = {'id': 42, **value}; self.release_delay = 2
            return dict(self.release)
        if action == 'upload-asset':
            body = Path(value['path']).read_bytes()
            self.assets.append({'id': len(self.assets) + 1, 'name': value['name'], 'size': len(body),
                                'digest': 'sha256:' + hashlib.sha256(body).hexdigest()})
            self.asset_delay = 1
            return None
        raise AssertionError(action)


class ReleaseAssetsTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'artifacts/foundation-images/release-assets-controls'
        parent.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=parent); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.request = {'repository': 'bijux/bijux-std', 'version': '0.1.0', 'release_tag': 'v0.1.0',
                        'source_revision': 'a' * 40, 'image_digest': 'sha256:' + 'b' * 64}
        self.subject = b'{"subject":"mapping"}'; self.bundle = b'{"bundle":"signature"}'

    def publish(self, provider, **kwargs):
        return release_assets.publish(self.request, self.subject, self.bundle, run=7, attempt=2,
            output=self.root / 'assets', read=provider.read, write=provider.write, fresh=lambda: True,
            sleep=lambda _: None, **kwargs)

    def test_create_acknowledgement_is_used_when_catalogue_lags(self):
        provider = Provider(self.request)
        result = self.publish(provider)
        self.assertEqual(result['status'], 'published')
        self.assertEqual(result['release_id'], 42)
        self.assertEqual([action for action, _ in provider.writes],
                         ['create-tag', 'create-release', 'upload-asset', 'upload-asset'])
        self.assertFalse(result['old_assets_replaced'])

    def test_recovery_reuses_identical_assets_without_writes(self):
        provider = Provider(self.request, existing=True)
        for name, body in zip(mapping.asset_names('0.1.0', run=7, attempt=2).values(), (self.subject, self.bundle)):
            provider.assets.append({'id': len(provider.assets) + 1, 'name': name, 'size': len(body),
                                    'digest': 'sha256:' + hashlib.sha256(body).hexdigest()})
        result = self.publish(provider, expected_release_id=42, allow_create=False)
        self.assertEqual(result['status'], 'published'); self.assertEqual(provider.writes, [])

    def test_conflicting_asset_never_overwrites(self):
        provider = Provider(self.request, existing=True)
        provider.assets = [{'id': 1, 'name': mapping.asset_names('0.1.0', run=7, attempt=2)['mapping'],
                            'size': len(self.subject), 'digest': 'sha256:' + '0' * 64}]
        with self.assertRaisesRegex(ValueError, 'different or unverified'):
            self.publish(provider, expected_release_id=42, allow_create=False)
        self.assertEqual(provider.writes, [])

    def test_existing_wrong_release_or_missing_tag_refuses(self):
        for change in ('wrong-id', 'missing-tag'):
            with self.subTest(change=change):
                provider = Provider(self.request, existing=True)
                if change == 'missing-tag': provider.has_tag = False
                with self.assertRaises(ValueError):
                    self.publish(provider, expected_release_id=43 if change == 'wrong-id' else 42, allow_create=False)
                self.assertEqual(provider.writes, [])

    def test_unconfirmed_upload_is_never_replayed(self):
        provider = Provider(self.request, existing=True)
        original = provider.write
        def uncertain(action, value):
            if action == 'upload-asset':
                provider.writes.append((action, value)); return None
            return original(action, value)
        provider.write = uncertain
        with self.assertRaisesRegex(ValueError, 'unconfirmed'):
            self.publish(provider, expected_release_id=42, allow_create=False)
        self.assertEqual([action for action, _ in provider.writes], ['upload-asset'])

    def test_stale_claim_cannot_create_or_upload(self):
        provider = Provider(self.request, existing=True)
        with self.assertRaisesRegex(ValueError, 'current release claim'):
            release_assets.publish(self.request, self.subject, self.bundle, run=7, attempt=2,
                output=self.root / 'assets', read=provider.read, write=provider.write,
                fresh=lambda: False, sleep=lambda _: None, expected_release_id=42, allow_create=False)
        self.assertEqual(provider.writes, [])

    def test_unconfirmed_release_create_is_not_repeated(self):
        provider = Provider(self.request)
        original = provider.write
        def lost_ack(action, value):
            if action == 'create-release':
                provider.writes.append((action, value)); return None
            return original(action, value)
        provider.write = lost_ack
        with self.assertRaisesRegex(ValueError, 'release identity'):
            self.publish(provider)
        self.assertEqual([action for action, _ in provider.writes], ['create-tag', 'create-release'])

    def test_release_or_asset_changes_during_freshness_refuse_before_upload(self):
        for change in ('missing-tag', 'private-release', 'conflicting-asset'):
            with self.subTest(change=change):
                provider = Provider(self.request, existing=True)
                def fresh():
                    if change == 'missing-tag': provider.has_tag = False
                    elif change == 'private-release': provider.release['draft'] = True
                    else:
                        provider.assets.append({'id': 1, 'name': mapping.asset_names('0.1.0', run=7, attempt=2)['mapping'],
                                                'size': len(self.subject), 'digest': 'sha256:' + '0' * 64})
                    return True
                with self.assertRaises(ValueError):
                    release_assets.publish(self.request, self.subject, self.bundle, run=7, attempt=2,
                        output=self.root / change, read=provider.read, write=provider.write, fresh=fresh,
                        sleep=lambda _: None, expected_release_id=42, allow_create=False)
                self.assertEqual(provider.writes, [])

    def test_identical_asset_appearing_during_freshness_is_reused(self):
        provider = Provider(self.request, existing=True)
        observed = []
        def fresh():
            if not observed:
                provider.assets.append({'id': 1, 'name': mapping.asset_names('0.1.0', run=7, attempt=2)['mapping'],
                    'size': len(self.subject), 'digest': 'sha256:' + hashlib.sha256(self.subject).hexdigest()})
            observed.append(True)
            return True
        result = release_assets.publish(self.request, self.subject, self.bundle, run=7, attempt=2,
            output=self.root / 'assets', read=provider.read, write=provider.write, fresh=fresh,
            sleep=lambda _: None, expected_release_id=42, allow_create=False)
        self.assertEqual(result['status'], 'published')
        self.assertEqual([row[1]['name'] for row in provider.writes],
                         [mapping.asset_names('0.1.0', run=7, attempt=2)['bundle']])


if __name__ == '__main__':
    unittest.main()
