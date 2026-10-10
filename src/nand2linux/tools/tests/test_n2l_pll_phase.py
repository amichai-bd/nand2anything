"""The related memory domains and independent pixel clocks of the board PLL."""
import unittest
from src.nand2linux.tools import n2l_pll_facts as facts

class PllPhaseTests(unittest.TestCase):
    def test_de2_115_outputs(self):
        outputs = facts.board_pll_outputs('de2_115')
        self.assertEqual({i:(o['hz'],o['phase_ps']) for i,o in outputs.items()},
            {0:(25_000_000,0),1:(100_000_000,0),2:(100_000_000,-3000),
             3:(25_000_000,0),4:(25_000_000,20000)})
        self.assertEqual(facts.half_period_outputs(outputs), [4])
        self.assertEqual(outputs[1]['hz'], 4 * outputs[0]['hz'])
        self.assertEqual(outputs[2]['period_ps'],outputs[1]['period_ps'])
        self.assertEqual(facts.device_clock_shift_ps('de2_115'),7000)

    def test_rejects_old_half_period_shift_and_wrong_memory_ratio(self):
        text = (facts.ROOT/facts.PLL_SOURCES['de2_115']).read_text()
        for name,old,new in (('phase','("-3000")','("20000")'),
                             ('ratio','.clk1_divide_by         (1)','.clk1_divide_by         (2)')):
            changed=text.replace(old,new)
            self.assertNotEqual(text,changed)
            out=facts.pll_outputs(changed)
            self.assertFalse(out[1]['hz']==4*out[0]['hz'] and out[2]['phase_ps']==-3000)

    def test_missing_parameter_is_an_error(self):
        text=(facts.ROOT/facts.PLL_SOURCES['de2_115']).read_text()
        with self.assertRaises(ValueError): facts.pll_outputs(text.replace('clk2_phase_shift','missing_phase'))
