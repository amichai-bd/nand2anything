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
PINS = {'src/nand2linux/rtl/core/n2l_pkg.sv': '7370c4e346d7ad14eeaebf302cc177320435f5dc1d7ae202a67f826acae60d1d', 'src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv': 'cd87358289bf5fe2f8ac8ed4a8ff921128f886b5eb54708e4e921a36a493b9c1', 'src/nand2linux/rtl/other/n2l_uart_mux.sv': '2bf89520d13f5cf4e30e2c034e4b01ff244c66b1888d5b0340e8ed8755395534', 'src/nand2linux/dv/fpga/n2l_uart_2m_mux_fixture.sv': 'f6cd2b039efe2927bca1bff8463dfd012218be15a2a786524c60a1ec9702956d'}
BACKPRESSURE = {'kind': 'cocotb', 'description': 'Baud-paced 16550 preserves queued console bytes across endpoint TX backpressure', 'top': 'n2l_uart_backpressure_fixture', 'sources': ['src/nand2linux/dv/other/n2l_unit_lint.v', 'src/nand2linux/dv/fpga/n2l_uart_2m_mux_lint.v', 'src/nand2linux/rtl/core/n2l_pkg.sv', 'src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv', 'src/nand2linux/rtl/other/n2l_uart16550.sv', 'src/nand2linux/rtl/other/n2l_uart_mux.sv', 'src/nand2linux/dv/platform/n2l_uart_backpressure_fixture.sv'], 'clock_hz': 25000000, 'timeout_seconds': 60, 'test_module': 'src.nand2linux.dv.platform.test_uart_backpressure', 'testcase': 'console_backpressure', 'default_seed': 628, 'max_cycles': 10000, 'public_depth': 1}
BACKPRESSURE_PINS = {'src/nand2linux/dv/other/n2l_unit_lint.v': '0552bfb12f421deefaeae8a6936e56b89e17c8f97c1ee118a54b25396f2fb547', 'src/nand2linux/dv/fpga/n2l_uart_2m_mux_lint.v': '662f9939c2f3ca61d7abfcc06e5f4a6ef7ae3ac1999529c87f13f22a723aba71', 'src/nand2linux/rtl/core/n2l_pkg.sv': '7370c4e346d7ad14eeaebf302cc177320435f5dc1d7ae202a67f826acae60d1d', 'src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv': 'cd87358289bf5fe2f8ac8ed4a8ff921128f886b5eb54708e4e921a36a493b9c1', 'src/nand2linux/rtl/other/n2l_uart16550.sv': '385a8f3e7d91749c1a764a51c434ebf55ef37805ecdb8b75370bb43a4d1cf94a', 'src/nand2linux/rtl/other/n2l_uart_mux.sv': '2bf89520d13f5cf4e30e2c034e4b01ff244c66b1888d5b0340e8ed8755395534', 'src/nand2linux/dv/platform/n2l_uart_backpressure_fixture.sv': '6907013b5e113cf8ca78e03b1ec0cd9062ec79b720f18feeaaea06e4ea361862'}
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
        # The 25 MHz pacing variant (#161) compiles the same closure and top
        # under its own test module; it is admitted explicitly, not by pattern
        clock25 = 'n2l_uart_exact_2m_mux_25mhz'
        self.assertEqual([name for name, target in targets.items()
                          if CONTROL in target.get('sources', [])], names + [clock25, 'n2l_uart_backpressure'])
        sources = [CONTROL, 'src/nand2linux/dv/hostbridge/n2l_hostbridge_lint.v',
                   *list(PINS)[:3], 'src/nand2linux/rtl/other/n2l_uart_phy.sv',
                   list(PINS)[3]]
        self.assertEqual(targets['n2l_uart_backpressure'], BACKPRESSURE)
        for path, digest in BACKPRESSURE_PINS.items():
            self.assertEqual(hashlib.sha256((ROOT/path).read_bytes()).hexdigest(), digest, path)
        for name in names:
            self.assertEqual(targets[name]['sources'], sources)
            self.assertEqual(targets[name]['top'], 'n2l_uart_2m_mux_fixture')
            self.assertEqual(targets[name]['test_module'],
                             'src.nand2linux.dv.fpga.test_uart_2m_mux')
        self.assertEqual([targets[name]['testcase'] for name in names],
                         ['sustained_early_console_mux', 'exact_2m_mux_pacing',
                          'reset_marker_drains_before_tail_bound'])
        self.assertEqual((targets[clock25]['sources'], targets[clock25]['top'],
                          targets[clock25]['test_module'], targets[clock25]['testcase'],
                          targets[clock25]['clock_hz']),
                         (sources, 'n2l_uart_2m_mux_fixture', 'src.nand2linux.dv.fpga.test_uart_2m_25mhz',
                          'exact_2m_mux_25mhz', 25000000))

    def test_missing_or_widened_rule_rejected(self):
        text = (ROOT / CONTROL).read_text()
        for changed in (text.replace('UNUSEDPARAM', 'UNUSEDSIGNAL', 1),
                        text.replace("'HB_B_SEQ'", "'*'", 1),
                        '\n'.join(text.splitlines()[:-1]) + '\n'):
            with self.assertRaises(AssertionError):
                check_control(changed)


if __name__ == '__main__':
    unittest.main()
