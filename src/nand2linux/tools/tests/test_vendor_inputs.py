import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vendor_inputs as vendor


class VendorTests(unittest.TestCase):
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


if __name__ == '__main__': unittest.main()
