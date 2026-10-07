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
CONTROL_SHA = '2b8341955a8a7b8a49d671978cad5eec6378abc778232571fae24436e5eee719'
# Reset-history qualification; test_mmu_reset_history proves normalization to the inventoried
# bytes. The 612 exact rules include 10 baseline mailbox omissions.
# The n2l_pkg.sv pin covers the hostwin/mailbox constants and address predicates.
# n2l_pkg is pinned with its memory-map provenance header; behavioral constants are part of the pin.
PINS = {'src/nand2linux/rtl/core/n2l_pkg.sv': 'cdbdc7caef00db256cb91a194edf10f44343355b322889db1c1e30cada65e8a2', 'src/nand2linux/rtl/ls/n2l_tlb.sv': '8ad686d880511c0f14fda4498df2fd70a11170e161fecbbd57ebbfcc8a9deb62', 'src/nand2linux/rtl/ls/n2l_mmu.sv': 'be4977b774cb06235ee0f5490f4b1aabe2e4bfed267c0a957602dc764161f8f9', 'src/nand2linux/dv/memory/n2l_mmu_epoch_fixture.sv': 'fe209c594296e463305b2414246d6e73079dba7cfdb670f0ab35c0263482fe07', 'src/common/rtl/macros.vh': '28e04763dc2994cf3f80185251bac85851deeeb221a1efd68687b112c6b75105', 'src/common/rtl/assertion_macros.vh': 'cbdc717185b920eba127303a9c6466d9ac16423155f442cf00e64d83c3925210'}

def check_control(text):
    assert hashlib.sha256(text.encode()).hexdigest() == CONTROL_SHA
    rules = []
    for line in text.splitlines():
        if line.startswith('//') or not line.strip() or line == '`verilator_config': continue
        tokens = shlex.split(line)
        assert len(tokens) == 7 and tokens[::2] == ['lint_off', tokens[2], tokens[4], tokens[6]]
        assert tokens[1::2] == ['-rule', '-file', '-match']
        rules.append((tokens[2], tokens[4], tokens[6]))
    assert len(rules) == 618 and len(set(rules)) == 618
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
