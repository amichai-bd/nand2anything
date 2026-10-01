"""The exact native02 full-compile warning inventory: shape, binding and
checker behaviour. Pure Python over the tracked inventory; the preserved native
log itself is evidence in the root workdir, not a test input."""
import json
import unittest
from pathlib import Path

from src.nand2linux.tools import cached_full_warnings as checker

ROOT = Path(__file__).resolve().parents[4]
INVENTORY = ROOT / 'src/nand2linux/cfg/cached/quartus_full_warnings_native02.json'
FIRST_INVENTORY = ROOT / 'src/nand2linux/cfg/cached/quartus_full_warnings.json'
EXPECTED_COUNTS = {'10036': 29, '10037': 7, '10230': 1, '10335': 10, '10762': 3, '12125': 6, '13039': 1, '13040': 32,
                   '14284': 2, '14285': 2, '14320': 6, '15064': 1, '15610': 2, '15714': 1, '169177': 1, '21074': 1,
                   '292013': 1, '332174': 3}


def synthetic_log(inv, mutate=None):
    lines = ['Info: Version ' + inv['origin']['quartus_versions'][0]]
    subjects = list(inv['subjects'])
    if mutate:
        subjects = mutate(subjects)
    for s in subjects:
        lines.append(f'Warning ({s["code"]}): {s["message"].replace("File: src/", "File: " + inv["origin"]["stage_prefix"] + "src/")}')
    total = sum(inv['counts'].values())
    lines.append(f'Info (293000): Quartus Prime Full Compilation was successful. 0 errors, {total} warnings')
    return '\n'.join(lines) + '\n'


class Native02InventoryTests(unittest.TestCase):
    def setUp(self):
        self.inv = json.loads(INVENTORY.read_text())

    def test_population_is_exactly_109_by_code_and_order_bound(self):
        inv = self.inv
        self.assertEqual(inv['schema'], 'n2l.cached-native-full-warning-inventory.v1')
        self.assertEqual(inv['counts'], EXPECTED_COUNTS)
        self.assertEqual(sum(inv['counts'].values()), 109)
        self.assertEqual(len(inv['subjects']), 109)
        seen = {}
        for s in inv['subjects']:
            seen[str(s['code'])] = seen.get(str(s['code']), 0) + 1
            self.assertTrue(s['status'] and s['reason'], s)
        self.assertEqual(seen, EXPECTED_COUNTS)
        self.assertEqual(sum(1 for s in inv['subjects'] if s['code'] == 13040), 32)
        self.assertTrue(all('plic_read_word.c_' in s['message'] for s in inv['subjects'] if s['code'] == 13040))

    def test_origin_binds_head_snapshot_log_and_sof(self):
        o = self.inv['origin']
        self.assertEqual(o['head'], '053f9c504287e6c647ad9d8e5efb9dcc103b7c82')
        for key in ('snapshot_manifest_sha256', 'compile_log_sha256', 'sof_sha256'):
            self.assertRegex(o[key], r'^[0-9a-f]{64}$', key)
        self.assertEqual(self.inv['source_log_sha256'], o['compile_log_sha256'])
        self.assertTrue(o['stage_prefix'].endswith('/project/'))
        self.assertEqual(o['quartus_versions'], ['25.1std.0 Build 1129 10/21/2025 SC Lite Edition'])

    def test_first_full_inventory_is_unchanged(self):
        first = json.loads(FIRST_INVENTORY.read_text())
        self.assertEqual(len(first['subjects']), 91)
        self.assertEqual(sum(first['counts'].values()), 91)
        self.assertEqual(first['source_log_sha256'], 'a770365fe5a6d80c2409cda6a8df3049bb1108385e399c238f9bd421462fea3c')

    def test_checker_matches_only_the_exact_ordered_population(self):
        inv = self.inv
        good = checker.match_inventory(inv, synthetic_log(inv), returncode=0, stage_prefix=inv['origin']['stage_prefix'])
        self.assertEqual((good['status'], good['warnings']), ('EXACT_INVENTORY_MATCH_ACCEPTANCE_PENDING', 109))
        for name, mutate in {
            'one subject dropped': lambda s: s[1:],
            'one subject duplicated': lambda s: s + s[:1],
            'two subjects swapped': lambda s: [s[1], s[0]] + s[2:],
            'one message changed': lambda s: [dict(s[0], message=s[0]['message'] + ' x')] + s[1:],
            'one code changed': lambda s: [dict(s[0], code=10035)] + s[1:],
        }.items():
            with self.subTest(case=name), self.assertRaises(checker.WarningMismatch):
                checker.match_inventory(inv, synthetic_log(inv, mutate), returncode=0, stage_prefix=inv['origin']['stage_prefix'])
        with self.assertRaises(checker.WarningMismatch):
            checker.match_inventory(inv, synthetic_log(inv), returncode=1, stage_prefix=inv['origin']['stage_prefix'])
        with self.assertRaises(checker.WarningMismatch):
            checker.match_inventory(inv, synthetic_log(inv).replace('0 errors, 109 warnings', '0 errors, 110 warnings'), returncode=0, stage_prefix=inv['origin']['stage_prefix'])
        with self.assertRaises(checker.WarningMismatch):
            checker.match_inventory(inv, synthetic_log(inv) + 'Error (10170): x\n', returncode=0, stage_prefix=inv['origin']['stage_prefix'])


if __name__ == '__main__':
    unittest.main()
