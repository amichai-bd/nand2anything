"""Source/oracle adversaries; no HDL or internal reset-stage observation."""
import copy
import json
from pathlib import Path
import unittest
from .reset_sync_contract import expected, check, schedule, MAX_CYCLES


class ResetSyncContractTests(unittest.TestCase):
    def test_positive_and_all_observations_required(self):
        rows = expected()
        self.assertEqual(check(rows)['completed_releases'], 2)
        for i in range(len(rows)):
            for key in rows[i]:
                bad = copy.deepcopy(rows)
                bad[i][key] ^= 1
                with self.assertRaises(AssertionError): check(bad)

    def test_missing_duplicate_reordered(self):
        rows = expected()
        for bad in (rows[:-1], rows+rows[-1:], rows[::-1]):
            with self.assertRaises(AssertionError): check(bad)

    def test_wrong_release_and_synchronous_only_assertion(self):
        for ns in (8, 101, 141, 152, 192, 221, 261):
            bad = expected()
            row = next(r for r in bad if r['ns']==ns)
            row['rst'] ^= 1
            with self.assertRaises(AssertionError): check(bad)

    def test_exact_public_target_contract(self):
        root = Path(__file__).resolve().parents[4]
        path = 'src/nand2linux/cfg/targets.json'
        targets = json.loads((root/path).read_text())['targets']
        self.assertEqual(targets['n2l_reset_sync_contract'], {
            'kind': 'cocotb',
            'description': 'Current reset synchronizer public async assertion and exact two-edge release',
            'top': 'n2l_reset_sync',
            'sources': ['src/nand2linux/rtl/other/n2l_reset_sync.sv'],
            'clock_hz': 25000000, 'timeout_seconds': 60, 'timescale': '1ns/1ps',
            'test_module': 'src.nand2linux.dv.reset.test_reset_sync',
            'testcase': 'asynchronous_assert_synchronous_release',
            'default_seed': 102, 'max_cycles': 10,
        })
        self.assertLess(max(t for t,_ in schedule())+1, MAX_CYCLES*40)
        self.assertTrue(all(set(changes) <= {'clk','async_reset'} for _,changes in schedule()))
