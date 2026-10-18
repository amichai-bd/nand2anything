"""Exact inventoried board-capture package controls; fail closed on changed source or wider scope."""
import hashlib
import json
from pathlib import Path
import re
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/memory/n2l_sdram_board_lint.v'
CONTROL_SHA = 'b36986694c98bddb2977148f33b4e29150ae81e74db0dd9ee1d7ef4fb815a739'
# The n2l_pkg.sv pin covers the hostwin/mailbox constants and address predicates.
# n2l_pkg is pinned with its memory-map provenance header; behavioral constants are part of the pin.
PINS = {'src/nand2linux/rtl/core/n2l_pkg.sv': '7370c4e346d7ad14eeaebf302cc177320435f5dc1d7ae202a67f826acae60d1d', 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv': '5bb18fa343866421f4a2c1b12938e6c41b043a34f5e577db586d38cf2e5cfcd2', 'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv': '4858a68c05c98d66c1b921c2f813d4a0f5532b759bc12b567c84e613819b2610', 'src/nand2linux/dv/memory/n2l_sdram_board_fixture.sv': '9d26b2276d0d05b125b69f94315c507b9aed5e82ad112908cf2003eb5d2eb9d9', 'src/nand2linux/dv/memory/n2l_sdram_board_wrong_fixture.sv': 'd2a61ce5b0ec05349995ebc49092c881bf816cd10cc0a88990edaffecdc76a61', 'src/common/rtl/macros.vh': '6012fe80b2e8ad2f2db612481774e28d6583385ece81374b2b491e99aca3bebd', 'src/common/rtl/assertion_macros.vh': 'cbdc717185b920eba127303a9c6466d9ac16423155f442cf00e64d83c3925210'}

BOOT_PINS = {
    'src/nand2linux/rtl/ls/n2l_boot_sdram_mux.sv': 'b276c2e2ebf2e907b760728dc5efacdc4d6304ce1209362331a216e1d03c1cf1',
    'src/nand2linux/dv/memory/n2l_boot_sdram_board_fixture.sv': '62e84a1e7b2e27befeca78e0d50f5d6fa50b2d9c9ef8b10b3b5c760ad9049cb3',
}

def check_control(text):
    assert hashlib.sha256(text.encode()).hexdigest() == CONTROL_SHA
    rules = []
    for line in text.splitlines():
        if line.startswith('//') or not line.strip() or line == '`verilator_config': continue
        tokens = shlex.split(line)
        assert len(tokens) == 7 and tokens[::2] == ['lint_off', tokens[2], tokens[4], tokens[6]]
        assert tokens[1::2] == ['-rule', '-file', '-match']
        rules.append((tokens[2], tokens[4], tokens[6]))
    assert len(rules) == 636 and len(set(rules)) == 636
    for first, second in zip(rules[::2], rules[1::2]):
        assert second == (first[0], '*/' + first[1], first[2])
        assert first[1] in PINS
        assert first[2].startswith('*') and first[2].endswith('*')
        assert '*' not in first[2][1:-1] and '?' not in first[2]
    return rules

def covers(rule, category, path, message):
    wild = lambda pattern, value: re.fullmatch(re.escape(pattern).replace(r'\*', '.*'), value) is not None
    return rule[0] == category and wild(rule[1], path) and wild(rule[2], message)

def check_source_pins(reader):
    for path, digest in (PINS | BOOT_PINS).items():
        assert hashlib.sha256(reader(path)).hexdigest() == digest, path

class BoardLintTests(unittest.TestCase):
    def test_exact_control_and_source_pins(self):
        check_control((ROOT / CONTROL).read_text())
        check_source_pins(lambda path: (ROOT/path).read_bytes())

    def test_every_source_and_header_drift_rejected(self):
        for changed in PINS | BOOT_PINS:
            with self.subTest(path=changed), self.assertRaises(AssertionError):
                check_source_pins(lambda path: (ROOT/path).read_bytes() + (b' ' if path == changed else b''))

    def test_exact_target_membership(self):
        targets = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())['targets']
        from src.nand2linux.tools.tests.test_sdram_fast_lint import check as check_fast, MANIFEST
        check_fast(targets, lambda path:(ROOT/path).read_bytes(), json.loads(MANIFEST.read_text()))
        names = ['n2l_boot_sdram_board', 'n2l_boot_sdram_board_abort',
                 'n2l_boot_sdram_board_read_abort',
                 'n2l_sdram_board_capture', 'n2l_sdram_board_wrong_capture',
                 'n2l_boot_dma_board', 'n2l_boot_dma_scan_board',
                 'n2l_boot_dma_epoch_board', 'n2l_boot_dma_reply_board',
                 'n2l_boot_dma_handoff_board', 'n2l_boot_dma_pin',
                 'n2l_boot_dma_pin_full', 'n2l_boot_dma_pin_fault',
                 'n2l_boot_dma_pin_host', 'n2l_boot_dma_pin_bad_digest',
                 'n2l_boot_dma_pin_mutation', 'n2l_boot_dma_pin_scan_abort',
                 'n2l_boot_dma_pin_cold_500k', 'n2l_boot_dma_pin_25mhz',
                 'n2l_sdram_phase_contract_25mhz']
        warm_names = ['n2l_boot_dma_warm_rearm', 'n2l_boot_dma_warm_incomplete']
        terminal = 'n2l_boot_dma_pin_terminal'
        self.assertEqual([name for name, t in targets.items() if CONTROL in t.get('sources', [])],
                         names[:10] + [terminal] + names[10:11] + warm_names + names[11:] +
                         ['n2l_sdram_fast_io', 'n2l_sdram_fast_crossing', 'n2l_boot_dma_fast_pin',
                          'n2l_sdram_fast_capture_early', 'n2l_sdram_fast_capture_late',
                          'n2l_sdram_fast_hold_negative',
                          'n2l_sdram_crossing_response_error', 'n2l_sdram_crossing_hold_error',
                          'n2l_sdram_crossing_stale_credit', 'n2l_sdram_crossing_held_view_error',
                          'n2l_sdram_split_legacy', 'n2l_sdram_split_fast', 'n2l_sdram_bench_drain'])
        for name, count in zip(names[3:], (4, 5)):
            self.assertEqual(targets[name]['sources'], [CONTROL] + list(PINS)[:count])
        self.assertEqual(targets[names[0]]['sources'], [CONTROL, *list(PINS)[:2],
            'src/nand2linux/rtl/ls/n2l_boot_types_pkg.sv',
            'src/nand2linux/rtl/ls/n2l_boot_sdram_mux.sv', *list(PINS)[2:4],
            'src/nand2linux/dv/memory/n2l_boot_sdram_board_fixture.sv'])
        abort = dict(targets[names[0]],
                     description='Cold reset during accepted boot DMA SDRAM write; no stale response across epochs',
                     testcase='boot_sdram_pin_cold_abort', default_seed=224)
        self.assertEqual(targets[names[1]], abort)
        abort = dict(targets[names[0]],
                     description='Cold reset during accepted boot DMA SDRAM read; no stale response across epochs',
                     testcase='boot_sdram_pin_read_abort', default_seed=225)
        self.assertEqual(targets[names[2]], abort)
        self.assertEqual(targets[names[5]]['sources'], [CONTROL, *list(PINS)[:2],
            'src/nand2linux/rtl/ls/n2l_boot_dma_pkg.sv',
            'src/common/rtl/n2a_sdp_ram_portable.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_manifest_check.sv',
            'src/nand2linux/rtl/ls/n2l_boot_types_pkg.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_epoch.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_manifest_rx.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_dispatch.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_status.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_replies.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_verify.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_readback.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_release.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_write_check.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_rx.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_writer.sv',
            'src/nand2linux/rtl/ls/n2l_boot_dma_scan.sv',
            'src/nand2linux/rtl/ls/n2l_boot_sdram_mux.sv',
            *list(PINS)[2:4],
            'src/nand2linux/rtl/ls/n2l_boot_dma_engine.sv',
            'src/nand2linux/dv/memory/n2l_boot_dma_board_fixture.sv'])
        self.assertEqual(targets[names[6]]['sources'], targets[names[5]]['sources'])
        self.assertEqual(targets[names[7]]['sources'], targets[names[5]]['sources'])
        self.assertEqual(targets[names[8]]['sources'], targets[names[5]]['sources'])
        self.assertEqual(targets[names[9]]['sources'], targets[names[5]]['sources'])
        self.assertEqual(targets[names[10]]['sources'], targets[names[5]]['sources'][:-1] + [
            'src/nand2linux/rtl/other/n2l_uart_phy.sv',
            'src/nand2linux/rtl/other/n2l_boot_uart_handoff.sv',
            'src/nand2linux/rtl/other/n2l_boot_dma_board.sv',
            'src/nand2linux/dv/memory/n2l_boot_dma_pin_fixture.sv'])
        self.assertEqual(targets[names[11]]['sources'], targets[names[10]]['sources'])
        self.assertEqual(targets[terminal]['sources'], targets[names[10]]['sources'])
        self.assertEqual((targets[terminal]['top'], targets[terminal]['test_module'],
                          targets[terminal]['testcase'], targets[terminal]['default_seed'],
                          targets[terminal]['max_cycles'], targets[terminal]['public_depth']),
                         ('n2l_boot_dma_pin_fixture',
                          'src.nand2linux.dv.memory.test_boot_dma_pin',
                          'boot_dma_pin_terminal_sequence', 270, 360000, 5))
        self.assertEqual(targets[names[12]]['sources'], targets[names[10]]['sources'])
        self.assertEqual(targets[names[13]]['sources'], targets[names[10]]['sources'])
        self.assertEqual(targets[names[14]]['sources'], targets[names[10]]['sources'])
        self.assertEqual(targets[names[15]]['sources'], targets[names[10]]['sources'])
        self.assertEqual(targets[names[16]]['sources'], targets[names[10]]['sources'])
        self.assertEqual(targets[names[17]]['sources'], targets[names[10]]['sources'])
        for warm in warm_names:
            self.assertEqual(targets[warm]['sources'], targets[names[10]]['sources'])
            self.assertEqual(targets[warm]['top'], 'n2l_boot_dma_pin_fixture')
            self.assertEqual(targets[warm]['test_module'],
                             'src.nand2linux.dv.memory.test_boot_dma_warm_rearm')
        self.assertEqual(targets[warm_names[0]]['testcase'],
                         'warm_rearm_requires_second_verified_image')
        self.assertEqual(targets[warm_names[1]]['testcase'],
                         'warm_rearm_rejects_incomplete_second_image')

    def test_only_prior_package_rules_plus_exact_halfword_width(self):
        old = ROOT / 'src/nand2linux/dv/memory/n2l_sdram_g3_lint.v'
        self.assertEqual(hashlib.sha256(old.read_bytes()).hexdigest(),
                         'f099d8c031a8264d90bd7f28fbc191546e903e27381f5da39de07dca7cb86064')
        retained = [line for line in old.read_text().splitlines()
                    if line.startswith('lint_off') and '/dv/memory/' not in line]
        current = [line for line in (ROOT / CONTROL).read_text().splitlines() if line.startswith('lint_off')]
        # The direct control and this board control share only the four new
        # UART diagnostic package rules; the board's halfword pair remains
        # immediately before them and the prior package inventory is exact.
        self.assertEqual(current[:-6], retained[:-4])
        self.assertEqual(current[-4:], retained[-4:])
        for line in current[-6:-4]:
            self.assertIn("Parameter is not used: 'SDRAM_HALF_ADDR_W'", line)
            self.assertIn('UNUSEDPARAM', line)
        rules = check_control((ROOT / CONTROL).read_text())
        self.assertEqual({r[1].removeprefix('*/') for r in rules},
                         {'src/nand2linux/rtl/core/n2l_pkg.sv', 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv'})

    def test_wider_missing_reordered_controls_rejected(self):
        text = (ROOT / CONTROL).read_text()
        lines = text.splitlines(keepends=True)
        for changed in (text.replace('*/src/', '*src/', 1),
                        text.replace('UNUSEDPARAM', 'UNUSEDSIGNAL', 1),
                        text.replace("'RV_REG_ZERO'", "'*'", 1),
                        ''.join(lines[:-1]), text + lines[-1],
                        ''.join(lines[:9] + list(reversed(lines[9:])))):
            with self.assertRaises(AssertionError): check_control(changed)

    def test_file_category_message_leakage_rejected(self):
        rules = check_control((ROOT / CONTROL).read_text())
        file = 'src/nand2linux/rtl/core/n2l_pkg.sv'
        # One exact rule per Verilator wording (5.052 "function variable", 5.032 "signal")
        for kind in ('function variable', 'signal'):
            msg = f"Bits of {kind} are not used: 'access'[67:36,31:0]"
            rule = next(r for r in rules if r[0] == 'UNUSEDSIGNAL' and r[2] == '*' + msg + '*' and r[1].startswith('*/'))
            self.assertTrue(covers(rule, 'UNUSEDSIGNAL', '/tree/' + file, msg))
            for category, path, message in [('WIDTH', '/tree/' + file, msg),
                    ('UNUSEDSIGNAL', '/tree/not' + file, msg),
                    ('UNUSEDSIGNAL', '/tree/src/nand2linux/rtl/other/n2l_soc.sv', msg),
                    ('UNUSEDSIGNAL', '/tree/' + file, msg.replace('67:36', '68:36')),
                    ('UNUSEDSIGNAL', '/tree/' + file, msg.replace("'access'", "'other'"))]:
                self.assertFalse(covers(rule, category, path, message))

if __name__ == '__main__':
    unittest.main()
