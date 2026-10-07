"""Unit tests of the offline TLB sweep model (src/nand2linux/tools/perf_models/n2l_tlb_sweep.py)."""
import struct
import unittest

from src.nand2linux.tools.n2l_perf_trace import EVENT_TYPES, decode
from src.nand2linux.tools.perf_models import n2l_tlb_sweep as sweep


def record(kind, ident, address, aux=0, phase=1, cycle=0):
    return struct.pack('<IIII', cycle, (EVENT_TYPES.index(kind) << 24) | (phase << 20) | ident, address, aux)


def ref(side, vpn, hit=False, mega=False, phase=1):
    return ('ref', side, vpn, phase, hit, mega)


class RecordTest(unittest.TestCase):
    def test_trace_records_decode(self):
        data = (record('tlb_ref', 0b0111, 0x80400000) + record('tlb_fill', 0b101, 0x00012000, aux=0x345) +
                record('tlb_flush', 1, 0x00012345, 0) + record('ic_hit', 0, 0))
        stream = sweep.tlb_records(decode(data))
        self.assertEqual(stream, [('ref', 'd', 0x80400, 1, True, True), ('fill', 'd', 0x12, 1, False, True),
                                  ('flush', 'sfence_addr', 0x12345, 0, 1)])


class ModelTest(unittest.TestCase):
    def test_round_robin_matches_rtl_victim_order(self):
        tlb = sweep.ModelTlb(2, 'rr')
        self.assertEqual([tlb.lookup(k) for k in 'abab'], [False, False, True, True])
        self.assertFalse(tlb.lookup('c'))       # pointer 0: evicts a
        self.assertTrue(tlb.lookup('b'))
        self.assertFalse(tlb.lookup('a'))       # pointer 1: evicts b
        tlb.drop('c')
        self.assertFalse(tlb.lookup('d'))       # the lowest invalid entry first
        self.assertTrue(tlb.lookup('a'))

    def test_lru_keeps_the_recent_page(self):
        tlb = sweep.ModelTlb(2, 'lru')
        self.assertEqual([tlb.lookup(k) for k in 'abac'], [False, False, True, False])
        self.assertTrue(tlb.lookup('a'))
        self.assertFalse(tlb.lookup('b'))

    def test_megapage_region_is_one_entry(self):
        stream = [ref('d', 0x80400, hit=True, mega=True), ref('d', 0x80401), ref('d', 0x80402)]
        misses = sweep.replay([stream], 8, 'rr', 'full')
        self.assertEqual(misses['d'], {1: 1})

    def test_kernel_mega_mapping_covers_the_linear_map(self):
        kernel = [ref('d', 0xC0000 + k) for k in range(16)] + [ref('d', 0x10000 + k) for k in range(2)]
        self.assertEqual(sweep.replay([kernel], 8, 'rr', 'full', 'as_run')['d'][1], 18)
        self.assertEqual(sweep.replay([kernel], 8, 'rr', 'full', 'kernel_mega')['d'][1], 3)

    def test_flush_rules(self):
        stream = [('fill', 'd', 0x10, 1, False, True), ref('d', 0x10), ref('d', 0x11),
                  ('flush', 'satp_write', 0, 0, 1), ref('d', 0x10), ref('d', 0x11),
                  ('flush', 'sfence_addr', 0x11000, 0, 1), ref('d', 0x10), ref('d', 0x11),
                  ('flush', 'sfence_asid', 0, 1, 1), ref('d', 0x10), ref('d', 0x11)]
        full = sweep.replay([stream], 8, 'lru', 'full')['d'][1]
        selective = sweep.replay([stream], 8, 'lru', 'selective')['d'][1]
        self.assertEqual(full, 8)
        # cold 2; satp keeps both; addr drops 0x11; asid keeps the global 0x10
        self.assertEqual(selective, 4)

    def test_sweep_is_relative_to_the_rtl_configuration(self):
        stream = [ref('i', p, phase=ph) for ph in (15, 1) for p in [1, 2, 3] * 3]
        result = sweep.sweep([stream], {'i': 10.0, 'd': 5.0}, instret=1000, cpi=2.0, entries=(2, 8),
                             policies=('rr',), flushes=('full',), mappings=('as_run',))
        rows = {r['entries']: r for r in result['rows']}
        self.assertEqual(rows[8]['delta_cpi'], 0.0)
        self.assertEqual(rows[2]['misses']['i'], 9)      # warmup misses never count
        self.assertAlmostEqual(rows[2]['delta_cpi'], 9 * 10.0 / 1000)
        self.assertLess(rows[2]['ipc_gain'], 0)


if __name__ == '__main__':
    unittest.main()
