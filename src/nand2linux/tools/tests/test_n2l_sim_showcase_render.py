"""Unit tests for the #435 showcase terminal emulator and SVG labelling."""
import unittest
from src.nand2linux.tools import n2l_sim_showcase_render as r


def run(text, rows=4):
    t = r.Term(rows)
    for ch in text:
        t.put(ch)
    return t


class TermTest(unittest.TestCase):
    def test_newline_cr_backspace(self):
        t = run('ab\rX\nc\bZ')
        self.assertEqual(t.snap()[:2], ['Xb', 'Z'])

    def test_scroll(self):
        self.assertEqual(run('1\n2\n3\n4\n5', rows=3).snap(), ['3', '4', '5'])

    def test_home_clear_and_ignored_csi(self):
        t = run('hello\x1b[?25l\x1b[2J\x1b[Hok\x1b[0m!')
        self.assertEqual(t.snap()[0], 'ok!')

    def test_wrap_at_80(self):
        self.assertEqual(run('x' * 81).snap()[:2], ['x' * 80, 'x'])

    def test_svg_labels_and_static_first_frame(self):
        s = r.svg([['a'], ['b']], 'title', [1, 1], 2)
        for line in r.FOOT:
            self.assertIn(line, s)
        self.assertIn('NOT board evidence', s)
        self.assertIn('class="f f0"', s)
        self.assertIn('xml:space="preserve"', s)
        # every footer line fits the canvas at the 12 px monospace label size (~7.2 px/char)
        width = r.COLS * r.CW + 24
        self.assertTrue(all(12 + 7.3 * len(line) < width for line in r.FOOT))


if __name__ == '__main__':
    unittest.main()
