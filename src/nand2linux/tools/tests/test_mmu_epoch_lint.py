"""Exact inventoried MMU epoch controls; fail closed on changed source or wider scope."""
import hashlib
import json
from pathlib import Path
import re
import shlex
import unittest
import tempfile

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/memory/n2l_mmu_epoch_lint.v'
CONTROL_SHA = '47229ce6f8b46815c71daf1bf02f06e29d978413c1e89c45c603913bf18ed802'
# Reviewed reset-history qualification only; test_mmu_reset_history proves
# normalization to the original inventoried bytes. The612exact rules include10baseline mailbox omissions.
# #167 re-pins n2l_pkg.sv (hostwin/mailbox constants and address predicates).
# DMA-04 map provenance changed n2l_pkg header text; behavioral constants remain pinned.
PINS = {'src/nand2linux/rtl/core/n2l_pkg.sv': '15d64af2f2161569bbf1f818299996e105efe5ef3a9ecb5f4dccef95ed36f0ac', 'src/nand2linux/rtl/ls/n2l_tlb.sv': '54e2df618301bb954e84a32242c4d27e7e00b5c2f2d11ec739c369edf9511521', 'src/nand2linux/rtl/ls/n2l_mmu.sv': 'ecb598f678a9863ca6402a2da9fddea9f7f030acff83880d40b02eaa9b14ffac', 'src/nand2linux/dv/memory/n2l_mmu_epoch_fixture.sv': 'e70816890df0a16b0238e1c6510f1ba9e588ae13ef45f9b32a40030af475a0b9', 'src/common/rtl/macros.vh': '28e04763dc2994cf3f80185251bac85851deeeb221a1efd68687b112c6b75105', 'src/common/rtl/assertion_macros.vh': '66c8f17b5cfc7868523b03e7da0bf1dc0a82379082830c754433791ee1e2bc81'}

def check_control(text):
    assert hashlib.sha256(text.encode()).hexdigest() == CONTROL_SHA
    rules = []
    for line in text.splitlines():
        if line.startswith('//') or not line.strip() or line == '`verilator_config': continue
        tokens = shlex.split(line)
        assert len(tokens) == 7 and tokens[::2] == ['lint_off', tokens[2], tokens[4], tokens[6]]
        assert tokens[1::2] == ['-rule', '-file', '-match']
        rules.append((tokens[2], tokens[4], tokens[6]))
    assert len(rules) == 616 and len(set(rules)) == 616
    for first, second in zip(rules[::2], rules[1::2]):
        assert second == (first[0], '*/' + first[1], first[2])
        assert first[1] in PINS
        assert first[2].startswith('*') and first[2].endswith('*')
        assert '*' not in first[2][1:-1] and '?' not in first[2]
    return rules

def covers(rule, category, path, message):
    wild = lambda pattern, value: re.fullmatch(re.escape(pattern).replace(r'\*', '.*'), value) is not None
    return rule[0] == category and wild(rule[1], path) and wild(rule[2], message)

def check_sources(root):
    for path, digest in PINS.items():
        assert hashlib.sha256((root / path).read_bytes()).hexdigest() == digest, path

class MMUEpochLintTests(unittest.TestCase):
    def test_exact_control_and_source_pins(self):
        check_control((ROOT / CONTROL).read_text())
        check_sources(ROOT)

    def test_source_drift_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path in PINS:
                dest = root / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes((ROOT / path).read_bytes())
            check_sources(root)
            for path in PINS:
                dest = root / path
                original = dest.read_bytes()
                dest.write_bytes(original + b'\n// changed\n')
                with self.assertRaises(AssertionError): check_sources(root)
                dest.write_bytes(original)

    def test_exact_target_membership(self):
        targets = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.assertEqual([name for name, t in targets.items() if CONTROL in t.get('sources', [])], ['n2l_mmu_epoch', 'n2l_pmon_mmu'])
        self.assertEqual(targets['n2l_mmu_epoch']['sources'], [CONTROL] + list(PINS)[:4])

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
        rule = next(r for r in rules if r[0] == 'UNUSEDSIGNAL' and 'access' in r[2] and r[1].startswith('*/'))
        file = 'src/nand2linux/rtl/core/n2l_pkg.sv'
        msg = "Bits of function variable are not used: 'access'[67:36,31:0]"
        self.assertTrue(covers(rule, 'UNUSEDSIGNAL', '/tree/' + file, msg))
        for category, path, message in [('WIDTH', '/tree/' + file, msg),
                ('UNUSEDSIGNAL', '/tree/not' + file, msg),
                ('UNUSEDSIGNAL', '/tree/src/nand2linux/rtl/other/n2l_soc.sv', msg),
                ('UNUSEDSIGNAL', '/tree/' + file, msg.replace('67:36', '68:36'))]:
            self.assertFalse(covers(rule, category, path, message))

if __name__ == '__main__':
    unittest.main()
