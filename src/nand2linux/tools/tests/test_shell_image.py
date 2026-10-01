"""Offline rejection of wrong shell artifacts and incompatible device trees."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
from src.nand2linux.dv.platform import shell_image


def fdt(clock=25_000_000):
    # Independent minimal FDT wire fixture: root -> cpus -> timebase property.
    body = (struct.pack('>I', 1) + bytes(4) + struct.pack('>I', 1) + b'cpus\0\0\0\0'
            + struct.pack('>4I', 3, 4, 0, clock) + struct.pack('>3I', 2, 2, 9))
    names = b'timebase-frequency\0'
    return (struct.pack('>10I', 0xd00dfeed, 56 + len(body) + len(names), 56,
                        56 + len(body), 40, 17, 16, 0, len(names), len(body))
            + bytes(16) + body + names)


class ShellImageTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[4] / 'workdir/unit-tests'
        root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.pins = {'clock_hz': 25_000_000, 'dtb_properties': {'/cpus/timebase-frequency': [25_000_000]}}
        blobs = {'memory.hex': b'@0\n00000013\n', 'nand2linux.dtb': fdt()}
        self.pins['memory_sha256'] = hashlib.sha256(blobs['memory.hex']).hexdigest()
        blobs['manifest.json'] = json.dumps({'clock_hz': 25_000_000, 'memory_sha256': self.pins['memory_sha256']}).encode()
        for name, key in [('memory.hex', 'memory_sha256'), ('manifest.json', 'manifest_sha256'), ('nand2linux.dtb', 'dtb_sha256')]:
            (self.path / name).write_bytes(blobs[name])
            self.pins[key] = hashlib.sha256(blobs[name]).hexdigest()
        self.contract = self.path / 'contract.json'
        self.contract.write_text(json.dumps(self.pins))
        patcher = patch.object(shell_image, 'CONTRACT', self.contract)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_good_and_each_missing_or_changed_input(self):
        self.assertEqual(shell_image.checked_image(self.path)[1]['clock_hz'], 25_000_000)
        for name in ('manifest.json', 'memory.hex', 'nand2linux.dtb'):
            path = self.path / name
            original = path.read_bytes()
            for changed in (None, original + b'!'):
                with self.subTest(name=name, missing=changed is None):
                    if changed is None:
                        path.unlink()
                    else:
                        path.write_bytes(changed)
                    with self.assertRaises(ValueError):
                        shell_image.checked_image(self.path)
                    path.write_bytes(original)

    def test_explicit_absolute_inputs_and_symlink_rejection(self):
        for name in (None, '', 'relative/images'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                shell_image.checked_image(name)
        path = self.path / 'memory.hex'
        path.rename(self.path / 'original.hex')
        path.symlink_to('original.hex')
        with self.assertRaisesRegex(ValueError, 'nonregular'):
            shell_image.checked_image(self.path)

    def test_board_clock_and_wrong_or_missing_properties_rejected(self):
        shell_image.check_dtb(fdt(), self.pins['dtb_properties'])
        for data, expected in [(fdt(12_500_000), self.pins['dtb_properties']),
                               (fdt(200_000_000), self.pins['dtb_properties']),
                               (fdt(), {'/memory@80000000/reg': [0x80000000, 0x4000000]})]:
            with self.assertRaisesRegex(ValueError, 'fixture mismatch'):
                shell_image.check_dtb(data, expected)

    def test_matching_file_pins_do_not_override_manifest_or_dtb_contract(self):
        # Even a self-consistent external manifest is not fixture compatibility.
        for name, key, contents, message in (
            ('manifest.json', 'manifest_sha256', json.dumps({'clock_hz': 12_500_000,
             'memory_sha256': self.pins['memory_sha256']}).encode(), 'manifest clock'),
            ('nand2linux.dtb', 'dtb_sha256', fdt(12_500_000), 'DTB fixture')):
            path = self.path / name
            original = path.read_bytes()
            previous = self.pins[key]
            path.write_bytes(contents)
            self.pins[key] = hashlib.sha256(contents).hexdigest()
            self.contract.write_text(json.dumps(self.pins))
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, message):
                shell_image.checked_image(self.path)
            path.write_bytes(original)
            self.pins[key] = previous
            self.contract.write_text(json.dumps(self.pins))

    def test_truncated_and_bad_offset_dtb_rejected(self):
        good = fdt()
        bad_offset = bytearray(good)
        struct.pack_into('>I', bad_offset, 8, len(good) + 1)
        for data in (b'', good[:39], good[:-1], b'BAD!' + good[4:], bad_offset):
            with self.assertRaises(ValueError):
                shell_image.dtb_properties(data)

    def test_registry_contract_and_obligations(self):
        root = Path(__file__).resolve().parents[4]
        cfg = root / 'src/nand2linux/cfg'
        pins = json.loads((cfg / 'shell_image.json').read_text())
        targets = json.loads((cfg / 'targets.json').read_text())['targets']
        target = targets['n2l_linux_shell']
        for key in ('clock_hz', 'max_cycles', 'timeout_seconds'):
            self.assertEqual(target[key], pins[key])
        self.assertEqual(target['sources'], targets['n2l_halt_regression']['sources'])
        self.assertEqual(target['testcase'], 'canonical_filesystem_shell')
        obligations = json.loads((cfg / 'consolidation_map.json').read_text())['obligations']
        row = next(row for row in obligations if row['target'] == 'linux-shell')
        self.assertEqual(row['status'], 'covered')
        self.assertIn('N2L1 ROM/loader-to-Linux', row['canonical_successor'])
        self.assertEqual({e['commit'][:7] for e in row['retained_evidence']}, {'5242fb0','7773c30'})
        self.assertIn('not physical proof', row['canonical_successor'])
        self.assertIn('later integrated-head execution', row['dependency_before_deletion'])

    def test_image_addresses_match_canonical_map_not_board_clock(self):
        from src.nand2linux.tools.tests.test_memory_map_consumers import load_map
        root = Path(__file__).resolve().parents[4]
        pins = json.loads((root / 'src/nand2linux/cfg/shell_image.json').read_text())
        regions = {r['name']: r for r in load_map()[0]['regions']}
        for name, prop in [('ram', '/memory@80000000/reg'),
                           ('clint', '/soc/clint@2000000/reg'),
                           ('plic', '/soc/interrupt-controller@c000000/reg'),
                           ('uart16550', '/soc/serial@10000000/reg')]:
            self.assertEqual(pins['dtb_properties'][prop], [regions[name]['base'], regions[name]['size']])
