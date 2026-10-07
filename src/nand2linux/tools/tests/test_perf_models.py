"""Deterministic unit tests for the n2l perf study models on small synthetic traces.

The models (src/nand2linux/tools/perf_models/) are study tools kept so later
studies can rerun them (wiki/src/nand2linux/perf/decisions.md). These tests
check that each one still reads its trace format and ranks schemes as its
study relied on; they make no claim about Linux numbers.
"""
import struct
import tempfile
import unittest
from pathlib import Path

from src.nand2linux.tools.perf_models import bp_addendum
from src.nand2linux.tools.perf_models import bpmodel
from src.nand2linux.tools.perf_models import fetch_buffer as m
from src.nand2linux.tools.perf_models import fetch_buffer_study as study

try:  # the #235 I-fetch model needs numpy, which tools/build/requirements-dv.txt does not pin
    from src.nand2linux.tools.perf_models import ifetch_model
except ImportError:  # pragma: no cover - reported as a skip, never a pass
    ifetch_model = None

WARMUP, MEASURED = 15, 3
ADDI = 0x00108093              # addi x1, x1, 1
RET = 0x00008067               # jalr x0, 0(ra)


def b_type(imm, funct3=1, rs1=1, rs2=2):
    """bne rs1, rs2, imm (funct3 1)."""
    v = imm & 0x1FFF
    return (((v >> 12) & 1) << 31 | ((v >> 5) & 0x3F) << 25 | rs2 << 20 | rs1 << 15 |
            funct3 << 12 | ((v >> 1) & 0xF) << 8 | ((v >> 11) & 1) << 7 | 0x63)


def j_type(imm, rd=1):
    """jal rd, imm."""
    v = imm & 0x1FFFFF
    return (((v >> 20) & 1) << 31 | ((v >> 1) & 0x3FF) << 21 | ((v >> 11) & 1) << 20 |
            ((v >> 12) & 0xFF) << 12 | rd << 7 | 0x6F)


def loop_program(iterations, phase):
    """A 3-instruction loop closed by a backward bne, then a call and its return."""
    out = []
    for i in range(iterations):
        out += [(0x1000, ADDI, phase), (0x1004, ADDI, phase),
                (0x1008, b_type(-8), phase)]
    out += [(0x100C, j_type(0x2000 - 0x100C), phase), (0x2000, RET, phase), (0x1010, ADDI, phase)]
    return out


def retire_bytes(program):
    """retire.bin: cycle, pc, insn, flags (phase in bits 24:21), mem_addr; a taken transfer costs 3 cycles."""
    data, cycle, prev = bytearray(), 100, None
    for pc, insn, phase in program:
        if prev is not None:
            cycle += 1 if pc == prev + 4 else 3
        data += struct.pack('<IIIII', cycle, pc, insn, phase << 21, 0)
        prev = pc
    return bytes(data), cycle


class BranchModelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'retire.bin'
        self.path.write_bytes(retire_bytes(loop_program(20, WARMUP) + loop_program(50, MEASURED))[0])

    def tearDown(self):
        self.tmp.cleanup()

    def test_decode_and_classify(self):
        self.assertEqual(bpmodel.imm_b(b_type(-8)), -8)
        self.assertEqual(bpmodel.imm_j(j_type(0xFF4)), 0xFF4)
        self.assertEqual(bpmodel.classify(b_type(-8)), 'br_back')
        self.assertEqual(bpmodel.classify(j_type(0xFF4)), 'call')
        self.assertEqual(bpmodel.classify(RET), 'ret')
        self.assertIsNone(bpmodel.classify(ADDI))

    def test_today_cost_and_scheme_ranking(self):
        counts, schemes, _, gaps = bpmodel.run_window(self.path, True)
        taken = sum(v for k, v in counts.items() if k.endswith('.T'))
        self.assertEqual(counts['br_back.T'], 49)
        self.assertEqual(gaps[3], taken)
        cost = {s.name: s.cost for s in schemes}
        # Every scheme costs at most today's 2 bubbles per taken transfer.
        self.assertTrue(all(c <= 2 * taken for c in cost.values()))
        # A warmed fetch-stage BTB predicts the hot loop for free; decode-only pays 1 per transfer.
        self.assertLess(cost['F+D BTB64 RAS8 2b'], cost['D static (JAL+backward)'])
        self.assertLessEqual(cost['F+D BTB64 RAS8 2b'], 4)

    def test_deterministic(self):
        first = [s.cost for s in bpmodel.run_window(self.path, True)[1]]
        second = [s.cost for s in bpmodel.run_window(self.path, True)[1]]
        self.assertEqual(first, second)

    def test_addendum_clear_policies(self):
        program = loop_program(20, WARMUP) + loop_program(10, MEASURED)
        program += [(0x1010, 0x0000100F, MEASURED)]             # fence.i
        program += loop_program(10, MEASURED)
        self.path.write_bytes(retire_bytes(program)[0])
        configs = [('never', 64, 'never'), ('fencei', 64, 'fencei')]
        tallies, window = bp_addendum.run_window(self.path, configs)
        self.assertEqual(window['fencei'], 1)
        # Clearing the BTB on fence.i can only cost bubbles.
        self.assertGreaterEqual(tallies['fencei']['cost'], tallies['never']['cost'])


@unittest.skipIf(ifetch_model is None, 'numpy is not installed (ifetch_model.py needs it)')
class IFetchModelTest(unittest.TestCase):
    def make_window(self, directory):
        program = loop_program(30, WARMUP) + loop_program(60, MEASURED)
        retire, last = retire_bytes(program)
        (directory / 'retire.bin').write_bytes(retire)
        # events.bin: cycle, kind << 24 | ident, address, aux; one pipe hold (CPU_RESUME)
        # so the hold reconstruction has data, ending at the last retire cycle.
        event = struct.pack('<IIII', 110, ifetch_model.EV_CPU_RESUME << 24, 0, 2)
        tail = struct.pack('<IIII', last, ifetch_model.EV_IBUF_MISS << 24, 0, 0)
        (directory / 'events.bin').write_bytes(event + tail)

    def test_baseline_and_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            self.make_window(directory)
            win = ifetch_model.load_window(directory)
            self.assertGreater(win['n'], 0)
            self.assertEqual(win['rtl']['ibuf_miss'], 1)
            base, fit, fills = ifetch_model.simulate(win, dict(ifetch_model.BASE))
            self.assertGreater(base['ipc'], 0)
            self.assertGreater(base['buf_hit'], 0.5)   # a 3-instruction loop lives in the buffer
            cfg = dict(ifetch_model.BASE, icache_kib=64)
            cfg['_base_fill'] = fills
            first = ifetch_model.simulate(win, cfg, fit=fit.copy())
            second = ifetch_model.simulate(win, cfg, fit=fit.copy())
            self.assertEqual(first, second)
            self.assertGreaterEqual(first['ipc'], base['ipc'] * 0.99)


def fetch_row(c,flags=0,line=10,phase=1,birth=0,charge=0,cls=6,sub=0,insert=0,target=0,last=0):
    return (c,phase,flags,line,0,line<<4,target<<2,insert,birth,charge,(cls<<8)|sub,last)


def fetch_savings(rows,**opts):return sum(m.evaluate(rows,**opts)['saved'].values())


class FetchBufferModel(unittest.TestCase):
    def test_capacity_without_lookahead(self):
        rows=[fetch_row(i,m.INSERT,phase=15,insert=i) for i in range(1,6)]
        rows += [fetch_row(10,m.BIRTH,line=4,birth=1),fetch_row(15,line=4,charge=1)]
        self.assertEqual(fetch_savings(rows),0)
        self.assertEqual(fetch_savings(rows,depth=8),1)

    def test_registered_target_needs_three_cycle_lead(self):
        rows=[fetch_row(10,m.PC_CHANGE|m.TAKEN|m.XLATE,target=11),
              fetch_row(12,m.BIRTH,line=11,birth=1),
              fetch_row(13,m.INSERT,line=11,insert=11),fetch_row(17,line=11,charge=1)]
        self.assertEqual(fetch_savings(rows,target=True),0)
        self.assertEqual(fetch_savings(rows,target=True,target_register=0),1)

    def test_sequential_ahead_preserves_lookup_latency(self):
        rows=[fetch_row(10,m.DEMAND|m.XLATE),fetch_row(12,m.BIRTH,line=11,birth=1),
              fetch_row(13,m.BIRTH,line=11,birth=2),fetch_row(14,m.INSERT,insert=11),
              fetch_row(17,charge=1),fetch_row(18,charge=2)]
        self.assertEqual(fetch_savings(rows,ahead=True),1)

    def test_invalid_or_faulted_source_does_not_offer_target(self):
        rows=[fetch_row(10,m.PC_CHANGE|m.TAKEN|m.XLATE|m.FETCH_INVALID,target=11),
              fetch_row(13,m.BIRTH,line=11,birth=1),fetch_row(14,m.INSERT,insert=11),fetch_row(18,charge=1)]
        self.assertEqual(fetch_savings(rows,target=True),0)

    def test_refill_is_not_assumed_to_hit_early(self):
        rows=[fetch_row(10,m.DEMAND|m.XLATE),fetch_row(13,m.BIRTH,line=11,birth=1),
              fetch_row(14,m.INSERT|m.FILL,insert=11),fetch_row(18,charge=1)]
        self.assertEqual(fetch_savings(rows,ahead=True),0)

    def test_page_crossing_is_not_prefetched(self):
        rows=[fetch_row(10,m.DEMAND|m.XLATE,line=255),
              fetch_row(13,m.BIRTH,line=256,birth=1),fetch_row(14,m.INSERT,insert=256),
              fetch_row(18,charge=1)]
        self.assertEqual(fetch_savings(rows,ahead=True),0)

    def test_fence_clears_both_residency_and_offers(self):
        rows=[fetch_row(10,m.DEMAND|m.XLATE),fetch_row(11,m.INVALIDATE),
              fetch_row(13,m.BIRTH,line=11,birth=1),fetch_row(14,m.INSERT,insert=11),fetch_row(18,charge=1)]
        self.assertEqual(fetch_savings(rows,ahead=True,depth=8),0)

    def test_combined_gain_is_a_union(self):
        rows=[fetch_row(10,m.PC_CHANGE|m.TAKEN|m.XLATE|m.DEMAND,target=11),
              fetch_row(13,m.BIRTH,line=11,birth=1),fetch_row(14,m.INSERT,insert=11),fetch_row(18,charge=1)]
        self.assertEqual(fetch_savings(rows,ahead=True,target=True),1)

    def test_unbounded_old_target_is_not_retained(self):
        rows=[fetch_row(10,m.PC_CHANGE|m.TAKEN|m.XLATE,target=11),
              fetch_row(12,m.PC_CHANGE|m.TAKEN|m.XLATE,line=20,target=21),
              fetch_row(20,m.BIRTH,line=11,birth=1),fetch_row(21,m.INSERT,insert=11),fetch_row(25,charge=1)]
        self.assertEqual(fetch_savings(rows,target=True),0)

    def test_parallel_pair_requires_second_lookup_but_keeps_two_cycle_latency(self):
        rows=[fetch_row(10,m.DEMAND|m.XLATE),fetch_row(12,m.BIRTH,line=11,birth=1),
              fetch_row(13,m.INSERT,insert=11),fetch_row(17,charge=1)]
        self.assertEqual(fetch_savings(rows,ahead=True),0)
        self.assertEqual(fetch_savings(rows,wide=True),1)

    def test_paired_prefetch_uses_native_request_line(self):
        rows=[fetch_row(10,m.PREFETCH,line=100),fetch_row(12,m.BIRTH,line=12,birth=1),
              fetch_row(13,m.INSERT,insert=12),fetch_row(17,charge=1)]
        self.assertEqual(fetch_savings(rows,wide=True),0)
        self.assertEqual(fetch_savings(rows,wide=True,prefetch_lines={10:11},pair_prefetch=True),1)

    def test_sequential_rotation_preserves_independent_target_offer(self):
        rows=[fetch_row(10,m.DEMAND|m.PC_CHANGE|m.TAKEN|m.XLATE,target=11),
              fetch_row(14,m.CONSUME|m.XLATE,line=20),
              fetch_row(20,m.BIRTH,line=11,birth=1),fetch_row(21,m.INSERT,insert=11),
              fetch_row(25,charge=1)]
        self.assertEqual(fetch_savings(rows,ahead=True),0)
        self.assertEqual(fetch_savings(rows,ahead=True,target=True),1)

    def test_quad_oracle_has_earlier_address_but_requires_direct_opcode(self):
        branch=list(fetch_row(3,m.PC_CHANGE|m.TAKEN|m.XLATE,target=12))
        branch[4]=3; branch[5]+=12
        word1=list(fetch_row(1,m.PC_CHANGE|m.XLATE));word1[4]=1;word1[5]+=4
        word2=list(fetch_row(2,m.PC_CHANGE|m.XLATE));word2[4]=2;word2[5]+=8
        rows=[fetch_row(0,m.PC_CHANGE|m.XLATE),tuple(word1),tuple(word2),tuple(branch),
              fetch_row(4,m.BIRTH,line=12,birth=1),fetch_row(6,m.INSERT,insert=12),
              fetch_row(9,charge=1)]
        self.assertEqual(fetch_savings(rows,target=True),0)
        self.assertEqual(fetch_savings(rows,target=True,target_preview=True,opcodes={172:0x63}),1)
        self.assertEqual(fetch_savings(rows,target=True,target_preview=True,opcodes={172:RET}),0)

    def test_phase_weighting_uses_only_covered_phases(self):
        summary = {'weighted_total': {'phases': ['linux_early', 'mm_init']},
                   'phase_weights': {'linux_early': 1, 'mm_init': 9, 'shell': 90},
                   'phases': {'linux_early': {'instret': 100}, 'mm_init': {'instret': 1000}}}
        self.assertAlmostEqual(study.weighted_cpi(summary, lambda phase: 100 if phase == 1 else 0), 0.1)

    def test_orphan_charge_and_truncated_stream_fail(self):
        with self.assertRaises(ValueError):m.evaluate([fetch_row(10,charge=1)])
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'trace';p.write_bytes(b'\0')
            with self.assertRaises(ValueError):m.read_records(p)



if __name__ == '__main__':
    unittest.main()
