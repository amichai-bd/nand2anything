"""Host checks for the 25 MHz shell image assembler (synthetic inputs, real dtc)."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from . import shell_assemble as sa
from .shell_image import dtb_properties

DTC = os.environ.get('DTC') or shutil.which('dtc') or 'dtc'


def record(directory, name, files):
    artifacts = {key: dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                 for key, (_, data) in files.items()}
    for _, (filename, data) in files.items():
        (directory / filename).write_bytes(data)
    (directory / name).write_text(json.dumps(dict(artifacts=artifacts)))


@unittest.skipUnless(shutil.which(DTC), 'dtc not installed (set DTC or PATH)')
class Assemble(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.buildroot, self.opensbi = self.root / 'br', self.root / 'sbi'
        self.buildroot.mkdir(); self.opensbi.mkdir()
        record(self.buildroot, 'manifest.json', {'image': ('Image', bytes(range(256)) * 3)})
        record(self.opensbi, 'build.json', {'bin': ('fw_jump.bin', b'\x13\x00\x00\x00' * 5 + b'\x01')})

    def test_layout_stub_manifest_and_dtb_contract(self):
        result = sa.assemble(self.buildroot, self.opensbi, self.root / 'out', DTC)
        out = self.root / 'out'
        manifest = json.loads((out / 'manifest.json').read_text())
        self.assertEqual(manifest['clock_hz'], 25_000_000)
        self.assertEqual(manifest['memory_sha256'], hashlib.sha256((out / 'memory.hex').read_bytes()).hexdigest())
        self.assertEqual([(c['file'], hex(c['address'])) for c in manifest['components']],
                         [('reset_stub', '0x80000000'), ('fw_jump.bin', '0x80200000'),
                          ('Image', '0x80400000'), ('nand2linux.dtb', '0x83ff0000')])
        lines = (out / 'memory.hex').read_text().split()
        self.assertEqual(lines[:5], ['@0', 'f1402573', '83ff05b7', '802002b7', '00028067'])
        self.assertIn('@80000', lines)                       # firmware word index
        self.assertEqual(lines[lines.index('@80000') + 6], '00000001')  # tail padded to a word
        props = dtb_properties((out / 'nand2linux.dtb').read_bytes())
        self.assertEqual(props['/cpus/timebase-frequency'], (25_000_000).to_bytes(4, 'big'))
        self.assertEqual(result['dtb_sha256'], hashlib.sha256((out / 'nand2linux.dtb').read_bytes()).hexdigest())

    def test_rejects_tampered_input_existing_output_and_ambiguous_dts(self):
        (self.buildroot / 'Image').write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'does not match'):
            sa.assemble(self.buildroot, self.opensbi, self.root / 'out', DTC)
        (self.root / 'exists').mkdir()
        with self.assertRaisesRegex(ValueError, 'must not exist'):
            sa.assemble(self.buildroot, self.opensbi, self.root / 'exists', DTC)
        text = sa.DTS.read_text()
        for old, _ in sa.SUBSTITUTIONS:
            with self.subTest(old=old), self.assertRaisesRegex(ValueError, 'not unique'):
                sa.simulation_dts(text.replace(old, ''))


if __name__ == '__main__':
    unittest.main()
