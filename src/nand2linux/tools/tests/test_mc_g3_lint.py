"""Exact inventoried G3 controls; fail closed on changed source or wider scope."""
import hashlib
import json
from pathlib import Path
import re
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/memory/n2l_mc_g3_lint.v'
CONTROL_SHA = '8ec29a156f373831b347b84015cc6e26d819bf0d921d4edc5638b0711f3205da'
# The n2l_pkg.sv pin covers the hostwin/mailbox constants and address predicates.
# n2l_pkg is pinned with its memory-map provenance header; behavioral constants are part of the pin.
PINS = {'src/nand2linux/rtl/core/n2l_pkg.sv': 'a053c63f399aef06f288c0c69e487e628c93a7bb358819daab2b37452cae158e', 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv': '5bb18fa343866421f4a2c1b12938e6c41b043a34f5e577db586d38cf2e5cfcd2', 'src/nand2linux/rtl/ls/n2l_mc_types_pkg.sv': '34b1882c423185ece748fa52def45de00a261ec684ab530b6528570be0cb3e4c', 'src/nand2linux/rtl/ls/n2l_mc_read_queue.sv': '8dfdb96686829113a69eed487edf7f921d289b52a720db2c188360416936a16f', 'src/nand2linux/rtl/ls/n2l_mem_ctrl.sv': 'f1298edabe5fbb5e3b8d4c29b7e4ad10c1c3c42db41411435722f19de6723e21', 'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv': 'd7006eb1890875bb0ac95e9298b7b9274a0ad4bb85bdc105590ee913a306cde9', 'src/nand2linux/dv/memory/n2l_sdram_model.sv': '3a4078bb5841847c3d6b90f60e7f6f2bee0ccdef2a7f9d6aed47037e1156da4b', 'src/nand2linux/dv/memory/n2l_sdram_g3_fixture.sv': '36a293a64b6e7a96dec2ff77bfe742bfbb493d55a2db51ce6d37ad1ee5b5fe77', 'src/nand2linux/dv/memory/n2l_mc_g3_fixture.sv': '571b1e362c2f58af5d74f73fe70fd37eac1477acbea7126ed005b191ffae64f8', 'src/common/rtl/macros.vh': '6012fe80b2e8ad2f2db612481774e28d6583385ece81374b2b491e99aca3bebd', 'src/common/rtl/assertion_macros.vh': 'cbdc717185b920eba127303a9c6466d9ac16423155f442cf00e64d83c3925210'}

def check_control(text):
    assert hashlib.sha256(text.encode()).hexdigest() == CONTROL_SHA
    rules = []
    for line in text.splitlines():
        if line.startswith('//') or not line.strip() or line == '`verilator_config': continue
        tokens = shlex.split(line)
        assert len(tokens) == 7 and tokens[::2] == ['lint_off', tokens[2], tokens[4], tokens[6]]
        assert tokens[1::2] == ['-rule', '-file', '-match']
        rules.append((tokens[2], tokens[4], tokens[6]))
    assert len(rules) == 626 and len(set(rules)) == 626
    for first, second in zip(rules[::2], rules[1::2]):
        assert second == (first[0], '*/' + first[1], first[2])
        assert first[1] in PINS
        assert first[2].startswith('*') and first[2].endswith('*')
        assert '*' not in first[2][1:-1] and '?' not in first[2]
    return rules

def covers(rule, category, path, message):
    wild = lambda pattern, value: re.fullmatch(re.escape(pattern).replace(r'\*', '.*'), value) is not None
    return rule[0] == category and wild(rule[1], path) and wild(rule[2], message)

def check_pins(actual):
    assert actual == PINS, 'exact source/header closure required'

class MCG3LintTests(unittest.TestCase):
    def test_exact_prior_subset_and_mailbox_omissions(self):
        from .test_sdram_g3_lint import check_control as check_direct
        direct = check_direct((ROOT/'src/nand2linux/dv/memory/n2l_sdram_g3_lint.v').read_text())
        actual = check_control((ROOT/CONTROL).read_text())
        # The renewed direct inventory already removes the four now-used PS2
        # offsets/mask and includes the seven platform constants. MC therefore
        # removes only its five additional consumed declarations (ten paths).
        # Compare identities: their ordering differs, but BOTH immutable file
        # hashes above still reject any unreviewed reordering/content change.
        consumed = {'CACHE_LINE_WORDS','MC_WB_URGENT','MC_WB_PTR_W','MC_WB_CNT_W','MC_SLOT_TIMEOUT'}
        kept = [rule for rule in direct if not any("'"+name+"'" in rule[2] for name in consumed)]
        self.assertEqual(len(direct)-len(kept),10)
        # #301 pruned the dead sdram_model index[31:25]/offset[0] pairs from both controls (630 -> 626)
        self.assertEqual(len(kept),626)
        mailbox = {'N2L_MAILBOX_CAPABILITY_OFFSET', 'N2L_MAILBOX_OFFSET_OFFSET', 'N2L_MAILBOX_SHA256_OFFSET', 'N2L_MAILBOX_NAME_OFFSET', 'N2L_MAILBOX_ACK_OFFSET', 'N2L_MAILBOX_PLIC_SOURCE', 'N2L_MAILBOX_STATUS_OFFSET', 'N2L_MAILBOX_SIZE_OFFSET', 'N2L_MAILBOX_SEQ_OFFSET', 'N2L_MAILBOX_CAPABILITY_VALUE'}
        extra = {('UNUSEDPARAM',prefix+list(PINS)[0],f"*Parameter is not used: '{name}'*")
                 for name in mailbox for prefix in ('','*/')}
        # The direct inventory now includes these mailbox declarations too.
        # They remain explicitly required; MC removes only the consumed set.
        self.assertTrue(extra <= set(kept))
        self.assertEqual(set(actual),set(kept))
        self.assertFalse(any('n2l_mem_ctrl.sv' in rule[1] or 'fixture.sv' in rule[1] for rule in actual))

    def test_exact_control_and_source_pins(self):
        check_control((ROOT / CONTROL).read_text())
        check_pins({path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in PINS})

    def test_source_drift_missing_and_extra_rejected(self):
        for path in PINS:
            changed = dict(PINS, **{path: '0' * 64})
            with self.assertRaises(AssertionError): check_pins(changed)
            del changed[path]
            with self.assertRaises(AssertionError): check_pins(changed)
        with self.assertRaises(AssertionError): check_pins(dict(PINS, extra='0' * 64))

    def test_exact_target_membership(self):
        targets = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.assertEqual([name for name, t in targets.items() if CONTROL in t.get('sources', [])], ['n2l_mc_g3_directed', 'n2l_mc_queued_sdram'])
        for name in ('n2l_mc_g3_directed', 'n2l_mc_queued_sdram'):
            self.assertEqual(targets[name]['sources'], [CONTROL] + list(PINS)[:9])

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
