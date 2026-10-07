"""Exact inventoried G3 controls; fail closed on changed source or wider scope."""
import hashlib
import json
from pathlib import Path
import re
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/memory/n2l_sdram_g3_lint.v'
CONTROL_SHA = 'f099d8c031a8264d90bd7f28fbc191546e903e27381f5da39de07dca7cb86064'
# The package pin covers the host-window/mailbox constants and predicates.
# n2l_pkg is pinned with its memory-map provenance header; behavioral constants are part of the pin.
PINS = {
    'src/nand2linux/rtl/core/n2l_pkg.sv': 'c9ff509da065ffc8c37ce08b438c364e3a3d00b9b975dde773140a3eee3755fd',
    'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv': '3ea9402dd59274f96034c691e487d29a2f0cfcf709580c186c2e47ec33a995c8',
    'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv': 'e9c364352cabc2ab27cf9c6484c8e827e781568a30bbe0168fa8fc02400f1429',
    'src/nand2linux/dv/memory/n2l_sdram_model.sv': '6e30e886f6c8f3be21e2ccf491643fb736f6fb0cfb13c5066b59340bd82cf7fa',
    'src/nand2linux/dv/memory/n2l_sdram_g3_fixture.sv': '1037dca6547afccba09c52248fa4ed1a3914b15cab83298cdf620e54c6863d52',
    'src/common/rtl/macros.vh': '28e04763dc2994cf3f80185251bac85851deeeb221a1efd68687b112c6b75105',
    'src/common/rtl/assertion_macros.vh': 'cbdc717185b920eba127303a9c6466d9ac16423155f442cf00e64d83c3925210',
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
    for path, digest in PINS.items():
        assert hashlib.sha256(reader(path)).hexdigest() == digest, path

class G3LintTests(unittest.TestCase):
    def test_exact_control_and_source_pins(self):
        check_control((ROOT / CONTROL).read_text())
        check_source_pins(lambda path: (ROOT/path).read_bytes())

    def test_every_source_and_header_drift_rejected(self):
        for changed in PINS:
            with self.subTest(path=changed), self.assertRaises(AssertionError):
                check_source_pins(lambda path: (ROOT/path).read_bytes() + (b' ' if path == changed else b''))

    def test_current_platform_subjects_and_removed_used_constants(self):
        rules = check_control((ROOT/CONTROL).read_text())
        messages = {r[2] for r in rules if r[1] == 'src/nand2linux/rtl/core/n2l_pkg.sv'}
        added = ('N2L_PS2_PLIC_SOURCE','N2L_N2L_WARM_RESET_BASE_ADDR',
                 'N2L_N2L_WARM_RESET_SIZE_BYTES','N2L_WARM_RESET_CAPABILITY_OFFSET',
                 'N2L_WARM_RESET_STATUS_OFFSET','N2L_WARM_RESET_REQUEST_OFFSET','N2L_WARM_RESET_REQUEST_KEY')
        for name in added:
            self.assertIn(f"*Parameter is not used: '{name}'*", messages)
        mailbox = ('N2L_MAILBOX_PLIC_SOURCE', 'N2L_MAILBOX_CAPABILITY_OFFSET',
                   'N2L_MAILBOX_STATUS_OFFSET', 'N2L_MAILBOX_SEQ_OFFSET',
                   'N2L_MAILBOX_ACK_OFFSET', 'N2L_MAILBOX_SIZE_OFFSET',
                   'N2L_MAILBOX_OFFSET_OFFSET', 'N2L_MAILBOX_NAME_OFFSET',
                   'N2L_MAILBOX_SHA256_OFFSET', 'N2L_MAILBOX_CAPABILITY_VALUE')
        for name in mailbox:
            self.assertIn(f"*Parameter is not used: '{name}'*", messages)
        for name in ('MMIO_PS2_DATA_OFFSET','MMIO_PS2_STATUS_OFFSET',
                     'MMIO_PS2_CONTROL_OFFSET','MMIO_PS2_CONTROL_WR_MASK'):
            self.assertNotIn(f"*Parameter is not used: '{name}'*", messages)
        text=(ROOT/CONTROL).read_text()
        for name in added:
            with self.subTest(name=name), self.assertRaises(AssertionError):
                check_control(text.replace(name, name+'_OTHER', 1))

    def test_exact_target_membership(self):
        targets = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.assertEqual([name for name, t in targets.items() if CONTROL in t.get('sources', [])], ['n2l_sdram_g3_directed'])
        self.assertEqual(targets['n2l_sdram_g3_directed']['sources'], [CONTROL] + list(PINS)[:5])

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
