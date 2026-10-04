"""Fail closed if the mux-only exact diagnostic admission or closure changes."""

import hashlib
import json
from pathlib import Path
import shlex
import unittest


ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/fpga/n2l_uart_2m_mux_lint.v'
CONTROL_SHA = '662f9939c2f3ca61d7abfcc06e5f4a6ef7ae3ac1999529c87f13f22a723aba71'
# n2l_pkg is pinned with its memory-map provenance header; behavioral constants are part of the pin.
# n2l_hostbridge_pkg.sv has no hb_input_byte_en_legal (keyboard injection is over JTAG, not UART);
# NAMES is the complete waived parameter set.
PINS = {
    'src/nand2linux/rtl/core/n2l_pkg.sv': '087cce1082c241ddeb62a7ab2fded36f7b93ccc088fcdd6f2581314c448b5486',
    'src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv': 'bfe1bf8003661fa75385bd8b3b0f5e587c329c703f2e13fb7634ab48c1476df0',
    'src/nand2linux/rtl/other/n2l_uart_mux.sv': '398fa991e4abafd073cd93f10e26aa91981df991c71819d797a3931eb21b7f44',
    'src/nand2linux/dv/fpga/n2l_uart_2m_mux_fixture.sv': '57c38729a59f4668b96bf0c6c9ba12911977ba5c9e853d8b3d7d677913118ad8',
}
NAMES = ('HB_MAX_BURST_WORDS', 'HB_B_SEQ', 'HB_B_ADDR',
         'HB_B_DATA', 'HB_B_BYTE_EN', 'HB_MODE_RUN')


def check_control(text):
    assert hashlib.sha256(text.encode()).hexdigest() == CONTROL_SHA
    lines = [line for line in text.splitlines()
             if line.strip() and not line.startswith('//') and line != '`verilator_config']
    assert len(lines) == 12
    path = 'src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv'
    for name, pair in zip(NAMES, zip(lines[::2], lines[1::2])):
        for form, line in zip((path, '*/' + path), pair):
            assert shlex.split(line) == ['lint_off', '-rule', 'UNUSEDPARAM',
                                         '-file', form, '-match',
                                         f"*Parameter is not used: '{name}'*"]


class Exact2MLintTests(unittest.TestCase):
    def test_exact_control_source_and_target(self):
        check_control((ROOT / CONTROL).read_text())
        for path, digest in PINS.items():
            self.assertEqual(hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), digest, path)
        targets = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())['targets']
        names = ['n2l_uart_exact_2m_mux_stream', 'n2l_uart_exact_2m_mux',
                 'n2l_uart_reset_marker_tail']
        self.assertEqual([name for name, target in targets.items()
                          if CONTROL in target.get('sources', [])], names)
        sources = [CONTROL, 'src/nand2linux/dv/hostbridge/n2l_hostbridge_lint.v',
                   *list(PINS)[:3], 'src/nand2linux/rtl/other/n2l_uart_phy.sv',
                   list(PINS)[3]]
        for name in names:
            self.assertEqual(targets[name]['sources'], sources)
            self.assertEqual(targets[name]['top'], 'n2l_uart_2m_mux_fixture')
            self.assertEqual(targets[name]['test_module'],
                             'src.nand2linux.dv.fpga.test_uart_2m_mux')
        self.assertEqual([targets[name]['testcase'] for name in names],
                         ['sustained_early_console_mux', 'exact_2m_mux_pacing',
                          'reset_marker_drains_before_tail_bound'])

    def test_missing_or_widened_rule_rejected(self):
        text = (ROOT / CONTROL).read_text()
        for changed in (text.replace('UNUSEDPARAM', 'UNUSEDSIGNAL', 1),
                        text.replace("'HB_B_SEQ'", "'*'", 1),
                        '\n'.join(text.splitlines()[:-1]) + '\n'):
            with self.assertRaises(AssertionError):
                check_control(changed)


if __name__ == '__main__':
    unittest.main()
