"""The board PLL sources keep the SDRAM device clock 180 degrees behind the SoC clock.

An altpll phase shift is picoseconds. The DE10-Lite's 40000 ps is half of
its 80 ns c1 period; at the DE2-115's 25 MHz the same number is a whole
period (an in-phase device clock), which is the defect this test rejects.
"""
import unittest

from src.nand2linux.tools import n2l_pll_facts as facts

ROOT = facts.ROOT
DE2_115 = (ROOT / facts.PLL_SOURCES['de2_115']).read_text()
DE10_LITE = (ROOT / facts.PLL_SOURCES['de10_lite']).read_text()


class PllPhaseTests(unittest.TestCase):
    def test_de2_115_outputs(self):
        outputs = facts.pll_outputs(DE2_115)
        self.assertEqual({index: (o['hz'], o['phase_deg']) for index, o in outputs.items()},
                         {0: (25_000_000, 0), 1: (25_000_000, 180),
                          2: (25_000_000, 0), 3: (25_000_000, 180)})
        self.assertEqual(facts.half_period_outputs(outputs), [1, 3])

    def test_de10_lite_outputs(self):
        outputs = facts.pll_outputs(DE10_LITE)
        self.assertEqual({index: (o['hz'], o['phase_deg']) for index, o in outputs.items()},
                         {0: (12_500_000, 0), 1: (12_500_000, 180), 2: (25_000_000, 0)})
        self.assertEqual(facts.half_period_outputs(outputs), [1])

    def test_sdram_device_clock_is_half_a_period_behind_the_soc_clock(self):
        for board, shift in (('de10_lite', 40_000), ('de2_115', 20_000)):
            with self.subTest(board=board):
                outputs = facts.board_pll_outputs(board)
                soc, sdram = outputs[0], outputs[facts.SDRAM_OUTPUT]
                self.assertEqual(soc['period_ps'], sdram['period_ps'])
                self.assertEqual(soc['phase_deg'], 0)
                self.assertEqual(facts.device_clock_shift_ps(board), shift)
                self.assertEqual(shift * 2, sdram['period_ps'])

    def test_rejects_the_12m5_shift_at_25mhz(self):
        # The #161 DE2-115 PLL: dividers halved, c1 phase shift left at 40000 ps
        mutated = DE2_115.replace('.clk1_phase_shift       ("20000")', '.clk1_phase_shift       ("40000")')
        self.assertNotEqual(mutated, DE2_115)
        outputs = facts.pll_outputs(mutated)
        self.assertEqual((outputs[1]['hz'], outputs[1]['phase_ps'], outputs[1]['phase_deg']),
                         (25_000_000, 40_000, 0))
        self.assertEqual(facts.half_period_outputs(outputs), [3])

    def test_missing_parameter_is_an_error(self):
        with self.assertRaises(ValueError):
            facts.pll_outputs(DE2_115.replace('clk1_phase_shift', 'clk1_phase_shiftx'))


if __name__ == '__main__':
    unittest.main()
