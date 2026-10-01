"""Adversarial controls for the halt fixture's word-hex image grammar.

The fixture parses the image in SystemVerilog (n2l_halt_fixture.load_image).
This file mirrors that grammar in Python, runs the boundary/adversarial vectors
against the mirror, and guards the SystemVerilog source so the two cannot drift
silently: validation happens on the token text and the word index before any
multiplication. It is not an HDL execution of the fixture.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
FIXTURE = ROOT / 'src/nand2linux/dv/platform/n2l_halt_fixture.sv'
RAM_WORDS = 0x0400_0000 // 4
HEX = re.compile(r'^[0-9a-fA-F]{1,8}$')


def parse_image(text):
    """Return [(byte_offset, word)] or raise ValueError with the fixture's reason."""
    out = []
    index = 0
    for raw in text.split('\n'):
        tok = raw.rstrip('\r')
        if tok == '':
            continue
        if tok[0] == '@':
            body = tok[1:]
            if not HEX.match(body):
                raise ValueError(f'malformed address line {tok!r}')
            value = int(body, 16)
            if value >= RAM_WORDS:
                raise ValueError(f'word index {value:#x} outside the RAM window')
            index = value
        else:
            if not (HEX.match(tok) and len(tok) == 8):
                raise ValueError(f'malformed word line {tok!r}')
            if index >= RAM_WORDS:
                raise ValueError(f'image runs past the RAM window at word {index:#x}')
            out.append((index * 4, int(tok, 16)))
            index += 1
    if not out:
        raise ValueError('empty image')
    return out


class ImageGrammarTests(unittest.TestCase):
    def test_driver_format_and_at_zero(self):
        self.assertEqual(parse_image('@0\n80002437\n05500293\n'), [(0, 0x80002437), (4, 0x05500293)])

    def test_last_legal_word_and_first_illegal(self):
        last = RAM_WORDS - 1
        self.assertEqual(parse_image(f'@{last:x}\n00000001\n'), [(last * 4, 1)])
        with self.assertRaises(ValueError):
            parse_image(f'@{RAM_WORDS:x}\n00000001\n')
        with self.assertRaises(ValueError):          # running past the window
            parse_image(f'@{last:x}\n00000001\n00000002\n')

    def test_wrap_examples_rejected_not_aliased(self):
        for addr in ('40000000', '80000000', 'ffffffff', '100000000'):
            with self.assertRaises(ValueError, msg=addr):
                parse_image(f'@{addr}\n12345678\n')

    def test_malformed_addresses(self):
        for line in ('@', '@-1', '@+1', '@0x10', '@ 10', '@1g', '@0000000001'):
            with self.assertRaises(ValueError, msg=line):
                parse_image(line + '\n12345678\n')

    def test_word_tokens_exactly_eight_hex_digits(self):
        for tok in ('1234567', '123456789', '1234567g', ' 12345678', '0x123456', '12345678 '):
            with self.assertRaises(ValueError, msg=tok):
                parse_image('@0\n' + tok + '\n')
        self.assertEqual(parse_image('@0\nDEADBEEF\r\n'), [(0, 0xDEADBEEF)])

    def test_empty_image_rejected(self):
        with self.assertRaises(ValueError):
            parse_image('@0\n')


class FixtureSourceGuards(unittest.TestCase):
    def setUp(self):
        self.text = FIXTURE.read_text()
        start = self.text.index('function automatic void load_image')
        self.body = self.text[start:self.text.index('endfunction', start)]

    def test_time_unit_declared(self):
        self.assertIn('timeunit 1ns;', self.text)
        self.assertIn('timeprecision 1ps;', self.text)

    def test_index_validated_before_multiplication(self):
        self.assertLess(self.body.index("index_value >= 32'(RAM_WORDS)"), self.body.index('word_index * 4'))
        self.assertLess(self.body.index('word_index >= RAM_WORDS'), self.body.index('word_index * 4'))
        self.assertEqual(self.body.count('* 4'), 1)
        self.assertIn("parse_hex(tok.substr(1, tok.len() - 1), 8, index_value)", self.body)
        self.assertIn("!parse_hex(tok, 8, word) || tok.len() != 8", self.body)
        self.assertNotIn('$sscanf', self.text)

    def test_hex_parser_rejects_sign_prefix_and_overlength(self):
        start = self.text.index('function automatic bit parse_hex')
        parser = self.text[start:self.text.index('endfunction', start)]
        self.assertIn('text.len() > max_digits', parser)
        # 8-bit character arithmetic: no 32-bit literal mixed into the byte subtraction
        self.assertIn('4\'(c - "a" + 8\'d10)', parser)
        self.assertIn('4\'(c - "A" + 8\'d10)', parser)
        self.assertNotRegex(parser, r'c - "[aA]" \+ 10\)')
        self.assertIn("else return 1'b0;", parser)
        self.assertIn('localparam int RAM_WORDS = N2L_RAM_SIZE_BYTES / 4;', self.text)


if __name__ == '__main__':
    unittest.main()
