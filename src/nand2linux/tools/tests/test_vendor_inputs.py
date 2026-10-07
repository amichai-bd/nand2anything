import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vendor_inputs as vendor


class VendorTests(unittest.TestCase):
    @staticmethod
    def pointer(row):
        return ('version https://git-lfs.github.com/spec/v1\n'
                f'oid sha256:{row["sha256"]}\nsize {row["bytes"]}\n')

    def fixture(self, root):
        rows = []
        cfg = vendor.software.config()
        for name in cfg['downloads']:
            path = root / 'downloads' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'fixture')
            rows.append(dict(kind='download', file='downloads/'+name,
                             output='downloads/'+name, bytes=7,
                             sha256=hashlib.sha256(b'fixture').hexdigest()))
        for kind in ('opensbi', 'buildroot'):
            path = root / (kind+'.bundle'); path.write_bytes(b'fixture')
            rows.append(dict(kind='git-bundle', file=path.name, output=kind+'-source',
                             commit=cfg[kind]['commit'], bytes=7,
                             sha256=hashlib.sha256(b'fixture').hexdigest()))
        doc = dict(schema=1, files=rows)
        (root/'manifest.json').write_text(json.dumps(doc))
        return doc

    def test_valid_manifest_and_negative_inputs(self):
        for mode in ('valid', 'missing', 'corrupt', 'pointer', 'duplicate', 'traversal',
                     'escape-source', 'wrong-pin', 'incomplete', 'bad-kind', 'bad-schema'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); doc = self.fixture(root)
                target = root/doc['files'][0]['file']
                if mode == 'missing': target.unlink()
                if mode == 'corrupt': target.write_bytes(b'corrupt')
                if mode == 'pointer': target.write_bytes(b'version https://git-lfs.github.com/spec/v1\n')
                if mode == 'duplicate': doc['files'].append(copy.deepcopy(doc['files'][0]))
                if mode == 'traversal': doc['files'][0]['output'] = '../outside'
                if mode == 'escape-source': doc['files'][0]['file'] = '../outside'
                if mode == 'wrong-pin': doc['files'][-1]['commit'] = '0'*40
                if mode == 'incomplete': doc['files'].pop()
                if mode == 'bad-kind': doc['files'][0]['kind'] = 'executable'
                if mode == 'bad-schema': doc['schema'] = 0
                (root/'manifest.json').write_text(json.dumps(doc))
                if mode == 'valid': self.assertEqual(len(vendor.verify(root)['files']),22)
                else:
                    with self.assertRaises(ValueError): vendor.verify(root)

    def test_existing_output_and_escape_never_clone(self):
        with tempfile.TemporaryDirectory(dir=vendor.software.ROOT/'workdir') as tmp:
            with patch.object(vendor, 'verify', return_value={}), patch.object(vendor.software, 'run') as run:
                with self.assertRaisesRegex(ValueError, 'fresh'): vendor.stage(Path(tmp))
                with self.assertRaises(ValueError): vendor.stage(Path('/tmp/not-project-output'))
                run.assert_not_called()

    def test_shared_objects_require_matching_pointer_and_verified_bytes(self):
        for mode in ('valid', 'missing', 'corrupt', 'wrong-oid', 'wrong-size', 'symlink', 'symlink-parent'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)/'vendor'; root.mkdir()
                doc = self.fixture(root); row = doc['files'][0]
                store = Path(tmp)/'store'; digest = row['sha256']
                obj = store/digest[:2]/digest[2:4]/digest
                obj.parent.mkdir(parents=True); obj.write_bytes(b'fixture')
                path = root/row['file']; path.write_text(self.pointer(row))
                if mode == 'missing': obj.unlink()
                if mode == 'corrupt': obj.write_bytes(b'corrupt')
                if mode == 'wrong-oid': path.write_text(self.pointer(dict(row, sha256='0'*64)))
                if mode == 'wrong-size': path.write_text(self.pointer(dict(row, bytes=8)))
                if mode == 'symlink':
                    outside = Path(tmp)/'outside'; obj.rename(outside); obj.symlink_to(outside)
                if mode == 'symlink-parent':
                    outside = Path(tmp)/'outside'; obj.parent.rename(outside); obj.parent.symlink_to(outside)
                before = path.read_bytes()
                with patch.object(vendor, 'lfs_media', return_value=store):
                    if mode == 'valid': self.assertEqual(vendor.verify(root), doc)
                    else:
                        with self.assertRaises(ValueError): vendor.verify(root)
                self.assertEqual(path.read_bytes(), before)

    def test_shared_store_location_comes_from_checkout_lfs_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for stdout, code in ((f'LocalMediaDir={tmp}/custom-store\n', 0),
                                 ('LocalMediaDir=relative\n', 0), ('', 0), ('', 1)):
                with self.subTest(stdout=stdout, code=code), patch.object(
                        vendor.subprocess, 'run', return_value=subprocess.CompletedProcess(
                            [], code, stdout, '')) as run:
                    if stdout.startswith('LocalMediaDir=/') and code == 0:
                        self.assertEqual(vendor.lfs_media(root), root/'custom-store')
                    else:
                        with self.assertRaisesRegex(ValueError, 'shared LFS store'): vendor.lfs_media(root)
                    self.assertEqual(run.call_args.args[0], ['git', '-C', str(root), 'lfs', 'env'])
                    self.assertEqual(run.call_args.kwargs['timeout'], 10)

    def test_stage_recreates_the_release_tag_from_a_tagless_bundle(self):
        with tempfile.TemporaryDirectory(dir=vendor.software.ROOT/'workdir') as tmp:
            tmp = Path(tmp); upstream = tmp/'upstream'; upstream.mkdir()
            git = ['git', '-C', str(upstream), '-c', 'user.name=t', '-c', 'user.email=t@t']
            vendor.software.run(git[:3] + ['init', '-q'])
            (upstream/'Makefile').write_text('all:\n')
            vendor.software.run(git + ['add', 'Makefile'])
            vendor.software.run(git + ['commit', '-q', '-m', 'release'])
            commit = vendor.software.run(git[:3] + ['rev-parse', 'HEAD']).strip()
            vendored = tmp/'third_party'; vendored.mkdir()
            vendor.software.run(git[:3] + ['bundle', 'create', '-q', str(vendored/'opensbi.bundle'), 'HEAD'])
            self.assertNotIn('refs/tags', vendor.software.run(['git', 'bundle', 'list-heads', str(vendored/'opensbi.bundle')]))
            bundle = vendored/'opensbi.bundle'
            row = dict(kind='git-bundle', file='opensbi.bundle', output='opensbi-source', commit=commit,
                       bytes=bundle.stat().st_size, sha256=vendor.software.sha(bundle))
            store = tmp/'store'; digest = row['sha256']
            obj = store/digest[:2]/digest[2:4]/digest
            obj.parent.mkdir(parents=True); bundle.rename(obj)
            bundle.write_text(self.pointer(row))
            download = vendored/'download'; download.write_bytes(b'fixture')
            download_row = dict(kind='download', file='download', output='downloads/file', bytes=7,
                                sha256=hashlib.sha256(b'fixture').hexdigest())
            download_obj = store/download_row['sha256'][:2]/download_row['sha256'][2:4]/download_row['sha256']
            download_obj.parent.mkdir(parents=True); download.rename(download_obj)
            download.write_text(self.pointer(download_row))
            manifest = dict(schema=1, files=[row, download_row])
            cfg = dict(opensbi=dict(commit=commit, tag='v1.3.1'),
                       buildroot=dict(commit=commit, inputs_sha256='x'))
            with patch.object(vendor, 'VENDOR', vendored), patch.object(vendor, 'verify', return_value=manifest), \
                    patch.object(vendor, 'lfs_media', return_value=store), \
                    patch.object(vendor.software, 'config', return_value=cfg), \
                    patch.object(vendor.software, 'check_pinned_source') as check:
                vendor.stage(tmp/'out')
            source = tmp/'out/opensbi-source'
            self.assertEqual((tmp/'out/downloads/file').read_bytes(), b'fixture')
            self.assertEqual(bundle.read_text(), self.pointer(row))
            check.assert_called_once()
            self.assertEqual(vendor.software.run(['git', '-C', str(source), 'describe']).strip(), 'v1.3.1')
            self.assertEqual(vendor.software.run(['git', '-C', str(source), 'cat-file', '-t', 'v1.3.1']).strip(), 'tag')
            self.assertEqual(vendor.software.run(['git', '-C', str(source), 'rev-parse', 'v1.3.1^{commit}']).strip(), commit)
            with self.assertRaisesRegex(ValueError, 'unexpected release tag'):
                vendor.tag_release(source, commit, '--force')


if __name__ == '__main__': unittest.main()
