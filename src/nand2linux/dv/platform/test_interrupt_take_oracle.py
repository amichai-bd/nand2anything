"""The interrupt retire-trace oracle accepts legal traces and rejects each violation class."""
import unittest

from .interrupt_take_oracle import MRET, MSI, SSI, WFI, check_trace

ADDI = 0x00140413          # addi s0, s0, 1
AMOADD = 0x00c5272f        # amoadd.w a4, a2, (a0)
CSRW_MIE = 0x30441073      # csrw mie, s0
CSRSI_MSTATUS_MIE = 0x30046073
CSRW_MIDELEG = 0x30341073  # csrw mideleg, s0


def record(pc, instruction=ADDI, *, trap=0, cause=0, priv=3, csr=None, rf=0, mem=0):
    address, value = csr if csr else (0, 0)
    return dict(pc=pc, instruction=instruction, rf_write_en=rf, rf_rd=0, rf_data=0,
                mem_valid=mem, mem_write=0, mem_addr=0, mem_wdata=0, mem_rdata=0,
                mem_byte_en=0, csr_valid=int(bool(csr)), csr_write=int(bool(csr)),
                csr_addr=address, csr_rdata=0, csr_wdata=value, trap=trap,
                trap_cause=cause, priv=priv)


def enabled_prefix():
    return [record(0x100, CSRW_MIE, csr=(0x304, 0x8)),
            record(0x104, CSRSI_MSTATUS_MIE, csr=(0x300, 0x8))]


def interrupt_round_trip(pc=0x108, instruction=ADDI, **trap_fields):
    return [record(pc, instruction, trap=1, cause=MSI, **trap_fields),
            record(0x200, MRET),
            record(pc, instruction)]


class InterruptTraceOracle(unittest.TestCase):
    def test_legal_machine_interrupt(self):
        oracle = check_trace(enabled_prefix() + interrupt_round_trip())
        self.assertEqual(oracle.traps, [(0x108, MSI)])
        self.assertEqual(oracle.priv, 3)

    def test_rejects_interrupt_with_mie_clear(self):
        trace = [record(0x100, CSRW_MIE, csr=(0x304, 0x8))] + interrupt_round_trip(0x104)
        with self.assertRaisesRegex(AssertionError, 'MIE clear'):
            check_trace(trace)

    def test_rejects_interrupt_not_enabled_in_mie(self):
        trace = [record(0x104, CSRSI_MSTATUS_MIE, csr=(0x300, 0x8))] + interrupt_round_trip()
        with self.assertRaisesRegex(AssertionError, 'not enabled in mie'):
            check_trace(trace)

    def test_rejects_wrong_return(self):
        trace = enabled_prefix() + interrupt_round_trip()[:2] + [record(0x10c)]
        with self.assertRaisesRegex(AssertionError, 'interrupt return'):
            check_trace(trace)

    def test_rejects_effect_and_atomic(self):
        with self.assertRaisesRegex(AssertionError, 'has an effect'):
            check_trace(enabled_prefix() + interrupt_round_trip(rf=1))
        with self.assertRaisesRegex(AssertionError, 'has an effect'):
            check_trace(enabled_prefix() + interrupt_round_trip(mem=1))
        with self.assertRaisesRegex(AssertionError, 'wfi interrupted'):
            check_trace(enabled_prefix() + interrupt_round_trip(instruction=WFI))
        with self.assertRaisesRegex(AssertionError, 'atomic interrupted'):
            check_trace(enabled_prefix() + interrupt_round_trip(instruction=AMOADD))

    def test_delegated_interrupt_needs_s_deliverability(self):
        # mideleg SSIP, enter S by mret (MPP=S), SIE clear: an SSI is illegal
        trace = [record(0x100, CSRW_MIDELEG, csr=(0x303, 0x2)),
                 record(0x104, CSRW_MIE, csr=(0x304, 0x2)),
                 record(0x108, CSRSI_MSTATUS_MIE, csr=(0x300, 0x800)),
                 record(0x10c, MRET),
                 record(0x300, priv=1, trap=1, cause=SSI)]
        with self.assertRaisesRegex(AssertionError, 'not deliverable'):
            check_trace(trace)
        trace[2] = record(0x108, CSRSI_MSTATUS_MIE, csr=(0x300, 0x802))
        check_trace(trace)


if __name__ == '__main__':
    unittest.main()
