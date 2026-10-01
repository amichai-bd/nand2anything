"""Fail closed if the mux-only exact diagnostic admission or closure changes."""

import hashlib
import json
from pathlib import Path
import shlex
import unittest


ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/fpga/n2l_uart_2m_mux_lint.v'
CONTROL_SHA = '662f9939c2f3ca61d7abfcc06e5f4a6ef7ae3ac1999529c87f13f22a723aba71'
# DMA-04 map provenance changed n2l_pkg header text; behavioral constants remain pinned.
# JTAG-01 (84ba8942) removed hb_input_byte_en_legal from n2l_hostbridge_pkg.sv with
# UART keyboard injection; none of NAMES changed, so the waived parameter set holds.
PINS = {
    'src/nand2linux/rtl/core/n2l_pkg.sv': '15d64af2f2161569bbf1f818299996e105efe5ef3a9ecb5f4dccef95ed36f0ac',
    'src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv': '5fe075ae234be608e3bf75f196a5b83dc055c0f1508b037d1a34d6912082d81a',
    'src/nand2linux/rtl/other/n2l_uart_mux.sv': 'd033d524db53603c8f2e66065ed3471c5126d5579730dff7c264f43037547b80',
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
