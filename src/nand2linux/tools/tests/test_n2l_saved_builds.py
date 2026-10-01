"""Deterministic local saved-build safety and calibration; no transport opened."""
import json
import threading
import unittest
from unittest.mock import patch
from . import test_n2l_workbench as fixtures
elf = fixtures.elf
from .. import n2l_workbench as host
from ..n2l_saved_builds import SavedBuilds, CopyEstimates


class SavedTests(unittest.TestCase):
    setUp = fixtures.HostTests.setUp
    repin = fixtures.HostTests.repin

    def save(self, identifier='a'*32):
        store = SavedBuilds(self.root / 'host-builds')
        directory = store.root / identifier
        directory.mkdir(parents=True)
        (directory / 'hello.c').write_bytes(self.source.read_bytes())
        (directory / 'hello').write_bytes(elf())
        result = dict(host.validate_elf(elf()), status='validated', source=str(self.source),
                      source_sha256=host.digest(self.source.read_bytes()),
                      sdk_sha256=host.digest(self.manifest.read_bytes()), artifact=str(directory / 'hello'))
        (directory / 'result.json').write_text(json.dumps(result))
        return store, identifier, result

    def test_restart_current_selection_and_source_sdk_artifact_refusals(self):
        store, identifier, expected = self.save()
        reopened = SavedBuilds(store.root)
        self.assertEqual(reopened.validate(identifier, self.manifest), expected)
        rows = reopened.discover(self.manifest, threading.Event())
        self.assertEqual([(r['status'], r['bytes']) for r in rows], [('Ready to copy', len(elf()))])
        source = self.source.read_bytes()
        self.source.write_text('changed')
        with self.assertRaisesRegex(ValueError, 'source changed'): reopened.validate(identifier, self.manifest)
        self.assertEqual(reopened.discover(self.manifest, threading.Event())[0]['status'], 'Rebuild needed')
        self.source.write_bytes(source)
        (self.sdkroot / 'sysroot/libc').write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'): reopened.validate(identifier, self.manifest)
        self.repin()
        with self.assertRaisesRegex(ValueError, 'SDK changed'): reopened.validate(identifier, self.manifest)

    def test_tampered_snapshot_elf_metadata_and_symlink_parents(self):
        store, identifier, result = self.save()
        folder = store.root / identifier
        for name, data in [('hello', b'bad ELF'), ('hello.c', b'changed snapshot'),
                           ('result.json', json.dumps(dict(result, artifact='/removed/worktree/hello')).encode())]:
            path = folder / name
            original = path.read_bytes()
            path.write_bytes(data)
            with self.assertRaises(ValueError): store.validate(identifier, self.manifest)
            path.write_bytes(original)
            path.rename(folder / 'original')
            path.symlink_to(folder / 'original')
            with self.assertRaises(OSError): store.validate(identifier, self.manifest)
            path.unlink(); (folder / 'original').rename(path)
        folder.rename(store.root / 'original')
        folder.symlink_to(store.root / 'original', target_is_directory=True)
        with self.assertRaises(OSError): store.validate(identifier, self.manifest)

    def test_latest_valid_per_source_sdk_and_cancelled_scan(self):
        store, identifier, result = self.save()
        self.save('b'*32)
        self.assertEqual(len(store.discover(self.manifest, threading.Event())), 1)
        cancelled = threading.Event(); cancelled.set()
        with self.assertRaisesRegex(ValueError, 'cancelled'): store.discover(self.manifest, cancelled)
        for identifier in ('../a', '', 'x'*32):
            with self.assertRaises(ValueError): store.validate(identifier, self.manifest)

    def test_measured_only_comparable_bounded_eta(self):
        estimates = CopyEstimates()
        key = ('native', 115200, 8)
        self.assertIn('unavailable', estimates.estimate(key, 20000))
        estimates.completed(key, 20000, 10)
        self.assertIn('10.0–10.0s', estimates.estimate(key, 20000))
        self.assertIn('5.0–5.0s', estimates.estimate(key, 20000, 10000))
        self.assertIn('unavailable', estimates.estimate(('native', 230400, 8), 20000))
        self.assertIn('unavailable', estimates.estimate(key, 1000))
        for seconds in (0, -1, float('nan'), float('inf')): estimates.completed(key, 20000, seconds)
        self.assertEqual(len(estimates.samples), 1)
        for _ in range(30): estimates.completed(key, 20000, 10)
        self.assertEqual(len(estimates.samples), 16)


if __name__ == '__main__': unittest.main()
