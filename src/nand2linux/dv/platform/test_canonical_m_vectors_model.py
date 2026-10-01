"""Fast matrix preservation, arithmetic and actual sampler adversaries."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import random
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import canonical_m_vectors as m
from .machine_model import Machine
from src.nand2doom.dv.core.rv32im_model import encode_j, encode_r, load_immediate


def raw(event):
    return dict(pc=event.pc, instruction=event.instruction, rf_write_en=event.rd_write,
                rf_rd=event.rd_address, rf_data=event.rd_write_data,
                mem_valid=0, csr_valid=0, trap=0, priv=3)


class Matrix(unittest.TestCase):
    def test_retained_matrix_words_and_full_tuple_preserved(self):
        boundary = [0, 1, 0xffffffff, 0x80000000, 0x7fffffff, 2, 0xfffffffb]
        rng = random.Random(85)
        pairs = [(a, b) for a in boundary for b in boundary]
        pairs += [(rng.getrandbits(32), rng.getrandbits(32)) for _ in range(32)]
        self.assertEqual(m.operand_pairs(), pairs)
        batches = m.batches()
        self.assertEqual(len(batches), 9)
        total = 0
        for i, batch in enumerate(batches):
            words = []
            for a, b in pairs[i * 10:i * 10 + 10]:
                words += load_immediate(1, a) + load_immediate(2, b)
                words += [encode_r(1, 2, 1, op, 3 + op) for op in range(8)]
                words += [encode_r(1, 2, 1, 0, 0)]
            words += [encode_j(0, 0)]
            self.assertEqual(words, batch['words'])
            retained = Machine(words)
            old = tuple(retained.step() for _ in words)
            restored = tuple(replace(e, pc=e.pc-m.CODE, next_pc=e.next_pc-m.CODE)
                             for e in m.expected(words))
            self.assertEqual(restored, old)
            total += m.check([raw(e) for e in m.expected(words)], batch)['m_operations']
        self.assertEqual(total, 729)

    def test_pinned_signed_unsigned_corner_results(self):
        # Pair boundaries retain divide-by-zero and signed overflow semantics.
        for pair, values in [((0x80000000, 0xffffffff),
                              [0x80000000, 0, 0x80000000, 0x7fffffff,
                               0x80000000, 0, 0, 0x80000000]),
                             ((0xfffffffb, 0),
                              [0, 0, 0, 0, 0xffffffff, 0xffffffff,
                               0xfffffffb, 0xfffffffb])]:
            words = load_immediate(1, pair[0]) + load_immediate(2, pair[1])
            words += [encode_r(1, 2, 1, op, 3 + op) for op in range(8)] + [encode_j(0, 0)]
            self.assertEqual([e.rd_write_data for e in m.expected(words)[-9:-1]], values)

    def test_all_defined_payloads_missing_duplicate_and_order_rejected(self):
        for batch in m.batches():
            rows = [raw(e) for e in m.expected(batch['words'])]
            for i, row in enumerate(rows):
                fields = ['pc', 'instruction', 'rf_write_en', 'mem_valid', 'csr_valid', 'trap', 'priv']
                if row['rf_write_en']:
                    fields += ['rf_rd', 'rf_data']
                for key in fields:
                    bad = [dict(r) for r in rows]
                    bad[i][key] ^= 1
                    with self.subTest(batch=batch['start'], i=i, key=key), self.assertRaises(AssertionError):
                        m.check(bad, batch)
            for bad in (rows[:-1], rows + [rows[-1]], [rows[1], rows[0]] + rows[2:]):
                with self.assertRaises(AssertionError):
                    m.check(bad, batch)

    def test_count_tail_and_actual_preedge_sampler(self):
        from . import test_canonical_m_vectors as t
        r = raw(m.expected(m.batches()[0]['words'])[0])
        tail = r['pc'] << 32 | r['instruction']
        for count, newtail in ((0, tail), (2, tail), (1, tail ^ 1)):
            with self.assertRaises(AssertionError):
                m.check_commit(0, count, 0, newtail, r)
        m.check_commit(1, 1, tail, tail, None)
        with self.assertRaises(AssertionError):
            m.check_commit(1, 2, tail, tail, None)
        d = SimpleNamespace(clk=object(), **{k: SimpleNamespace(value=v) for k, v in
            dict(halt=0, halted=0, retire_count=0, retire_tail=0, retire_valid=1).items()})
        async def pause(*args, **kwargs):
            pass
        async def rise(_):
            d.retire_valid.value = 0
            d.retire_count.value = 1
            d.retire_tail.value = tail
        with patch.object(t, 'FallingEdge', pause), patch.object(t, 'Timer', pause), \
             patch.object(t, 'ReadOnly', pause), patch.object(t, 'RisingEdge', rise), \
             patch.object(t, 'retire', lambda _: r):
            self.assertEqual(asyncio.run(t.edge(d, halt=1)), (r, 0, (0, 1)))

    def test_registry_budget_and_no_new_product_closure(self):
        root = Path(__file__).resolve().parents[4]
        targets = json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']
        target = targets['n2l_canonical_m_vectors']
        self.assertEqual(target['sources'], ['src/nand2linux/dv/platform/n2l_halt_lint.v']+
                         [s for s in targets['n2l_reset_reservation']['sources'] if not s.endswith('_lint.v')])
        self.assertEqual((target['clock_hz'], target['max_cycles'], target['timeout_seconds'],
                          target['default_seed']), (25000000, 149110, 120, 85))
        self.assertEqual(m.MAX_CYCLES, sum(b['budget'] for b in m.batches()))


if __name__ == '__main__':
    unittest.main()
