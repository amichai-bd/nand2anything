"""Host adversaries for the public architectural epoch oracle and finite matrix."""
import json
from pathlib import Path
import unittest
from src.nand2linux.dv.memory.mmu_epoch_oracle import (
    CASES, FIELDS, FRESH_PA, OLD_PA, ROOT_ADDRESS, LEAF_ADDRESS,
    cancelled, fresh_result, request)

ROOT = Path(__file__).resolve().parents[4]


class EpochOracle(unittest.TestCase):
    def test_drop_rejects_each_stale_fault_result_or_request(self):
        sample = dict.fromkeys(FIELDS, 0)
        cancelled(sample)
        for field in ('result_valid', 'page_fault', 'access_fault', 'fetch_ready',
                      'fetch_page_fault', 'fetch_access_fault', 'busy', 'request_valid'):
            with self.subTest(field=field), self.assertRaises(AssertionError):
                cancelled(dict(sample, **{field: 1}))

    def test_fresh_cannot_be_old_translation_or_wrong_side(self):
        for fetch in (False, True):
            sample = dict.fromkeys(FIELDS, 0)
            valid = 'fetch_ready' if fetch else 'result_valid'
            address = 'fetch_address' if fetch else 'data_address'
            sample.update({valid: 1, address: FRESH_PA})
            fresh_result(sample, fetch)
            for field, value in [(address, OLD_PA), (valid, 0), ('request_valid', 1),
                                 ('page_fault', 1), ('fetch_access_fault', 1)]:
                with self.subTest(fetch=fetch, field=field), self.assertRaises(AssertionError):
                    fresh_result(dict(sample, **{field: value}), fetch)

    def test_request_addresses_and_missing_duplicate_epoch_matrix(self):
        self.assertEqual((ROOT_ADDRESS, LEAF_ADDRESS), (0x80004c00, 0x80006014))
        for address in (ROOT_ADDRESS, LEAF_ADDRESS):
            request({'request_valid': 1, 'request_address': address}, address)
            for sample in ({'request_valid': 0, 'request_address': address},
                           {'request_valid': 1, 'request_address': address ^ 4}):
                with self.assertRaises(AssertionError): request(sample, address)
        self.assertEqual(len(CASES), 36)
        self.assertEqual(len(set(CASES)), 36)
        for fetch in (False, True):
            for level in (0, 1):
                self.assertEqual({c for f, l, c, _ in CASES if f == fetch and l == level},
                                 {'retry', 'flush', 'flush_fill', 'rst', 'redirect'} if fetch
                                 else {'retry', 'flush', 'flush_fill', 'rst'})
        # a decode cycle after each registered PTE: +1 per pointer, +1 per fresh leaf;
        # flush_fill waits one more cycle for the stale PTE's decode
        self.assertEqual(sum(16 + 2 * (level == 0) + (cancel == 'flush_fill')
                             for _, level, cancel, _ in CASES), 620)

    def test_registry_and_passive_fixture_boundary(self):
        targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        t = targets['n2l_mmu_epoch']
        self.assertEqual((t['clock_hz'], t['max_cycles'], t['timeout_seconds'], t['default_seed']),
                         (25000000, 800, 60, 102))
        self.assertEqual(t['sources'], ['src/nand2linux/dv/memory/n2l_mmu_epoch_lint.v',
            'src/nand2linux/rtl/core/n2l_pkg.sv',
            'src/nand2linux/rtl/ls/n2l_tlb.sv', 'src/nand2linux/rtl/ls/n2l_mmu.sv',
            'src/nand2linux/dv/memory/n2l_mmu_epoch_fixture.sv'])
        text = (ROOT/t['sources'][-1]).read_text()
        self.assertNotIn('.backend_wait', text)
        self.assertNotIn('u_mmu.', text)
        self.assertIn('.mmu_pte_retry_Q102H(retry)', text)
        # the data walk starts like a replayed load/store miss (VIPT)
        self.assertIn('.replay_walk_req(start_data)', text)
        self.assertIn('data_slot_Q102H:1\'b0', text)


if __name__ == '__main__': unittest.main()
