"""Hack assembler: encodings against the DV ALU oracle, symbols, labels, errors."""
import unittest

from src.nand2tetris.dv.core.hack_model import alu_reference
from src.nand2tetris.tools import hack_asm
from src.nand2tetris.tools.hack_asm import AsmError, assemble


class CompTableTests(unittest.TestCase):
    def test_every_comp_matches_the_alu_oracle(self):
        """Each comp mnemonic, evaluated as plain arithmetic, equals the ALU
        reference model driven by the control bits the assembler emits."""
        operands = [(0, 0), (1, 2), (7, 7), (0xFFFF, 1), (0x8000, 0x7FFF), (1234, 4321), (0x1234, 0xFFFF)]
        for mnemonic, control in hack_asm.COMP.items():
            uses_m = "M" in mnemonic
            self.assertEqual(uses_m, bool(control & 0x40), mnemonic)
            expression = mnemonic.replace("!", "~").replace("M", "y").replace("A", "y").replace("D", "x")
            for x, y in operands:
                expected = eval(expression) & 0xFFFF
                result, zero, negative = alu_reference(x, y, control & 0x3F)
                self.assertEqual(expected, result, f"{mnemonic} x={x} y={y}")
                self.assertEqual(int(expected == 0), zero)
                self.assertEqual(expected >> 15, negative)


class EncodingTests(unittest.TestCase):
    def test_instruction_fields(self):
        words = assemble("@21\nD=A\nAMD=D+1;JGE\n0;JMP\nM=M-1\nDM=D|M\n")
        self.assertEqual([21, 0xEC10, 0xE7FB, 0xEA87, 0xFC88, 0xF558], words)

    def test_dest_letters_in_any_order(self):
        self.assertEqual(assemble("MD=D\n"), assemble("DM=D\n"))
        self.assertEqual(0xE000 | (0b0001100 << 6) | (0b111 << 3), assemble("DAM=D\n")[0])

    def test_jumps(self):
        for mnemonic, code in hack_asm.JUMP.items():
            self.assertEqual(0xE000 | (0b0001100 << 6) | code, assemble(f"D;{mnemonic}\n")[0])

    def test_comments_and_whitespace(self):
        text = "  // leading comment\n\n @ 5  // five\n D = A ; JMP\n\t( L )\n@L\n"
        self.assertEqual([5, 0xEC17, 2], assemble(text))


class SymbolTests(unittest.TestCase):
    def test_predefined_symbols(self):
        text = "@SP\n@LCL\n@ARG\n@THIS\n@THAT\n@R0\n@R15\n@SCREEN\n@KBD\n@UART_TX\n@FRAME\n"
        self.assertEqual([0, 1, 2, 3, 4, 0, 15, 0x4000, 0x6000, 0x6001, 0x6002], assemble(text))

    def test_labels_resolve_forward_and_backward(self):
        text = "(START)\n@END\nD;JEQ\n@START\n0;JMP\n(END)\n@END\n0;JMP\n"
        self.assertEqual([4, 0xE302, 0, 0xEA87, 4, 0xEA87], assemble(text))

    def test_variables_allocate_from_16_in_first_use_order(self):
        text = "@counter\n@sum\n@counter\n@Main.0\n@R16\n"
        self.assertEqual([16, 17, 16, 18, 19], assemble(text))

    def test_label_names_do_not_consume_variables(self):
        words = assemble("@x\n(LOOP)\n@LOOP\n@y\n")
        self.assertEqual([16, 1, 17], words)


class ErrorTests(unittest.TestCase):
    def check(self, text, fragment):
        with self.assertRaises(AsmError) as raised:
            assemble(text)
        self.assertIn(fragment, str(raised.exception))

    def test_messages_name_the_line(self):
        self.check("D=A\n\nD=Q\n", "line 3")
        self.check("D=A\nX=D\n", "line 2: bad dest")
        self.check("D;JXX\n", "bad jump")
        self.check("@32768\n", "exceeds 32767")
        self.check("@-1\n", "bad A-instruction")
        self.check("(L)\n(L)\n", "duplicate")
        self.check("(SP)\n", "reserved")
        self.check("(L\n", "malformed label")
        self.check("DD=A\n", "bad dest")

    def test_variable_space_is_bounded(self):
        text = "".join(f"@v{i}\n" for i in range(241))
        self.check(text, "too many variables")

    def test_rom_capacity(self):
        self.assertEqual(hack_asm.ROM_WORDS, len(assemble("@0\n" * hack_asm.ROM_WORDS)))
        self.check("@0\n" * (hack_asm.ROM_WORDS + 1), "ROM holds")


if __name__ == "__main__":
    unittest.main()
