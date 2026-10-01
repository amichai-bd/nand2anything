"""Synthetic oracle adversaries, not compiled-program execution evidence."""
import copy
import struct
import unittest
from .canonical_compiled_checkpoint import (CODE, SIGNATURE, STACK, expected, check,
    check_guard, check_image, MAX_CYCLES)
from src.nand2doom.dv.core.rv32im_model import (
    load_immediate, encode_i, encode_s, encode_r, encode_csr)


def synthetic_image():
    handler = CODE + 0x200
    words = load_immediate(2, STACK) + load_immediate(8, SIGNATURE)
    words += load_immediate(5, handler) + [encode_csr(0x305, 5, 1, 0)]
    words += [encode_i(8, 0, 0, 5), encode_csr(0x300, 5, 1, 0)]
    words += load_immediate(5, -37 & 0xffffffff) + [encode_i(5, 0, 0, 6)]
    words += [encode_r(1, 6, 5, form, rd) for form, rd in ((0,9), (4,10), (6,11))]
    words += [0x73, 0x100f]
    words += [encode_s(offset, rd, 8, 2) for offset, rd in ((16,9), (20,10), (24,11))]
    words += [encode_csr(0x300, 0, 2, 5), encode_s(28, 5, 8, 2)]
    words += load_immediate(5, 0x61c0ffee) + [encode_s(0, 5, 8, 2), 0x6f]
    words += [0x13] * (128 - len(words))
    words += [encode_i(-16,2,0,2), encode_s(0,5,2,2), encode_s(4,6,2,2),
              encode_csr(0x342,0,2,5), encode_s(4,5,8,2),
              encode_csr(0x341,0,2,5), encode_s(8,5,8,2),
              encode_i(4,5,0,5), encode_csr(0x341,5,1,0),
              encode_csr(0x343,0,2,5), encode_s(12,5,8,2),
              encode_i(0,2,2,5,3), encode_i(4,2,2,6,3), encode_i(16,2,0,2), 0x30200073]
    return words


class ABIOracle(unittest.TestCase):
    def setUp(self):
        self.words = synthetic_image()
        self.rows, self.signature, self.guard = expected(self.words)
        self.reads = [(1, word) for word in self.signature]

    def test_full_reference_and_bound(self):
        result = check(self.rows, self.reads, self.words)
        self.assertEqual(result['traps'], 1)
        self.assertEqual(result['signature'][0], 0x61c0ffee)
        self.assertEqual(MAX_CYCLES, 25144)

    def test_every_architectural_field_mutation(self):
        for index, row in enumerate(self.rows):
            for field in row:
                bad = copy.deepcopy(self.rows)
                bad[index][field] ^= 1
                with self.subTest(index=index, field=field), self.assertRaises(AssertionError):
                    check(bad, self.reads, self.words)

    def test_drop_duplicate_and_reorder(self):
        for bad in (self.rows[:-1], self.rows+[self.rows[-1]], list(reversed(self.rows))):
            with self.assertRaises(AssertionError):
                check(bad, self.reads, self.words)

    def test_all_signature_words_and_statuses(self):
        for index in range(8):
            for field in (0, 1):
                bad = copy.deepcopy(self.reads)
                changed = list(bad[index]); changed[field] ^= 1; bad[index] = tuple(changed)
                with self.assertRaises(AssertionError):
                    check(self.rows, bad, self.words)

    def test_instruction_poison_and_guard(self):
        bad = list(self.words); bad[bad.index(0x73)] = 0x13
        with self.assertRaises(AssertionError): expected(bad)
        row = dict(pc=self.guard, instruction=0x6f, rf_write_en=0, mem_valid=0,
                   trap=0, csr_valid=0, csr_write=0, priv=3)
        check_guard(row, self.guard)
        for field in row:
            bad = dict(row); bad[field] ^= 1
            with self.assertRaises(AssertionError): check_guard(bad, self.guard)

    def test_elf_layout_adversaries(self):
        binary = b''.join(w.to_bytes(4, 'little') for w in self.words)
        ident = b'\x7fELF\x01\x01\x01' + bytes(9)
        header = struct.pack('<16sHHIIIIIHHHHHH', ident, 2, 243, 1,
            CODE, 52, 0, 0, 52, 32, 1, 0, 0, 0)
        ph = struct.pack('<8I', 1, 84, CODE, CODE, len(binary), len(binary), 5, 4)
        elf = header + ph + binary
        symbols = dict(_start=CODE, checkpoint_base=CODE, checkpoint=CODE,
                       trap_entry=CODE+0x200, signature=SIGNATURE, checkpoint_stack=STACK)
        check_image(elf, binary, symbols)
        for offset in (24, 52, 60, 68, 84):
            bad = bytearray(elf); bad[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(AssertionError):
                check_image(bytes(bad), binary, symbols)
        for symbol in symbols:
            bad = dict(symbols); bad[symbol] += 1
            with self.subTest(symbol=symbol), self.assertRaises(AssertionError):
                check_image(elf, binary, bad)
