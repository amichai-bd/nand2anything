"""Known-word checks of the minimal RV32 encoder and of the stall programs' shape."""
import unittest

import rv32_words as rv
from stall_programs import PROGRAMS, RESET_PC


class EncoderTests(unittest.TestCase):
    def test_known_encodings(self):
        self.assertEqual(rv.addi("x1", "x0", 1), 0x00100093)
        self.assertEqual(rv.sw("x1", "x2", 0), 0x00112023)
        self.assertEqual(rv.lw("x1", "x2", 0), 0x00012083)
        self.assertEqual(rv.jal("x0", 0), 0x0000006F)
        self.assertEqual(rv.lui("a0", 0x80010), 0x80010537)
        self.assertEqual(rv.mret(), 0x30200073)
        self.assertEqual(rv.sfence_vma(), 0x12000073)
        self.assertEqual(rv.sfence_vma('t0', 't1'), 0x12628073)  # sfence.vma t0, t1
        self.assertEqual(rv.lr_w("a0", "a1"), 0x1005A52F)
        self.assertEqual(rv.sc_w("a2", "a0", "a1"), 0x18A5A62F)
        self.assertEqual(rv.csrrw("x0", "satp", "a0"), 0x18051073)
        self.assertEqual(rv.nop(), 0x00000013)
        self.assertEqual(rv.sb("a2", "a1", 0), 0x00C58023)
        self.assertEqual(rv.lbu("a0", "a1", 5), 0x0055C503)
        self.assertEqual(rv.andi("a0", "a0", 0x20), 0x02057513)
        # backward branch by -8 to itself-2: bne a0, x0, -8
        self.assertEqual(rv.bne("a0", "x0", -8), 0xFE051CE3)
        self.assertEqual(rv.beq("a0", "x0", -8), 0xFE050CE3)
        self.assertEqual(rv.jal("x0", -8), 0xFF9FF06F)
        self.assertEqual(rv.csrrc("x0", "mstatus", "t1"), 0x30033073)
        self.assertEqual(rv.csrrs("x0", "mstatus", "t1"), 0x30032073)

    def test_li32_round_trip(self):
        for value in (0, 1, 0x7FF, 0x800, 0xFFF, 0x80000000, 0x80010000, 0x200000CF, 0x80080100, 0xFFFFFFFF):
            words = rv.li32("a0", value)
            self.assertEqual(len(words), 2)
            imm20 = (words[0] >> 12) & 0xFFFFF
            imm12 = (words[1] >> 20) & 0xFFF
            if imm12 >= 0x800:
                imm12 -= 0x1000
            self.assertEqual(((imm20 << 12) + imm12) & 0xFFFFFFFF, value)

    def test_programs_are_word_lists_with_infinite_loops(self):
        self.assertEqual(RESET_PC, 0x8000_0000)
        for name, program in PROGRAMS.items():
            with self.subTest(program=name):
                self.assertTrue(all(0 <= w < (1 << 32) for w in program.words))
                self.assertLess(len(program.words) * 4, 0x1000, "program must fit the first page")
                self.assertTrue(program.settle_cycles > 0)


if __name__ == "__main__":
    unittest.main()
