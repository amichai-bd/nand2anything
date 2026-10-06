"""Host-only oracle rejection tests; not controller/HDL acceptance."""
import unittest

from src.nand2linux.dv.memory.sdram_g3_oracle import (
    ACT, MODE, NOP, PRECHARGE, READ, REFRESH, WRITE,
    READ_TO_RESPONSE, Operation, Oracle, addresses, geometry, pattern)


def initialized():
    oracle = Oracle()
    oracle.pins(5000, PRECHARGE, 0x400)
    for n in range(8):
        oracle.pins(5003 + n * 4, REFRESH)
    oracle.pins(5035, MODE, 0x023)
    return oracle


def emit(oracle, op, cycle):
    # Command sequencer: column at ACT + tRCD; read PRECHARGE at READ + BL,
    # write PRECHARGE tWR after the last beat
    oracle.accept(op)
    bank, row, column = geometry(op.address)
    oracle.pins(cycle, ACT, row, bank)
    if op.write:
        for beat in range(8):
            oracle.pins(cycle + 2 + beat, WRITE if beat == 0 else NOP,
                        column, bank, (op.data >> (16 * beat)) & 0xffff,
                        1 - ((op.mask >> (2 * beat)) & 1),
                        1 - ((op.mask >> (2 * beat + 1)) & 1))
        oracle.pins(cycle + 11, PRECHARGE, 0x400, bank)
    else:
        oracle.pins(cycle + 2, READ, column, bank)
        oracle.pins(cycle + 10, PRECHARGE, 0x400, bank)


class SDRAMOracleTests(unittest.TestCase):
    def test_geometry_all_banks_rows_and_columns(self):
        self.assertEqual(len(set(addresses())), 16)
        for bank in range(4):
            self.assertEqual(geometry(bank * 2**24), (bank, 0, 0))
            self.assertEqual(geometry(bank * 2**24 + 0x7f0), (bank, 0, 1016))
            self.assertEqual(geometry(bank * 2**24 + 0x800), (bank, 1, 0))
            self.assertEqual(geometry(bank * 2**24 + 0xfffff0), (bank, 8191, 1016))

    def test_initialization_order_length_mode(self):
        for cycle in (4999, 5001):
            with self.assertRaises(AssertionError): Oracle().pins(cycle, PRECHARGE, 0x400)
        with self.assertRaises(AssertionError): Oracle().pins(5000, REFRESH)
        o = Oracle()
        o.pins(5000, PRECHARGE, 0x400)
        with self.assertRaises(AssertionError): o.pins(5003, MODE, 0x023)
        o = initialized()
        self.assertEqual(len(o.init_commands), 10)
        with self.assertRaises(AssertionError): o.pins(5040, MODE, 0x023)

    def test_all_byte_enables_retain_others(self):
        for mask in [0, 0xffff, 0x5555, 0xaaaa] + [1 << i for i in range(16)]:
            o = initialized()
            emit(o, Operation(0, True, pattern(1)), 5040)
            before = bytes(o.memory[i] for i in range(16))
            emit(o, Operation(0, True, pattern(2), mask), 5060)
            after = bytes(o.memory[i] for i in range(16))
            want = bytes((pattern(2) >> (8*i)) & 255 if mask >> i & 1 else before[i]
                         for i in range(16))
            self.assertEqual(after, want)
            emit(o, Operation(0), 5080)
            o.response(int.from_bytes(want, 'little'))

    def test_swapped_beats_and_dqm_rejected(self):
        for corrupt_mask in (False, True):
            o = initialized()
            op = Operation(0, True, pattern(7), 0x5555)
            o.accept(op)
            o.pins(5040, ACT)
            with self.assertRaises(AssertionError):
                o.pins(5043, WRITE, data=(op.data >> (16 if not corrupt_mask else 0)) & 0xffff,
                       low_mask=1 if corrupt_mask else 0, high_mask=1)

    def test_unowned_duplicate_response_and_unwritten_read_rejected(self):
        o = initialized()
        with self.assertRaises(AssertionError): o.response(0)
        with self.assertRaises(KeyError): initialized().accept(Operation(0))
        emit(o, Operation(0, True, pattern(3)), 5040)
        with self.assertRaises(AssertionError): o.response(pattern(3))
        emit(o, Operation(0), 5060)
        o.response(pattern(3))
        with self.assertRaises(AssertionError): o.response(pattern(3))

    def test_sequencer_spacing_rejected(self):
        # Column off tRCD, a truncating or late read precharge, an early
        # write precharge, ACT inside tRP, a response one cycle late (the
        # capture-CL timing); the response is due at READ + (CL - 1) + BL
        for mutation in ('trcd', 'read_pre_early', 'read_pre_late', 'write_pre_early',
                         'trp', 'response_cycle'):
            with self.subTest(mutation=mutation), self.assertRaises(AssertionError):
                o = initialized()
                if mutation == 'write_pre_early':
                    op = Operation(0, True, pattern(4))
                    o.accept(op)
                    o.pins(5040, ACT)
                    for beat in range(8):
                        o.pins(5042 + beat, WRITE if beat == 0 else NOP, 0, 0,
                               (op.data >> (16 * beat)) & 0xffff, 0, 0)
                    o.pins(5050, PRECHARGE, 0x400)
                    continue
                emit(o, Operation(0, True, pattern(4)), 5040)
                o.accept(Operation(0))
                if mutation == 'trp':
                    o.pins(5052, ACT)
                    continue
                o.pins(5060, ACT)
                if mutation == 'trcd':
                    o.pins(5063, READ)
                    continue
                o.pins(5062, READ)
                if mutation == 'response_cycle':
                    o.response(pattern(4), 5062 + READ_TO_RESPONSE + 1)
                    continue
                o.pins(5069 if mutation == 'read_pre_early' else 5071, PRECHARGE, 0x400)
        o = initialized()
        emit(o, Operation(0, True, pattern(4)), 5040)
        emit(o, Operation(0), 5053)
        o.response(pattern(4), 5055 + READ_TO_RESPONSE)

    def test_wrong_bank_and_unowned_column_rejected(self):
        o = initialized()
        o.accept(Operation(0x1000800, True, pattern(2)))
        with self.assertRaises(AssertionError): o.pins(5040, ACT, 1, 0)
        with self.assertRaises(AssertionError): initialized().pins(5040, READ)

    def test_pin_refresh_deadline_independent_of_counts(self):
        o = initialized()
        last = o.last_refresh
        o.pins(last + 195, NOP)
        with self.assertRaises(AssertionError): o.pins(last + 196, NOP)
        o = initialized()
        for cycle in (5195, 5355, 5515):
            o.pins(cycle, REFRESH)
        o.finish()
        self.assertEqual(o.periodic_refreshes, [5195, 5355, 5515])

    def test_captured_operation_is_immutable(self):
        op = Operation(0, True, pattern(1))
        with self.assertRaises(AttributeError): op.data = pattern(9)
        with self.assertRaises(ValueError): Operation(1)
        with self.assertRaises(ValueError): Operation(2**26)
        with self.assertRaises(ValueError): Operation(0, mask=65536)
        halfwords = [(op.data >> (16*i)) & 0xffff for i in range(8)]
        self.assertEqual(len(set(halfwords)), 8)


if __name__ == '__main__':
    unittest.main()
