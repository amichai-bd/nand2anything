"""The exact warning inventory of the current JTAG keyboard + 2 Mbaud-only DMA fit (fit08): every one of the 109 occurrences has its own
reviewed disposition, bound to the recorded source head; the native log itself is retained
evidence, not a test input."""
import hashlib
import json
import subprocess
import unittest
from pathlib import Path

from src.nand2linux.tools import cached_full_warnings as checker
from src.nand2linux.tools.tests.test_cached_full_warnings_native02 import synthetic_log

ROOT = Path(__file__).resolve().parents[4]
INVENTORY = ROOT / 'src/nand2linux/cfg/cached/quartus_full_warnings_jtag.json'
NATIVE02 = ROOT / 'src/nand2linux/cfg/cached/quartus_full_warnings_native02.json'
EXPECTED_COUNTS = {'10036': 15, '10037': 9, '10230': 1, '10335': 10, '10762': 5, '12090': 1, '12125': 11, '12241': 1,
                   '13039': 1, '13040': 32, '14284': 2, '14285': 2, '14320': 6, '15064': 1, '15714': 1,
                   '169177': 1, '276020': 7, '292013': 1, '332174': 2}


class JtagWarningInventoryTests(unittest.TestCase):
    def setUp(self):
        self.inv = json.loads(INVENTORY.read_text())

    def test_every_occurrence_has_its_own_disposition(self):
        inv = self.inv
        self.assertEqual(inv['schema'], 'n2l.cached-native-full-warning-inventory.v1')
        self.assertEqual(inv['counts'], EXPECTED_COUNTS)
        self.assertEqual(len(inv['subjects']), sum(EXPECTED_COUNTS.values()))
        self.assertEqual(len(inv['subjects']), 109)
        # The synthesis-only SDC guard removed both map 128011 physical-synthesis skips.
        self.assertFalse(any(s['code'] == 128011 for s in inv['subjects']))
        for s in inv['subjects']:
            self.assertEqual(s['count'], 1, s)
            self.assertTrue(s['status'].startswith('EXACT_') and len(s['reason']) > 40, s)
            self.assertNotIn('PENDING', s['reason'], s)
        # A disposition names its subject rather than a code-wide waiver where subjects differ.
        by_object = [s for s in inv['subjects'] if s['code'] == 10036]
        self.assertEqual({s['status'] for s in by_object}, {'EXACT_UNUSED_SINK', 'EXACT_ASSERTION_WITNESS'})
        self.assertTrue(all('assertion at line' in s['reason'] for s in by_object if s['status'] == 'EXACT_ASSERTION_WITNESS'))

    def test_origin_binds_head_snapshot_log_and_sof(self):
        o = self.inv['origin']
        self.assertEqual(o['head'], 'c199e33cc81d0575f0f3c6f378e5d7b4d96a1ae8')
        self.assertEqual(o['snapshot_manifest_sha256'], '66d59db9894ac9d0f74acc00ab167f64c1f8f0b6ab9438196f58618218382d54')
        self.assertEqual(o['compile_log_sha256'], '4d816614cb33ee859c54c6395583106e7132ca645ef6eab52655720c2efd037c')
        self.assertEqual(o['sof_sha256'], '1cf6b6edbbdf11805d35afa2205c1e79fffd63908d9d15e7e23e691249eaff96')
        self.assertEqual(self.inv['source_log_sha256'], o['compile_log_sha256'])
        self.assertEqual(o['quartus_versions'], ['25.1std.0 Build 1129 10/21/2025 SC Lite Edition'])

    def test_source_bound_subjects_match_the_recorded_head(self):
        head, blobs = self.inv['origin']['head'], {}
        bound = [s for s in self.inv['subjects'] if 'path' in s]
        self.assertEqual(len(bound), 40)
        for s in bound:
            if s['path'] not in blobs:
                blobs[s['path']] = subprocess.run(['git', 'show', f'{head}:{s["path"]}'], cwd=ROOT,
                                                  capture_output=True, check=True).stdout
            data = blobs[s['path']]
            self.assertEqual(hashlib.sha256(data).hexdigest(), s['source_sha256'], s['path'])
            self.assertEqual(data.decode().splitlines()[s['line'] - 1], s['source_line'], (s['path'], s['line']))

    def test_checker_matches_only_the_exact_ordered_population(self):
        inv, prefix = self.inv, self.inv['origin']['stage_prefix']
        good = checker.match_inventory(inv, synthetic_log(inv), returncode=0, stage_prefix=prefix)
        self.assertEqual(good['warnings'], 109)
        for name, mutate in {
            'dropped': lambda s: s[1:],
            'duplicated': lambda s: s + s[:1],
            'reordered': lambda s: [s[1], s[0]] + s[2:],
            'reintroduced 128011': lambda s: s + [dict(s[-1], code=128011, message='Physical synthesis is skipping optimizations because it could not initialize the timing netlist')],
        }.items():
            with self.subTest(case=name), self.assertRaises(checker.WarningMismatch):
                checker.match_inventory(inv, synthetic_log(inv, mutate), returncode=0, stage_prefix=prefix)
        # The earlier native02 inventory does not certify this fit.
        with self.assertRaises(checker.WarningMismatch):
            checker.match_inventory(json.loads(NATIVE02.read_text()), synthetic_log(inv), returncode=0, stage_prefix=prefix)


if __name__ == '__main__':
    unittest.main()
