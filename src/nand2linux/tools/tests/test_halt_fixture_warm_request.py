"""Source-bound authorization check, not an HDL execution or warm-reset PASS."""
import itertools
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
FIXTURE = ROOT/'src/nand2linux/dv/platform/n2l_halt_fixture.sv'


def request_property(text):
    calls = re.findall(r'`N2A_ASSERT_ERROR\(halted_only_when_requested,\s*clk,\s*([^,]+),\s*([^\n]+)\)', text)
    assert len(calls) == 1
    reset, prop = calls[0]
    assert reset.strip() == 'rst', 'warm activity must not disable the invariant'
    assert re.fullmatch(r'halted\s*\|->\s*\(halt\s*\|\|\s*warm_busy\)', prop.strip())
    return lambda halted, halt, warm_busy: not halted or (halt or warm_busy)


class HaltFixtureWarmRequestTests(unittest.TestCase):
    def test_authorization_truth_table(self):
        check = request_property(FIXTURE.read_text())
        for halted, halt, busy in itertools.product((False, True), repeat=3):
            with self.subTest(halted=halted, halt=halt, busy=busy):
                expected = not halted or any((halt, busy))
                self.assertEqual(check(halted, halt, busy), expected)
        # Acknowledgement persisting after both requests drop is not allowed.
        self.assertFalse(check(True, False, False))

    def test_reject_old_or_weakened_assertion(self):
        text = FIXTURE.read_text()
        variants = [text.replace('(halt || warm_busy)', 'halt'),
                    text.replace('(halt || warm_busy)', 'warm_busy'),
                    text.replace('(halt || warm_busy)', "1'b1"),
                    text.replace('(halt || warm_busy)', '(halt || rst_func)'),
                    text.replace('halted_only_when_requested, clk, rst,',
                                 'halted_only_when_requested, clk, rst || warm_busy,'),
                    text.replace('halted_only_when_requested,', 'removed_invariant,')]
        for changed in variants:
            with self.subTest(changed=changed[-1000:]), self.assertRaises(AssertionError):
                request_property(changed)

    def test_public_busy_is_exact_real_request_not_epoch_quarantine(self):
        soc = (ROOT/'src/nand2linux/rtl/other/n2l_soc.sv').read_text()
        supervisor = (ROOT/'src/nand2linux/rtl/other/n2l_warm_reset.sv').read_text()
        ctrl = (ROOT/'src/nand2linux/rtl/core/n2l_ctrl.sv').read_text()
        self.assertRegex(soc, r'\.debug_halt_req\s*\(debug_halt_req \|\| 1\'b0 \|\| warm_quiesce_req\)')
        for port, signal in (('quiesce_req', 'warm_quiesce_req'), ('warm_busy', 'warm_busy')):
            self.assertRegex(soc, rf'\.{port}\s*\({signal}\)')
        for name in ('quiesce_req', 'warm_busy'):
            self.assertRegex(supervisor, rf'assign\s+{name}\s*=\s*phase_busy\s*;')
        self.assertRegex(ctrl, r'assign\s+debug_halt_ack\s*=\s*debug_halt_req\s*&&\s*!host_memory_inflight\s*;')
        self.assertIn('retire_while_halted, clk, rst, halted && retire_valid', FIXTURE.read_text())


if __name__ == '__main__':
    unittest.main()
