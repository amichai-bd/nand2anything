"""Exact inventoried G3 controls; fail closed on changed source or wider scope."""
import hashlib
import json
from pathlib import Path
import re
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/memory/n2l_mc_g3_lint.v'
CONTROL_SHA = '355e84f7dbb6e55356afdc799ee60bb74d7df16573745cc3ba71feeca4bc048e'
# The n2l_pkg.sv pin covers the hostwin/mailbox constants and address predicates.
# n2l_pkg is pinned with its memory-map provenance header; behavioral constants are part of the pin.
PINS = {'src/nand2linux/rtl/core/n2l_pkg.sv': '111c6c22fb31527d305b407ee9ec79219476eb6d6656ede7d6d8c0597f340053', 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv': 'ddfed28285af49c5764e1760ac535cf7a7098617ec4576f6b539b98bb1373280', 'src/nand2linux/rtl/ls/n2l_mc_read_queue.sv': '13303b6857a6f1c8dccb902a6a051f086b781bfdfa7637db06b84ab637608991', 'src/nand2linux/rtl/ls/n2l_mem_ctrl.sv': 'adb50980a5c94011e585f8f92c855153a66877a5f775e5be3393a5dceb427171', 'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv': 'e614bd2c660a1541c2877862204282b06f1d26d5253e5c917a9d02f4a53a77e2', 'src/nand2linux/dv/memory/n2l_sdram_model.sv': '3a4078bb5841847c3d6b90f60e7f6f2bee0ccdef2a7f9d6aed47037e1156da4b', 'src/nand2linux/dv/memory/n2l_sdram_g3_fixture.sv': '569034f077e3cde4a26217532a90844124bfb232def4f261ded3adde95ac80d3', 'src/nand2linux/dv/memory/n2l_mc_g3_fixture.sv': '4f0efab50225044520cf3b9450dbf84633b0da13581185942c88f9db8dca990d', 'src/common/rtl/macros.vh': '6012fe80b2e8ad2f2db612481774e28d6583385ece81374b2b491e99aca3bebd', 'src/common/rtl/assertion_macros.vh': 'cbdc717185b920eba127303a9c6466d9ac16423155f442cf00e64d83c3925210'}

def check_control(text):
    assert hashlib.sha256(text.encode()).hexdigest() == CONTROL_SHA
    rules = []
    for line in text.splitlines():
        if line.startswith('//') or not line.strip() or line == '`verilator_config': continue
        tokens = shlex.split(line)
        assert len(tokens) == 7 and tokens[::2] == ['lint_off', tokens[2], tokens[4], tokens[6]]
        assert tokens[1::2] == ['-rule', '-file', '-match']
        rules.append((tokens[2], tokens[4], tokens[6]))
    assert len(rules) == 632 and len(set(rules)) == 632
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
        # #301 pruned the dead sdram_model index[31:25]/offset[0] pairs from both controls (630 -> 626); #362 adds the three MC50 clock constants (626 -> 632)
        self.assertEqual(len(kept),632)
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
            self.assertEqual(targets[name]['sources'], [CONTROL] + list(PINS)[:8])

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
